# -*- coding: utf-8 -*-
"""
TCNL criteria + specification scanner with semantic post-validation and 2nd-pass audit.
"""

import base64
import logging
import re
import traceback
import unicodedata

from core import ai_handler
from core.processing._ai_bridge import call_ai_engine_compat, clean_translation_prefix_compat
from core.processing.criteria_matcher import _SALT_ESTER_ACID_RE, _normalize_name
from core.processing.extraction_cache import (
    get_cached_extraction,
    make_scan_cache_key,
    set_cached_extraction,
)
from core.processing.file_ingestion import analyze_pdf_pages, prepare_file_for_ai
from core.processing.json_repair import safe_json_loads
from core.processing.pharmacopoeia_parser import (
    extract_digital_coa_table,
    parse_pharmacopoeia_text,
)
from core.processing.prompt_builders import (
    build_tcnl_scan_audit_prompt,
    build_tcnl_scan_prompt,
)
from core.processing.schemas import TCNL_SCAN_SCHEMA

logger = logging.getLogger(__name__)


def _files_data_raw_bytes(files_data: list[dict] | None) -> list[bytes]:
    raw_list: list[bytes] = []
    for item in files_data or []:
        if not isinstance(item, dict):
            continue
        b64_val = item.get("data", "")
        if not b64_val:
            continue
        try:
            raw_list.append(base64.b64decode(b64_val))
        except Exception:
            raw_list.append(str(b64_val).encode("utf-8", errors="ignore"))
    return raw_list


def _prepare_files_compat(uploaded_files, pdf_mode: str | None = None) -> list[dict]:
    if pdf_mode is None:
        return prepare_file_for_ai(uploaded_files)
    try:
        return prepare_file_for_ai(uploaded_files, pdf_mode=pdf_mode)
    except TypeError:
        return prepare_file_for_ai(uploaded_files)


def _supports_object_schema(model: str) -> bool:
    low = str(model or "").lower()
    if "gemma" in low and not low.startswith("gemma-4"):
        return False
    return True


def _unwrap_scan_items(res) -> list[dict]:
    if isinstance(res, list):
        return [it for it in res if isinstance(it, dict)]
    if isinstance(res, dict):
        if isinstance(res.get("items"), list):
            return [it for it in res["items"] if isinstance(it, dict)]
        for _k, v in res.items():
            if isinstance(v, list):
                return [it for it in v if isinstance(it, dict)]
    return []


