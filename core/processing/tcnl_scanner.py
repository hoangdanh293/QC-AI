# -*- coding: utf-8 -*-
"""
TCNL criteria + specification scanner with semantic post-validation and 2nd-pass audit.
"""

import logging
import re
import traceback
import unicodedata

from core.processing._ai_bridge import call_ai_engine_compat, clean_translation_prefix_compat
from core.processing.criteria_matcher import _normalize_name
from core.processing.file_ingestion import prepare_file_for_ai
from core.processing.json_repair import safe_json_loads
from core.processing.prompt_builders import (
    build_tcnl_scan_audit_prompt,
    build_tcnl_scan_prompt,
)

logger = logging.getLogger(__name__)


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
        "lead": ("Chì / Lead", ["lead", "plumbum", " pb "]),
        "nickel": ("Nickel / Nickel", ["nickel", " ni "]),
        "arsenic": ("Asen / Arsenic", ["arsenic", "arsen", " as "]),
        "mercury": ("Thủy ngân / Mercury", ["mercury", "mercurium", " hg "]),
        "cadmium": ("Cadmi / Cadmium", ["cadmium", "cadmi", " cd "]),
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

        # Rule 3: LOD / Water cannot have mg/kg, ppm, ppb
        LOD_NAMES = {
            "mat khoi luong", "loss on drying", "ham luong nuoc", "water content",
            "ham am", "moisture", "lod", "water",
        }
        if any(kw in norm_name for kw in LOD_NAMES) and limit:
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

        # Rule 5: pH must be in 0-14 range (excluding measurement unit numbers like 25°C, 5%)
        is_ph_name = norm_name.strip() in {"ph", "ph dung dich", "ph solution"} or norm_name.startswith("ph ")
        if is_ph_name and limit:
            limit_for_ph = re.sub(
                r"\d+(?:[.,]\d+)?\s*(?:(?i:°\s*[cf]|o\s*c|%|mg/ml|g/ml|g/l|µs|ml|mm|nm|phút|min|giờ)|(?:C|N|M|g|h)(?![A-Za-zÀ-ỹ0-9/]))",
                " ",
                limit,
            )
            ph_numbers = re.findall(r"(\d+(?:[.,]\d+)?)", limit_for_ph)
            if ph_numbers:
                ph_vals = [float(p.replace(",", ".")) for p in ph_numbers]
                if any(v > 14.0 for v in ph_vals):
                    logger.info("[VALIDATION-B1-R5] pH out of range 0-14: '%s' -> '%s'", name, limit)
                    item = dict(item)
                    item["_validation_warning"] = (
                        f"Gia tri pH '{limit}' vuot ngoai khoang 0-14. Co the bi nham gioi han cua chi tieu khac."
                    )

        # Rule 1: Assay cannot have limit < 50% (unless potency units)
        WATER_EXCLUSION = {"nuoc", "water", "moisture", "ham am", "am"}
        is_assay_name = (
            "assay" in norm_name.split() or "dinh luong" in norm_name
        ) and not any(w in norm_name.split() for w in WATER_EXCLUSION)
        has_potency_unit = bool(
            limit
            and re.search(
                r"\b(IU|UI|USP\s*U|U/mg|IU/mg|IU/g|UI/mg|mg/g|mcg/mg|µg/mg|mg/mL|mg/ml|mg/tablet|mg/capsule)\b",
                limit,
                re.IGNORECASE,
            )
        )
        if is_assay_name and limit and not has_potency_unit:
            pct_numbers = re.findall(r"(\d+(?:[.,]\d+)?)\s*%", limit)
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
            norm_limit_lower = limit.lower()
            correct_name = None
            for _key, (display_name, keywords) in HEAVY_METAL_KEYWORDS.items():
                if any(kw in norm_limit_lower for kw in keywords):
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
):
    """Quét 1 rổ tài liệu (Dược điển, COA, MOA, TCCS), trả về [{ten_chi_tieu, gioi_han}]."""
    if files_data is None:
        if not uploaded_files:
            return []
        files_data = prepare_file_for_ai(uploaded_files)
    if not files_data:
        return []

    system_prompt = build_tcnl_scan_prompt(
        source_label=source_label,
        bilingual=bilingual,
        model=model,
        monograph_name=monograph_name,
    )

    eff_tier = task_tier or "extraction"
    eff_label = task_label or "Quét chỉ tiêu TCNL"

    try:
        ai_text = call_ai_engine_compat(
            system_prompt,
            f"Quét tất cả chỉ tiêu và giới hạn từ tài liệu {source_label}.",
            provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature, files=files_data,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=eff_tier,
            task_label=eff_label,
            fallback_models=fallback_models,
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

        res = safe_json_loads(ai_text, expected_type="list")

        scanned_list = []
        if isinstance(res, list):
            scanned_list = res
        elif isinstance(res, dict):
            for k, v in res.items():
                if isinstance(v, list):
                    scanned_list = v
                    break

        for item in scanned_list:
            if isinstance(item, dict):
                item["ten_chi_tieu"] = clean_translation_prefix_compat(item.get("ten_chi_tieu", "")).strip()
                item["gioi_han"] = clean_translation_prefix_compat(item.get("gioi_han", "")).strip()

        if files_data and (enable_second_pass_audit or (0 < len(scanned_list) < 3)):
            try:
                scanned_names_preview = [it.get("ten_chi_tieu", "") for it in scanned_list]
                audit_system_prompt = build_tcnl_scan_audit_prompt(
                    source_label=source_label,
                    scanned_names_preview=scanned_names_preview,
                    bilingual=bilingual,
                )
                audit_ai_text = call_ai_engine_compat(
                    audit_system_prompt,
                    f"Kiểm toán lại tài liệu {source_label} để tìm các chỉ tiêu bị bỏ sót.",
                    provider, model, google_keys, openai_keys,
                    is_json=True, temperature=temperature, files=files_data,
                    thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens,
                    task_tier=eff_tier,
                    task_label=eff_label,
                    fallback_models=fallback_models,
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
                    aud_res = safe_json_loads(audit_ai_text, expected_type="list")
                    if isinstance(aud_res, list) and len(aud_res) > 0:
                        existing_names_norm = {_normalize_name(x.get("ten_chi_tieu", "")) for x in scanned_list}
                        added_count = 0
                        for missed_it in aud_res:
                            if isinstance(missed_it, dict):
                                m_name = clean_translation_prefix_compat(missed_it.get("ten_chi_tieu", "")).strip()
                                m_gh = clean_translation_prefix_compat(missed_it.get("gioi_han", "")).strip()
                                norm_m = _normalize_name(m_name)
                                if norm_m and norm_m not in existing_names_norm:
                                    scanned_list.append({"ten_chi_tieu": m_name, "gioi_han": m_gh})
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
        return scanned_list
    except Exception as e:
        err_msg = f"Lỗi tcnl_scan ({source_label}): {str(e)}\n{traceback.format_exc()}"
        logger.error(err_msg)
        raise Exception(err_msg)