def _clean_scan_item(item: dict) -> dict:
    cleaned = {
        "ten_chi_tieu": clean_translation_prefix_compat(item.get("ten_chi_tieu", "")).strip(),
        "gioi_han": clean_translation_prefix_compat(item.get("gioi_han", "")).strip(),
    }
    for key in ("source_file", "source_section", "source_quote"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            cleaned[key] = val.strip()
    sp = item.get("source_page")
    if isinstance(sp, int) and sp > 0:
        cleaned["source_page"] = sp
    elif isinstance(sp, str) and sp.strip().isdigit() and int(sp.strip()) > 0:
        cleaned["source_page"] = int(sp.strip())
    return cleaned


def _try_deterministic_coa_extract(
    uploaded_files,
    files_data: list[dict],
) -> list[dict] | None:
    """0-token COA table fast path for clean digital PDFs & DOCX tables."""
    all_items: list[dict] = []

    if uploaded_files:
        files_seq = uploaded_files if isinstance(uploaded_files, list) else [uploaded_files]
        for uf in files_seq:
            fname = str(getattr(uf, "name", "") or "")
            low = fname.lower()
            try:
                uf.seek(0)
                raw = uf.read()
                uf.seek(0)
            except Exception:
                continue
            if not raw or len(raw) < 64:
                continue
            if low.endswith(".pdf"):
                try:
                    analyses = analyze_pdf_pages(raw, file_name=fname)
                    coa_rows = extract_digital_coa_table(pages=analyses, file_name=fname)
                    if coa_rows:
                        all_items.extend(coa_rows)
                except Exception as exc:
                    logger.debug("Deterministic PDF COA check skipped (%s): %s", fname, exc)
            elif low.endswith(".docx"):
                try:
                    coa_rows = extract_digital_coa_table(docx_bytes=raw, file_name=fname)
                    if coa_rows:
                        all_items.extend(coa_rows)
                except Exception as exc:
                    logger.debug("Deterministic DOCX COA check skipped (%s): %s", fname, exc)

    if not all_items and files_data:
        for fd in files_data:
            if not isinstance(fd, dict):
                continue
            mime = str(fd.get("mime_type", "")).lower()
            fname = str(fd.get("file_name") or fd.get("name") or "COA.pdf")
            if mime != "application/pdf" and not fname.lower().endswith(".pdf"):
                continue
            try:
                raw = base64.b64decode(fd.get("data", ""))
            except Exception:
                continue
            if not raw or len(raw) < 64:
                continue
            try:
                analyses = analyze_pdf_pages(raw, file_name=fname)
                coa_rows = extract_digital_coa_table(pages=analyses, file_name=fname)
                if coa_rows:
                    all_items.extend(coa_rows)
            except Exception as exc:
                logger.debug("Deterministic files_data COA check skipped (%s): %s", fname, exc)

    return all_items if len(all_items) >= 2 else None


def _preprocess_pharmacopoeia_files_data(
    files_data: list[dict],
    source_label: str,
    monograph_name: str | None = None,
    audit_info_out: dict | None = None,
) -> list[dict]:
    """Strip 'Delete the following:' & auxiliary boilerplate from text/plain pharmacopoeia payloads."""
    is_pharma = any(
        kw in str(source_label or "")
        for kw in ("Dược điển", "Pharmacopoeia", "USP", "BP", "EP", "JP", "CP", "DĐVN", "Tiêu chuẩn", "TCCS")
    )
    if not is_pharma or not files_data:
        return files_data

    processed: list[dict] = []
    revisions_all = []
    chapters_all: list[str] = []
    dropped_total = 0

    for item in files_data:
        if not isinstance(item, dict):
            processed.append(item)
            continue
        if str(item.get("mime_type", "")).lower().startswith("text/") and item.get("data"):
            try:
                raw_txt = base64.b64decode(item["data"]).decode("utf-8", errors="replace")
                if len(raw_txt.strip()) >= 80:
                    sl = parse_pharmacopoeia_text(raw_txt, target_monograph=monograph_name)
                    if sl.clean_text:
                        new_item = dict(item)
                        new_item["data"] = base64.b64encode(sl.clean_text.encode("utf-8")).decode("utf-8")
                        processed.append(new_item)
                        revisions_all.extend(sl.revisions)
                        for ch in sl.general_chapters:
                            if ch not in chapters_all:
                                chapters_all.append(ch)
                        dropped_total += sl.dropped_boilerplate_chars
                        if audit_info_out is not None and not audit_info_out.get("clean_text"):
                            audit_info_out["clean_text"] = sl.clean_text
                            audit_info_out["monograph_slice"] = sl
                        continue
            except Exception as exc:
                logger.debug("Pharmacopoeia preprocessing skipped for '%s': %s", item.get("file_name"), exc)
        processed.append(item)

    if revisions_all or dropped_total:
        logger.info(
            "[PharmacopoeiaParser] %s: removed %d Delete/revision directive(s), %d boilerplate chars.",
            source_label, len([r for r in revisions_all if r.directive == "delete"]), dropped_total,
        )
    if audit_info_out is not None:
        audit_info_out["revisions"] = revisions_all
        audit_info_out["general_chapters"] = chapters_all
        audit_info_out["dropped_boilerplate_chars"] = dropped_total

    return processed


def _validate_scanned_criteria(items):
    """Tầng validation ngữ nghĩa sau khi AI trả kết quả quét."""

    def _norm(s):
        if not s:
            return ""
        s = str(s).replace("đ", "d").replace("Đ", "d")
        nfkd = unicodedata.normalize("NFKD", s.lower())
        cleaned = "".join(c for c in nfkd if not unicodedata.combining(c))
        return re.sub(r"[^a-z0-9 /\-\.]", " ", cleaned).strip()

    HEAVY_METAL_KEYWORDS = {
        "lead": ("Chì / Lead", re.compile(r"(?:\b(?:lead|plumbum)\b|(?-i:\bPb\b))", re.IGNORECASE)),
        "nickel": ("Nickel / Nickel", re.compile(r"(?:\bnickel\b|(?-i:\bNi\b))", re.IGNORECASE)),
        "arsenic": ("Asen / Arsenic", re.compile(r"(?:\b(?:arsenic|arsen)\b|(?-i:\bAs\b))", re.IGNORECASE)),
        "mercury": ("Thủy ngân / Mercury", re.compile(r"(?:\b(?:mercury|mercurium)\b|(?-i:\bHg\b))", re.IGNORECASE)),
        "cadmium": ("Cadmi / Cadmium", re.compile(r"(?:\b(?:cadmium|cadmi)\b|(?-i:\bCd\b))", re.IGNORECASE)),
        "cobalt": ("Cobalt / Cobalt", re.compile(r"(?:\bcobalt\b|(?-i:\bCo\b))", re.IGNORECASE)),
        "copper": ("Đồng / Copper", re.compile(r"(?:\bcopper\b|(?-i:\bCu\b))", re.IGNORECASE)),
        "vanadium": ("Vanadi / Vanadium", re.compile(r"(?:\b(?:vanadium|vanadi)\b|(?-i:\bV\b))", re.IGNORECASE)),
        "chromium": ("Crom / Chromium", re.compile(r"(?:\b(?:chromium|crom)\b|(?-i:\bCr\b))", re.IGNORECASE)),
        "selenium": ("Selen / Selenium", re.compile(r"(?:\b(?:selenium|selen)\b|(?-i:\bSe\b))", re.IGNORECASE)),
    }

    LOD_EXCLUSIONS = ("insoluble", "khong tan", "endotoxin", "noi doc to")
    LOD_NAME_RE = re.compile(
        r"(?<!\w)(?:mat khoi luong|loss on drying|ham luong nuoc|water content|ham am|moisture|lod|water)(?!\w)"
    )

    ION_COMPONENT_IMPURITY_TOKENS = (
        "impurity", "impurities", "tap chat", "related", "clorid", "chloride",
        "content of", "ham luong",
    )
    ION_ELEMENT_WORDS = {
        "potassium", "kali", "sodium", "natri", "calcium", "calci",
        "magnesium", "magnesi", "chloride", "clorid", "iron", "sat", "zinc", "kem",
    }

    validated = []
    for item in items:
        if not isinstance(item, dict):
            validated.append(item)
            continue

        name = item.get("ten_chi_tieu", "").strip()
        limit = item.get("gioi_han", "").strip()
        norm_name = _norm(name)
        norm_limit = _norm(limit)

        # Rule 3: LOD / Water cannot have mg/kg, ppm, ppb (exclude insoluble matter & endotoxins)
        if limit and not any(ex in norm_name for ex in LOD_EXCLUSIONS) and LOD_NAME_RE.search(norm_name):
            if re.search(r"\b(mg/kg|ppm|ppb|µg/kg|ug/kg)\b", limit, re.IGNORECASE):
                logger.info("[VALIDATION-B1-R3] LOD/Water wrong unit: '%s' -> '%s'", name, limit)
                item = dict(item)
                item["gioi_han"] = ""
                item["_validation_warning"] = (
                    f"Gioi han '{limit}' co don vi mg/kg khong hop le cho chi tieu LOD/Water. "
                    "Vui long kiem tra lai tai lieu goc."
                )

        # Rule 4: Qualitative criteria cannot be assigned numeric % alone
        QUALITATIVE_NAMES = {
            "dinh tinh", "identification", "cam quan", "tinh chat",
            "appearance", "characters", "do tan", "solubility",
        }
        if any(kw in norm_name for kw in QUALITATIVE_NAMES) and limit:
            if re.fullmatch(r"\s*\d+[\.,]?\d*\s*%\s*", limit.strip()):
                logger.info("[VALIDATION-B1-R4] Qualitative numeric %% limit: '%s' -> '%s'", name, limit)
                item = dict(item)
                item["gioi_han"] = ""
                item["_validation_warning"] = (
                    f"Chi tieu dinh tinh/cam quan '{name}' khong nen co gioi han so '{limit}'. "
                    "Hay de trong hoac viet 'Dat / Passes test'."
                )

        # Rule 5: pH must be in 0-14 range (strip USP <...>, EP X.Y.Z, 1 in N, 25°C, 5%, durations first)
        is_ph_name = norm_name.strip() in {"ph", "ph dung dich", "ph solution"} or norm_name.startswith("ph ")
        if is_ph_name and limit:
            limit_for_ph = re.sub(
                r"(?i)\b(?:USP|NF|EP|BP|JP|DĐVN|DDVN|Ph\.?\s*Eur\.?)\s*(?:[<〈]\s*\d+[A-Za-z]?\s*[>〉]|\d+(?:\.\d+)+)\b",
                " ",
                limit,
            )
            limit_for_ph = re.sub(r"[<〈]\s*\d+[A-Za-z]?\s*[>〉]|\b\d+\.\d+\.\d+(?:\.\d+)?\b", " ", limit_for_ph)
            limit_for_ph = re.sub(r"(?i)\b\d+\s*(?:in|trong|:)\s*\d+\b", " ", limit_for_ph)
            limit_for_ph = re.sub(
                r"\d+(?:[.,]\d+)?\s*(?:(?i:°\s*[cf]|o\s*c|%|percent|per\s*cent|mg/ml|g/ml|g/l|µs|ml|mm|nm|phút|min|giờ)|(?:C|N|M|g|h)(?![A-Za-zÀ-ỹ0-9/]))",
                " ",
                limit_for_ph,
            )
            ph_numbers = re.findall(r"(?<![A-Za-z0-9.])([+-]?\d+(?:[.,]\d+)?)", limit_for_ph)
            if ph_numbers:
                ph_vals = [float(p.replace(",", ".")) for p in ph_numbers]
                if any(v < 0.0 or v > 14.0 for v in ph_vals):
                    logger.info("[VALIDATION-B1-R5] pH out of range 0-14: '%s' -> '%s'", name, limit)
                    item = dict(item)
                    item["_validation_warning"] = (
                        f"Gia tri pH '{limit}' vuot ngoai khoang 0-14. Co the bi nham gioi han cua chi tieu khac."
                    )

        # Rule 1: Assay cannot have limit < 50% (unless potency/concentration units OR ion/component/impurity assay)
        WATER_EXCLUSION = {"nuoc", "water", "moisture", "ham am", "am"}
        name_words = set(norm_name.split())
        has_salt_compound = bool(_SALT_ESTER_ACID_RE.search(norm_name)) and not (
            name_words & {"chloride", "clorid"} and not (name_words & {"potassium", "kali", "sodium", "natri", "calcium", "calci"})
        )
        is_ion_or_component_assay = (
            any(tok in norm_name for tok in ("impurity", "impurities", "tap chat", "related"))
            or (
                bool(name_words & ION_ELEMENT_WORDS)
                and not has_salt_compound
            )
            or (
                any(tok in norm_name for tok in ION_COMPONENT_IMPURITY_TOKENS)
                and not has_salt_compound
            )
        )
        is_assay_name = (
            ("assay" in name_words or "dinh luong" in norm_name)
            and not any(w in name_words for w in WATER_EXCLUSION)
            and not is_ion_or_component_assay
        )
        has_potency_unit = bool(
            limit
            and re.search(
                r"\b(IU|UI|USP\s*U|U/mg|U/g|MU/g|IU/mg|IU/g|IU/mL|UI/mg|UI/mL|U/mL|"
                r"mEq/g|mmol/g|mg/100g|mg/g|mcg/mg|µg/mg|mg/mL|mg/ml|mg/tablet|mg/capsule)\b",
                limit,
                re.IGNORECASE,
            )
        )
        if is_assay_name and limit and not has_potency_unit:
            pct_numbers = re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:%|percent\b|per\s*cent\b)", limit, re.IGNORECASE)
            if pct_numbers:
                all_values = []
                for pn in pct_numbers:
                    try:
                        all_values.append(float(pn.replace(",", ".")))
                    except ValueError:
                        pass
                if all_values and max(all_values) < 50.0:
                    logger.info("[VALIDATION] Assay limit < 50%%: '%s' -> '%s'", name, limit)
                    item = dict(item)
                    item["gioi_han"] = ""
                    item["_validation_warning"] = (
                        f"Gioi han '{limit}' phat hien sai logic (< 50% khong phai gioi han Dinh luong). "
                        "Vui long kiem tra lai tu tai lieu goc."
                    )

        # Rule 2: Heavy metals misnamed as Acid value
        has_metal_unit = bool(re.search(r"\b(mg/kg|ppm|ppb|µg/kg|ug/kg)\b", limit, re.IGNORECASE))
        if has_metal_unit:
            correct_name = None
            for _key, (display_name, kw_pat) in HEAVY_METAL_KEYWORDS.items():
                if kw_pat.search(limit):
                    correct_name = display_name
                    break
            if not correct_name:
                correct_name = "Kim loại nặng / Heavy metals"

            BAD_NAMES_FOR_METALS = {"chi so acid", "acid value", "chi so a xit", "acidity"}
            if any(bad in norm_name for bad in BAD_NAMES_FOR_METALS):
                logger.info("[VALIDATION] Heavy metal misnamed '%s' -> '%s'", name, correct_name)
                item = dict(item)
                item["ten_chi_tieu"] = correct_name
                item["_validation_warning"] = (
                    f"Ten '{name}' sua thanh '{correct_name}' "
                    "vi gioi han co don vi mg/kg (kim loai nang, khong phai chi so acid)."
                )

        # Rule 6: Identification D (Water) standardization
        if "dinh tinh d" in norm_name or "identification d" in norm_name:
            if not limit or any(kw in norm_limit for kw in ["water", "test", "xem", "tests", "nuoc"]):
                item = dict(item)
                item["gioi_han"] = "Đáp ứng phép thử Hàm lượng nước (xem mục nước) / Complies with the test for water"

        validated.append(item)

    return validated


def tcnl_scan_criteria_and_limits(
    uploaded_files,
    source_label,
    provider,
    model,
    google_keys,
    openai_keys,
    bilingual=True,
    files_data=None,
    monograph_name=None,
    enable_second_pass_audit: bool = False,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
    pdf_mode: str | None = None,
    audit_info_out: dict | None = None,
):
    """Quét 1 rổ tài liệu (Dược điển, COA, MOA, TCCS), trả về [{ten_chi_tieu, gioi_han}]."""
    if files_data is None:
        if not uploaded_files:
            return []
        files_data = _prepare_files_compat(uploaded_files, pdf_mode=pdf_mode)
    if not files_data:
        return []

    raw_bytes_for_key = _files_data_raw_bytes(files_data)
    total_input_bytes = sum(len(b) for b in raw_bytes_for_key)
    cache_key = make_scan_cache_key(
        raw_bytes_for_key,
        source_label=source_label,
        monograph_name=monograph_name or "",
        bilingual=bilingual,
        pdf_mode=pdf_mode or "raw",
        enable_second_pass_audit=enable_second_pass_audit,
    )
    cached_items = get_cached_extraction(cache_key, total_input_bytes=total_input_bytes)
    if isinstance(cached_items, list) and cached_items:
        logger.info("[ExtractionCache HIT] %s (%d items, 0 AI tokens).", source_label, len(cached_items))
        return cached_items

    # 0-token Digital COA Table Fast Path
    if "COA" in str(source_label or "").upper():
        coa_fast = _try_deterministic_coa_extract(uploaded_files, files_data)
        if coa_fast:
            validated_coa = _validate_scanned_criteria(coa_fast)
            if audit_info_out is not None:
                audit_info_out["coa_fast_path"] = True
            set_cached_extraction(
                cache_key, validated_coa, kind="tcnl_scan_coa", total_input_bytes=total_input_bytes
            )
            logger.info("[Digital COA FastPath] %s: extracted %d items at 0 AI tokens.", source_label, len(validated_coa))
            return validated_coa

    processed_files = _preprocess_pharmacopoeia_files_data(
        files_data,
        source_label=source_label,
        monograph_name=monograph_name,
        audit_info_out=audit_info_out,
    )

    use_schema = _supports_object_schema(model)
    schema_arg = TCNL_SCAN_SCHEMA if use_schema else None
    system_prompt = build_tcnl_scan_prompt(
        source_label=source_label,
        bilingual=bilingual,
        model=model,
        monograph_name=monograph_name,
        use_object_wrapper=use_schema,
    )

    eff_tier = task_tier or "extraction"
    eff_label = task_label or "Quét chỉ tiêu TCNL"

    def _call_scan_with_truncation_guard(sys_p: str, usr_p: str, f_payload: list[dict]) -> str:
        try:
            return call_ai_engine_compat(
                sys_p,
                usr_p,
                provider, model, google_keys, openai_keys,
                is_json=True, temperature=temperature, files=f_payload,
                response_schema=schema_arg,
                thinking_level=thinking_level,
                max_output_tokens=max_output_tokens,
                task_tier=eff_tier,
                task_label=eff_label,
                fallback_models=fallback_models,
                raise_on_max_tokens=True,
            )
        except ai_handler.MaxTokensTruncatedError as trunc_err:
            boosted_tokens = max(32768, (max_output_tokens or 16384) * 2)
            logger.warning(
                "tcnl_scan (%s) hit MAX_TOKENS; retrying with max_output_tokens=%d.",
                source_label, boosted_tokens,
            )
            try:
                return call_ai_engine_compat(
                    sys_p,
                    usr_p,
                    provider, model, google_keys, openai_keys,
                    is_json=True, temperature=temperature, files=f_payload,
                    response_schema=schema_arg,
                    thinking_level=thinking_level,
                    max_output_tokens=boosted_tokens,
                    task_tier=eff_tier,
                    task_label=eff_label,
                    fallback_models=fallback_models,
                    raise_on_max_tokens=False,
                )
            except Exception:
                return trunc_err.partial_text

    try:
        ai_text = _call_scan_with_truncation_guard(
            system_prompt,
            f"Quét tất cả chỉ tiêu và giới hạn từ tài liệu {source_label}.",
            processed_files,
        )
        if not ai_text:
            return []

        if "gemma" in model.lower():
            stripped = ai_text.strip()
            if stripped.startswith("```"):
                lines_r = stripped.split("\n")
                if lines_r[-1].strip() == "```":
                    lines_r = lines_r[1:-1]
                elif lines_r[0].strip().startswith("```"):
                    lines_r = lines_r[1:]
                ai_text = "\n".join(lines_r).strip()

        res = safe_json_loads(ai_text, expected_type="dict" if use_schema else "list")
        scanned_list = [_clean_scan_item(it) for it in _unwrap_scan_items(res)]

        if processed_files and (enable_second_pass_audit or (0 < len(scanned_list) < 3)):
            try:
                scanned_names_preview = [it.get("ten_chi_tieu", "") for it in scanned_list]
                audit_system_prompt = build_tcnl_scan_audit_prompt(
                    source_label=source_label,
                    scanned_names_preview=scanned_names_preview,
                    bilingual=bilingual,
                    monograph_name=monograph_name,
                    use_object_wrapper=use_schema,
                )
                audit_ai_text = _call_scan_with_truncation_guard(
                    audit_system_prompt,
                    f"Kiểm toán lại tài liệu {source_label} để tìm các chỉ tiêu bị bỏ sót.",
                    processed_files,
                )
                if audit_ai_text:
                    if "gemma" in model.lower():
                        s_aud = audit_ai_text.strip()
                        if s_aud.startswith("```"):
                            lines_aud = s_aud.split("\n")
                            if lines_aud[-1].strip() == "```":
                                lines_aud = lines_aud[1:-1]
                            elif lines_aud[0].strip().startswith("```"):
                                lines_aud = lines_aud[1:]
                            audit_ai_text = "\n".join(lines_aud).strip()
                    aud_res = safe_json_loads(audit_ai_text, expected_type="dict" if use_schema else "list")
                    aud_items = _unwrap_scan_items(aud_res)
                    if aud_items:
                        existing_names_norm = {_normalize_name(x.get("ten_chi_tieu", "")) for x in scanned_list}
                        added_count = 0
                        for missed_it in aud_items:
                            cleaned_missed = _clean_scan_item(missed_it)
                            m_name = cleaned_missed.get("ten_chi_tieu", "")
                            norm_m = _normalize_name(m_name)
                            if norm_m and norm_m not in existing_names_norm:
                                scanned_list.append(cleaned_missed)
                                existing_names_norm.add(norm_m)
                                added_count += 1
                        if added_count > 0:
                            logger.info(
                                "[AI Self-Audit] Đã bổ sung %d chỉ tiêu bị sót từ %s.",
                                added_count, source_label,
                            )
            except Exception as e_aud:
                logger.warning("Lưu ý kiểm toán bổ sung (%s): %s", source_label, e_aud)

        scanned_list = _validate_scanned_criteria(scanned_list)
        if scanned_list:
            set_cached_extraction(
                cache_key, scanned_list, kind="tcnl_scan", total_input_bytes=total_input_bytes
            )
        return scanned_list
    except Exception as e:
        err_msg = f"Lỗi tcnl_scan ({source_label}): {str(e)}\n{traceback.format_exc()}"
        logger.error(err_msg)
        raise Exception(err_msg)
