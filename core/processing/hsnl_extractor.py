# -*- coding: utf-8 -*-
"""
HSNL (Ho So Kiem Nghiem Nguyen Lieu) extraction pipeline:
metadata scan, deep per-source/parallel extraction, and bilingual slash cleanup.
"""

import ast
import base64
import concurrent.futures
import json
import logging
import re

from core import ai_handler
from core.processing._ai_bridge import call_ai_engine_compat, clean_translation_prefix_compat
from core.processing.criteria_matcher import match_criteria_id_by_name, normalize_search_name
from core.processing.extraction_cache import (
    get_cached_extraction,
    make_scan_cache_key,
    make_sop_cache_key,
    set_cached_extraction,
)
from core.processing.file_ingestion import prepare_file_for_ai
from core.processing.general_chapters_kb import format_general_chapters_context
from core.processing.json_repair import safe_json_loads
from core.processing.pharmacopoeia_parser import parse_pharmacopoeia_text, slice_monograph_for_batch
from core.processing.prompt_builders import (
    build_deep_extract_prompt,
    build_extract_from_source_prompt,
    build_extract_from_source_retry_prompt,
    build_extract_other_criteria_prompt,
    build_phase_1_scan_metadata_prompt,
)
from core.processing.schemas import (
    HSNL_OTHER_CRITERIA_SCHEMA,
    HSNL_SCAN_METADATA_SCHEMA,
    build_hsnl_deep_extract_schema,
    build_hsnl_extract_from_source_schema,
)
from core.processing.style_cache import (
    get_personal_style_instructions,
    get_relevant_method_instructions,
    get_relevant_style_examples,
)

logger = logging.getLogger(__name__)


def _prepare_files_compat(uploaded_files, pdf_mode: str | None = "auto_layout") -> list[dict]:
    if not uploaded_files:
        return []
    if pdf_mode is None:
        return prepare_file_for_ai(uploaded_files)
    try:
        return prepare_file_for_ai(uploaded_files, pdf_mode=pdf_mode)
    except TypeError:
        return prepare_file_for_ai(uploaded_files)


def _preprocess_pharma_payloads(
    files_data: list[dict] | None,
    *,
    source_label: str = "Dược điển",
    monograph_name: str | None = None,
    criteria_names: list[str] | None = None,
) -> tuple[list[dict], str]:
    """
    Strip 'Delete the following:' & auxiliary boilerplate from text/plain pharmacopoeia payloads
    via `pharmacopoeia_parser`, and build compact General Chapters KB context.
    """
    if not files_data:
        return [], ""
    is_pharma = any(
        kw in str(source_label or "")
        for kw in ("Dược điển", "Pharmacopoeia", "USP", "BP", "EP", "JP", "CP", "DĐVN", "Tiêu chuẩn", "TCCS")
    )
    if not is_pharma:
        return list(files_data), ""

    out_files: list[dict] = []
    kb_blocks: list[str] = []
    for item in files_data:
        if not isinstance(item, dict):
            out_files.append(item)
            continue
        if str(item.get("mime_type", "")).lower().startswith("text/") and item.get("data"):
            try:
                raw_txt = base64.b64decode(item["data"]).decode("utf-8", errors="replace")
                if len(raw_txt.strip()) >= 80:
                    sl = parse_pharmacopoeia_text(raw_txt, target_monograph=monograph_name)
                    clean_txt = (
                        slice_monograph_for_batch(sl, criteria_names or [])
                        if (criteria_names and len(sl.clean_text) > 25000)
                        else sl.clean_text
                    )
                    if clean_txt:
                        new_item = dict(item)
                        new_item["data"] = base64.b64encode(clean_txt.encode("utf-8")).decode("utf-8")
                        out_files.append(new_item)
                        refs_src = sl.general_chapters or clean_txt
                        kb_txt = format_general_chapters_context(
                            refs_src,
                            tests_section_text=sl.sections.get("TESTS", ""),
                            bilingual=True,
                        )
                        if kb_txt:
                            kb_blocks.append(kb_txt)
                        continue
            except Exception as exc:
                logger.debug("HSNL pharmacopoeia preprocessing skipped (%s): %s", item.get("file_name"), exc)
        out_files.append(item)

    return out_files, "\n".join(kb_blocks)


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


def _dedupe_dictionary_rules(
    dictionary_rules: str,
    criteria_subset: dict,
    criteria_master: dict,
) -> str:
    """Drop criteria_master dictionary lines already injected via training_instructions."""
    raw = str(dictionary_rules or "").strip()
    if not raw or not criteria_master:
        return raw

    covered_terms: set[str] = set()
    for k, c_info in criteria_master.items():
        if not isinstance(c_info, dict):
            continue
        # get_relevant_method_instructions already emits _format_definition_block (with tu_dien_dich)
        # for every requested criterion and every global concept (cap_do_phan_muc != 2).
        try:
            cap = int(c_info.get("cap_do_phan_muc", 2))
        except (TypeError, ValueError):
            cap = 2
        if k in criteria_subset or cap != 2:
            td = str(c_info.get("tu_dien_dich", "")).strip()
            if td:
                covered_terms.add(td.lower())

    kept_lines: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        norm_line = stripped.lstrip("-•* ").strip().lower()
        if norm_line in covered_terms:
            continue
        if any(term and term in norm_line for term in covered_terms):
            continue
        kept_lines.append(line)
    return "\n".join(kept_lines).strip()


def _extract_text_from_files_data(files_data: list[dict] | None) -> str:
    """Best-effort text extraction from text/plain and digital PDF payloads."""
    chunks: list[str] = []
    for item in files_data or []:
        if not isinstance(item, dict):
            continue
        mime = str(item.get("mime_type", "")).lower()
        b64_val = item.get("data", "")
        if not b64_val:
            continue
        try:
            raw = base64.b64decode(b64_val)
        except Exception:
            continue
        if mime.startswith("text/"):
            chunks.append(raw.decode("utf-8", errors="replace"))
        elif mime == "application/pdf" and len(raw) >= 64:
            try:
                import fitz
                doc = fitz.open(stream=raw, filetype="pdf")
                try:
                    txt = "\n".join((p.get_text("text") or "") for p in doc).strip()
                    if len(txt) >= 40:
                        chunks.append(txt)
                finally:
                    doc.close()
            except Exception:
                pass
    return "\n".join(chunks).strip()


_DINH_TINH_SUBKEYS = (
    "dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c",
    "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f",
)
_COA_PROCEDURE_RE = re.compile(
    r"\b("
    r"chromatographic|mobile\s+phase|flow\s+rate|injection\s+volume|wavelength|"
    r"column|buffer\s+solution|standard\s+solution|assay\s+preparation|"
    r"test\s+solution|dissolve\s+about|weigh\s+accurately|titrate\s+with|"
    r"system\s+suitability|absorbance|cách\s+tiến\s+hành|pha\s+động|"
    r"tốc\s+độ\s+dòng|dung\s+dịch\s+chuẩn|dung\s+dịch\s+thử|cân\s+chính\s+xác"
    r")\b",
    re.IGNORECASE,
)


def _prune_unused_dinh_tinh_keys(
    criteria_config: dict,
    source_files_dict: dict,
    extra_files_data: list | None = None,
) -> dict:
    """Avoid expanding `dinh_tinh` into 7 keys unless source docs contain sub-tests A..F."""
    if "dinh_tinh" not in criteria_config:
        return criteria_config
    present_subs = [k for k in _DINH_TINH_SUBKEYS if k in criteria_config]
    if not present_subs:
        return criteria_config

    non_coa_files: list[dict] = []
    for lbl, flist in (source_files_dict or {}).items():
        if str(lbl or "").strip().upper() != "COA" and flist:
            non_coa_files.extend(flist)
    if extra_files_data:
        non_coa_files.extend(extra_files_data)
    if not non_coa_files:
        for flist in (source_files_dict or {}).values():
            if flist:
                non_coa_files.extend(flist)

    full_text = _extract_text_from_files_data(non_coa_files)
    if len(full_text) < 80:
        return criteria_config

    detected_letters: set[str] = set()
    for m in re.finditer(
        r"(?:^|\n|\b(?:identification|định\s*tính|phép\s*thử|test)\s+)([a-f])(?:[\.\:\)\s]|$)",
        full_text,
        re.IGNORECASE,
    ):
        detected_letters.add(m.group(1).lower())
    # Also detect `A.` / `B.` / `C.` inside Identification section
    ident_match = re.search(
        r"\b(?:IDENTIFICATION|ĐỊNH\s*TÍNH)\b([\s\S]{0,4000}?)(?:\n\s*(?:TESTS|IMPURITIES|ASSAY|SPECIFIC\s+TESTS|PHÉP\s+THỬ)\b|$)",
        full_text,
        re.IGNORECASE,
    )
    if ident_match:
        for lm in re.finditer(r"(?:^|\n|\s)([A-F])[\.\:\)]\s+", ident_match.group(1)):
            detected_letters.add(lm.group(1).lower())

    pruned: dict = {}
    for k, v in criteria_config.items():
        if k in _DINH_TINH_SUBKEYS:
            letter = k.rsplit("_", 1)[-1].lower()
            if letter not in detected_letters:
                continue
        pruned[k] = v
    return pruned


def _coa_has_procedure_text(files_data: list[dict] | None) -> bool | None:
    """Return False if readable COA text contains no procedure instructions, True if it does, None if unreadable."""
    coa_text = _extract_text_from_files_data(files_data)
    if len(coa_text) < 40:
        return None
    return bool(_COA_PROCEDURE_RE.search(coa_text))


def _build_coa_direct_results(
    criteria_config: dict,
    coa_files_data: list[dict] | None,
    scanned_coa_criteria: list[dict] | None = None,
) -> dict[str, dict[str, str]]:
    """Populate COA limit fields directly at 0 AI tokens when COA has no procedures."""
    direct: dict[str, dict[str, str]] = {}
    scanned_rows = [r for r in (scanned_coa_criteria or []) if isinstance(r, dict)]
    try:
        _, criteria_master, _ = get_relevant_method_instructions(
            target_criteria_ids=list(criteria_config.keys())
        )
    except Exception:
        criteria_master = {}

    for k, cfg_val in criteria_config.items():
        matched_row = None
        k_norm = normalize_search_name(k.replace("_", " "))
        ten_norm = (
            normalize_search_name(cfg_val.get("ten", ""))
            if isinstance(cfg_val, dict)
            else ""
        )
        for row in scanned_rows:
            r_name = str(row.get("ten_chi_tieu") or "").strip()
            if not r_name:
                continue
            r_norm = normalize_search_name(r_name)
            matched_id = match_criteria_id_by_name(r_name, criteria_master) if criteria_master else None
            if (
                matched_id == k
                or (k_norm and k_norm in r_norm)
                or (ten_norm and ten_norm in r_norm)
                or (k == "dinh_luong" and ("assay" in r_norm or "dinh luong" in r_norm))
                or (k in ("tinh_chat", "cam_quan") and any(tok in r_norm for tok in ("appearance", "description", "characters", "tinh chat", "cam quan")))
            ):
                matched_row = row
                break
        if matched_row:
            gh = str(matched_row.get("gioi_han") or "").strip()
            direct[k] = {
                "ten": str(matched_row.get("ten_chi_tieu") or "").strip(),
                "yeu_cau": gh,
                "gioi_han": gh,
                "sop_text": "",
            }
        else:
            direct[k] = {"ten": "", "yeu_cau": "", "gioi_han": "", "sop_text": ""}
    return direct


def extract_sop_text_from_value(v):
    if not v:
        return ""

    if isinstance(v, dict):
        for key in [
            "chot", "sop_text", "duoc_dien", "tieu_chuan",
            "coa", "moa", "phu_luc", "noi_dung", "cach_tien_hanh",
        ]:
            val = v.get(key, "")
            if val and isinstance(val, str) and val.strip():
                return val.strip()
        str_vals = [val for val in v.values() if isinstance(val, str) and val.strip()]
        if str_vals:
            valid_vals = [val for val in str_vals if len(val) > 20]
            if valid_vals:
                return max(valid_vals, key=len).strip()
            return max(str_vals, key=len).strip()
        return str(v)

    if isinstance(v, str):
        v_stripped = v.strip()
        if (v_stripped.startswith("{") and v_stripped.endswith("}")) or (
            v_stripped.startswith("[") and v_stripped.endswith("]")
        ):
            try:
                parsed = json.loads(v_stripped)
                if isinstance(parsed, dict):
                    return extract_sop_text_from_value(parsed)
            except Exception:
                pass

            try:
                parsed = ast.literal_eval(v_stripped)
                if isinstance(parsed, dict):
                    return extract_sop_text_from_value(parsed)
            except Exception:
                pass

    return str(v).strip()


def node_phase_1_scan_metadata(
    uploaded_files,
    provider,
    model,
    google_keys,
    openai_keys,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
    monograph_name: str | None = None,
    pdf_mode: str | None = "auto_layout",
):
    """
    Giai đoạn 1: Quét Metadata và Tên các chỉ tiêu (Phục vụ cho Bảng Ma Trận).
    """
    if not uploaded_files:
        return {"Danh_sach_TEN_cac_chi_tieu": []}

    files_data = _prepare_files_compat(uploaded_files, pdf_mode=pdf_mode)
    files_data, _ = _preprocess_pharma_payloads(files_data, source_label="Dược điển", monograph_name=monograph_name)
    raw_bytes = _files_data_raw_bytes(files_data)
    total_bytes = sum(len(b) for b in raw_bytes)
    cache_key = make_scan_cache_key(
        raw_bytes,
        source_label="HSNL_METADATA",
        monograph_name=monograph_name or "",
        bilingual=True,
        pdf_mode=pdf_mode or "raw",
        enable_second_pass_audit=False,
    )
    cached = get_cached_extraction(cache_key, total_input_bytes=total_bytes)
    if isinstance(cached, dict) and cached.get("Danh_sach_TEN_cac_chi_tieu"):
        return cached

    system_prompt = build_phase_1_scan_metadata_prompt(monograph_name=monograph_name)

    try:
        ai_text = call_ai_engine_compat(
            system_prompt,
            "Scan document metadata and list all test criteria names.",
            provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature, files=files_data,
            response_schema=HSNL_SCAN_METADATA_SCHEMA,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "extraction",
            task_label=task_label or "Quét thông tin HSNL",
            fallback_models=fallback_models,
        )
        if not ai_text:
            return {"Danh_sach_TEN_cac_chi_tieu": []}
        parsed = safe_json_loads(ai_text, expected_type="dict") or {"Danh_sach_TEN_cac_chi_tieu": []}
        if isinstance(parsed, dict) and parsed.get("Danh_sach_TEN_cac_chi_tieu"):
            set_cached_extraction(cache_key, parsed, kind="hsnl_metadata", total_input_bytes=total_bytes)
        return parsed
    except Exception as e:
        logger.warning("Lỗi Node 1 (Scan Metadata): %s", e)
        return {"Danh_sach_TEN_cac_chi_tieu": []}


def _build_criteria_desc_lines(
    criteria_subset: dict,
    criteria_master: dict,
    method_library: dict,
    source_label: str | None = None,
    include_master_details: bool = False,
) -> str:
    criteria_desc_lines = []
    for k, v in criteria_subset.items():
        if k in criteria_master:
            c_info = criteria_master[k]
            ten_ct = c_info.get("ten_hien_thi", k)
            lenh_ai = c_info.get("lenh_ai_trich_xuat", v)
            tu_dien = c_info.get("tu_dien_dich", "")
            methods = c_info.get("phuong_phap_ap_dung", [])
            quy_tac = c_info.get("quy_tac_ngu_canh", {})

            desc = f'  - Mã chỉ tiêu: "{k}"\n'
            desc += f"    + Tên chỉ tiêu: {ten_ct}\n"
            desc += f"    + Lệnh trích xuất: {lenh_ai}\n"
            if include_master_details and tu_dien:
                desc += f"    + Hướng dẫn dịch/từ điển: {tu_dien}\n"
            if quy_tac and isinstance(quy_tac, dict):
                if source_label is not None:
                    for src_type, rule_text in quy_tac.items():
                        if rule_text.strip() and src_type.lower() == source_label.lower():
                            desc += f"    + Quy tắc ưu tiên cho {src_type} (BẮT BUỘC ÁP DỤNG): {rule_text.strip()}\n"
                elif include_master_details:
                    desc += "    + Quy tắc phân biệt ngữ cảnh (Dạy AI):\n"
                    for src_type, rule_text in quy_tac.items():
                        if rule_text.strip():
                            desc += f"      * Khi bóc tách từ nguồn {src_type}: {rule_text.strip()}\n"
            if isinstance(methods, (list, tuple, set)) and methods:
                method_lines = []
                for m_id in methods:
                    if m_id in method_library:
                        m_info = method_library[m_id]
                        line = f'      * Phương pháp: {m_info.get("ten_phuong_phap", m_id)} (Mã: {m_id})'
                        cau_truc = m_info.get("cau_truc_dau_ra", {})
                        if isinstance(cau_truc, dict) and cau_truc:
                            tags_csv = ", ".join(str(tk) for tk in cau_truc.keys())
                            line += f" — Các tag bắt buộc: {tags_csv}"
                        method_lines.append(line + "\n")
                if method_lines:
                    desc += "    + Phương pháp áp dụng liên quan:\n" + "".join(method_lines)
            criteria_desc_lines.append(desc)
        else:
            criteria_desc_lines.append(f'  - Mã chỉ tiêu: "{k}"\n    + Lệnh trích xuất/Tên chỉ tiêu: {v}')
    return "\n".join(criteria_desc_lines)


def worker_task_deep_extract(
    files_data_main,
    files_data_extra,
    criteria_subset,
    dictionary_rules,
    provider,
    model,
    google_keys,
    openai_keys,
    bilingual=True,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
):
    """Task chạy ngầm cho Giai đoạn 2: Bóc tách SOP chi tiết."""
    all_files = files_data_main + files_data_extra

    training_instructions, criteria_master, method_library = get_relevant_method_instructions(
        target_criteria_ids=list(criteria_subset.keys())
    )
    personal_style_str = get_personal_style_instructions()
    style_examples_str = get_relevant_style_examples(
        target_criteria_ids=list(criteria_subset.keys()),
        max_examples=1 if "gemma" in model.lower() else 2,
    )
    criteria_desc = _build_criteria_desc_lines(
        criteria_subset, criteria_master, method_library, include_master_details=False
    )
    deduped_dict_rules = _dedupe_dictionary_rules(dictionary_rules, criteria_subset, criteria_master)
    system_prompt = build_deep_extract_prompt(
        criteria_desc=criteria_desc,
        dictionary_rules=deduped_dict_rules,
        training_instructions=training_instructions,
        personal_style_str=personal_style_str,
        style_examples_str=style_examples_str,
        bilingual=bilingual,
    )
    schema = build_hsnl_deep_extract_schema(list(criteria_subset.keys()))

    try:
        try:
            ai_text = call_ai_engine_compat(
                system_prompt,
                "Bóc tách chi tiết các chỉ tiêu được yêu cầu.",
                provider, model, google_keys, openai_keys,
                is_json=True, temperature=temperature, files=all_files,
                response_schema=schema,
                thinking_level=thinking_level,
                max_output_tokens=max_output_tokens,
                task_tier=task_tier or "extraction",
                task_label=task_label or "Bóc tách chỉ tiêu HSNL",
                fallback_models=fallback_models,
                raise_on_max_tokens=True,
            )
        except ai_handler.MaxTokensTruncatedError as trunc_err:
            if len(criteria_subset) > 1:
                keys = list(criteria_subset.keys())
                mid = max(1, len(keys) // 2)
                logger.warning(
                    "worker_task_deep_extract MAX_TOKENS on %d keys; halving into %d + %d.",
                    len(keys), mid, len(keys) - mid,
                )
                left = {k: criteria_subset[k] for k in keys[:mid]}
                right = {k: criteria_subset[k] for k in keys[mid:]}
                res_left = worker_task_deep_extract(
                    files_data_main, files_data_extra, left,
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual=bilingual, thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens, temperature=temperature,
                    task_tier=task_tier, task_label=task_label, fallback_models=fallback_models,
                )
                res_right = worker_task_deep_extract(
                    files_data_main, files_data_extra, right,
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual=bilingual, thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens, temperature=temperature,
                    task_tier=task_tier, task_label=task_label, fallback_models=fallback_models,
                )
                return {**res_left, **res_right}
            ai_text = trunc_err.partial_text
        if not ai_text:
            return {}
        parsed_res = safe_json_loads(ai_text, expected_type="dict")
        if not isinstance(parsed_res, dict):
            parsed_dict = {}
            if isinstance(parsed_res, list):
                for item in parsed_res:
                    if isinstance(item, dict):
                        for key_field in ["id", "ma_chi_tieu", "key", "ma_id"]:
                            if key_field in item and item[key_field] in criteria_subset:
                                parsed_dict[item[key_field]] = item
                                break
                        else:
                            for ik, iv in item.items():
                                if ik in criteria_subset:
                                    parsed_dict[ik] = iv
            parsed_res = parsed_dict

        normalized_res = {}
        for k in criteria_subset.keys():
            v = parsed_res.get(k, {})
            if isinstance(v, dict):
                normalized_res[k] = {
                    "ten": clean_translation_prefix_compat(str(v.get("ten") or "").strip()),
                    "yeu_cau": clean_translation_prefix_compat(str(v.get("yeu_cau") or "").strip()),
                    "gioi_han": clean_translation_prefix_compat(str(v.get("gioi_han") or "").strip()),
                    "duoc_dien": clean_translation_prefix_compat(str(v.get("duoc_dien") or "").strip()),
                    "tieu_chuan": clean_translation_prefix_compat(str(v.get("tieu_chuan") or "").strip()),
                    "coa": clean_translation_prefix_compat(str(v.get("coa") or "").strip()),
                    "moa": clean_translation_prefix_compat(str(v.get("moa") or "").strip()),
                    "phu_luc": clean_translation_prefix_compat(str(v.get("phu_luc") or "").strip()),
                    "chot": clean_translation_prefix_compat(str(v.get("chot") or "").strip()),
                }
            else:
                val_text = extract_sop_text_from_value(v)
                normalized_res[k] = {
                    "ten": "",
                    "yeu_cau": "",
                    "gioi_han": "",
                    "duoc_dien": "",
                    "tieu_chuan": "",
                    "coa": "",
                    "moa": "",
                    "phu_luc": "",
                    "chot": clean_translation_prefix_compat(val_text).strip(),
                }
            chot_upper = normalized_res[k]["chot"].upper()
            if not normalized_res[k]["chot"] or chot_upper in ["NONE", "NULL", "KHÔNG", "KHÔNG CÓ", "{}"]:
                if k == "dinh_tinh":
                    normalized_res[k]["chot"] = "XOA_DONG"
                else:
                    normalized_res[k]["chot"] = "XOA_HANG"

        return normalized_res
    except Exception as e:
        logger.error("worker_task_deep_extract failed: %s", e, exc_info=True)
        return {
            k: {
                "ten": "",
                "yeu_cau": "",
                "gioi_han": "",
                "duoc_dien": "",
                "phu_luc": "",
                "chot": f"LỖI_HỆ_THỐNG: {str(e)}",
            }
            for k in criteria_subset.keys()
        }


def node_phase_2_deep_extract(
    uploaded_files_main,
    uploaded_files_extra,
    criteria_config,
    dictionary_rules,
    provider,
    model,
    google_keys,
    openai_keys,
    chunk_size=None,
    max_workers=None,
    bilingual=True,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
    pdf_mode: str | None = "auto_layout",
):
    """Điều phối bóc tách đa luồng siêu tốc cho Thì 2."""
    if not criteria_config:
        return {}

    files_data_main = _prepare_files_compat(uploaded_files_main, pdf_mode=pdf_mode)
    files_data_extra = _prepare_files_compat(uploaded_files_extra, pdf_mode=pdf_mode)
    files_data_main, _ = _preprocess_pharma_payloads(files_data_main, source_label="Dược điển")

    keys = list(criteria_config.keys())
    if chunk_size is None or chunk_size <= 0:
        chunk_size = max(1, (len(keys) + 1) // 2)

    batches = [{k: criteria_config[k] for k in keys[i:i + chunk_size]} for i in range(0, len(keys), chunk_size)]

    merged_json = {}
    if max_workers is None or max_workers <= 0:
        safe_workers = min(3, len(batches))
    else:
        safe_workers = min(max_workers, len(batches))
        safe_workers = max(1, safe_workers)

    if len(batches) == 1:
        try:
            merged_json.update(
                worker_task_deep_extract(
                    files_data_main, files_data_extra, batches[0],
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual,
                    thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens,
                    temperature=temperature,
                    task_tier=task_tier,
                    task_label=task_label,
                    fallback_models=fallback_models,
                )
            )
        except Exception as e:
            logger.warning("Lỗi batch extraction: %s", e)
    else:
        # Cache Warm-up Gate: run Batch 1 synchronously before Batch 2..N
        try:
            merged_json.update(
                worker_task_deep_extract(
                    files_data_main, files_data_extra, batches[0],
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual,
                    thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens,
                    temperature=temperature,
                    task_tier=task_tier,
                    task_label=task_label,
                    fallback_models=fallback_models,
                )
            )
        except Exception as e:
            logger.warning("Lỗi batch 1 warm-up extraction: %s", e)

        remaining_batches = batches[1:]
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(safe_workers, len(remaining_batches))
        ) as executor:
            futures = [
                executor.submit(
                    worker_task_deep_extract,
                    files_data_main, files_data_extra, batch,
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual,
                    thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens,
                    temperature=temperature,
                    task_tier=task_tier,
                    task_label=task_label,
                    fallback_models=fallback_models,
                )
                for batch in remaining_batches
            ]
            for future in concurrent.futures.as_completed(futures):
                try:
                    merged_json.update(future.result())
                except Exception as e:
                    logger.warning("Lỗi batch extraction: %s", e)

    return merged_json


def worker_task_extract_from_source(
    source_label,
    files_data,
    criteria_subset,
    dictionary_rules,
    provider,
    model,
    google_keys,
    openai_keys,
    bilingual=True,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
):
    """Bóc tách SOP từ MỘT nguồn tài liệu duy nhất cho các chỉ tiêu được giao."""
    if not files_data or not criteria_subset:
        return {k: {"ten": "", "yeu_cau": "", "gioi_han": "", "sop_text": ""} for k in criteria_subset.keys()}

    raw_bytes = _files_data_raw_bytes(files_data)
    total_bytes = sum(len(b) for b in raw_bytes)
    batch_cache_key = make_sop_cache_key(
        raw_bytes,
        criterion_name=f"HSNL::{source_label}::{','.join(sorted(criteria_subset.keys()))}",
        gioi_han_chot=json.dumps({k: criteria_subset[k] for k in sorted(criteria_subset.keys())}, ensure_ascii=False, sort_keys=True),
        bilingual=bilingual,
    )
    cached_batch = get_cached_extraction(batch_cache_key, total_input_bytes=total_bytes)
    if isinstance(cached_batch, dict) and all(k in cached_batch for k in criteria_subset.keys()):
        return cached_batch

    training_instructions, criteria_master, method_library = get_relevant_method_instructions(
        target_criteria_ids=list(criteria_subset.keys())
    )
    personal_style_str = get_personal_style_instructions()
    _is_gemma_worker = "gemma" in model.lower()
    _is_coa_source = str(source_label or "").strip().upper() == "COA"
    style_examples_str = get_relevant_style_examples(
        target_criteria_ids=list(criteria_subset.keys()),
        max_examples=0 if _is_coa_source else (1 if _is_gemma_worker else 2),
    )

    cleaned_files_data, kb_ctx = _preprocess_pharma_payloads(
        files_data,
        source_label=source_label,
        criteria_names=[str(v) for v in criteria_subset.values()],
    )
    if kb_ctx:
        training_instructions = f"{training_instructions}\n\n{kb_ctx}"

    criteria_desc = _build_criteria_desc_lines(
        criteria_subset, criteria_master, method_library, source_label=source_label, include_master_details=False
    )
    deduped_dict_rules = _dedupe_dictionary_rules(dictionary_rules, criteria_subset, criteria_master)
    system_prompt = build_extract_from_source_prompt(
        source_label=source_label,
        criteria_desc=criteria_desc,
        dictionary_rules=deduped_dict_rules,
        training_instructions=training_instructions,
        personal_style_str=personal_style_str,
        style_examples_str=style_examples_str,
        bilingual=bilingual,
        model=model,
        criteria_keys=list(criteria_subset.keys()),
    )
    schema = build_hsnl_extract_from_source_schema(list(criteria_subset.keys()))

    try:
        try:
            ai_text = call_ai_engine_compat(
                system_prompt,
                f"Bóc tách chi tiết phương pháp từ {source_label}.",
                provider, model, google_keys, openai_keys,
                is_json=True, temperature=temperature, files=cleaned_files_data,
                response_schema=schema,
                thinking_level=thinking_level,
                max_output_tokens=max_output_tokens,
                task_tier=task_tier or "extraction",
                task_label=task_label or "Bóc tách chỉ tiêu HSNL",
                fallback_models=fallback_models,
                raise_on_max_tokens=True,
            )
        except ai_handler.MaxTokensTruncatedError as trunc_err:
            if len(criteria_subset) > 1:
                keys = list(criteria_subset.keys())
                mid = max(1, len(keys) // 2)
                logger.warning(
                    "worker_task_extract_from_source (%s) MAX_TOKENS on %d keys; halving into %d + %d.",
                    source_label, len(keys), mid, len(keys) - mid,
                )
                left = {k: criteria_subset[k] for k in keys[:mid]}
                right = {k: criteria_subset[k] for k in keys[mid:]}
                res_left = worker_task_extract_from_source(
                    source_label, files_data, left,
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual=bilingual, thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens, temperature=temperature,
                    task_tier=task_tier, task_label=task_label, fallback_models=fallback_models,
                )
                res_right = worker_task_extract_from_source(
                    source_label, files_data, right,
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual=bilingual, thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens, temperature=temperature,
                    task_tier=task_tier, task_label=task_label, fallback_models=fallback_models,
                )
                return {**res_left, **res_right}
            ai_text = trunc_err.partial_text
        if not ai_text:
            return {k: {"ten": "", "yeu_cau": "", "gioi_han": "", "sop_text": ""} for k in criteria_subset.keys()}

        parsed = safe_json_loads(ai_text, expected_type="dict")

        is_corrupted = False
        if isinstance(parsed, dict):
            for pk, pv in parsed.items():
                if isinstance(pv, str) and pv.strip() in ["{", "}", "[", "]"]:
                    is_corrupted = True
                    break
                elif isinstance(pv, dict):
                    for sub_pk, sub_pv in pv.items():
                        if isinstance(sub_pv, str) and sub_pv.strip() in ["{", "}", "[", "]"]:
                            is_corrupted = True
                            break
        else:
            is_corrupted = True

        if is_corrupted:
            logger.warning(
                "Corrupted or invalid JSON from AI (%s), requested keys=%s, parsed=%r",
                source_label,
                list(criteria_subset.keys()),
                parsed,
            )

        if not isinstance(parsed, dict):
            parsed_dict = {}
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict):
                        for key_field in ["id", "ma_chi_tieu", "key", "ma_id"]:
                            if key_field in item and item[key_field] in criteria_subset:
                                parsed_dict[item[key_field]] = item
                                break
                        else:
                            for ik, iv in item.items():
                                if ik in criteria_subset:
                                    parsed_dict[ik] = iv
            parsed = parsed_dict

        result = {}
        for k in criteria_subset.keys():
            v = parsed.get(k, {})
            if isinstance(v, dict):
                result[k] = {
                    "ten": clean_translation_prefix_compat(str(v.get("ten") or "").strip()),
                    "yeu_cau": clean_translation_prefix_compat(str(v.get("yeu_cau") or "").strip()),
                    "gioi_han": clean_translation_prefix_compat(str(v.get("gioi_han") or "").strip()),
                    "sop_text": clean_translation_prefix_compat(str(v.get("sop_text") or "").strip()),
                }
            else:
                val_text = extract_sop_text_from_value(v)
                result[k] = {
                    "ten": "",
                    "yeu_cau": "",
                    "gioi_han": "",
                    "sop_text": clean_translation_prefix_compat(val_text).strip() if v else "",
                }

        if "gemma" in model.lower():
            missing_keys = [
                k for k in criteria_subset.keys()
                if not result.get(k, {}).get("sop_text", "").strip()
                and not result.get(k, {}).get("yeu_cau", "").strip()
            ]
            missing_ratio = len(missing_keys) / max(len(criteria_subset), 1)
            if missing_ratio > 0.5 and missing_keys:
                logger.info(
                    "[Gemma Retry] %s: %d/%d chỉ tiêu trống -> retry...",
                    source_label, len(missing_keys), len(criteria_subset),
                )
                retry_subset = {k: criteria_subset[k] for k in missing_keys}
                retry_prompt = build_extract_from_source_retry_prompt(source_label, retry_subset)
                try:
                    retry_text = call_ai_engine_compat(
                        retry_prompt,
                        f"Extract criteria from {source_label} document.",
                        provider, model, google_keys, openai_keys,
                        is_json=True, temperature=temperature, files=cleaned_files_data,
                        thinking_level=thinking_level,
                        max_output_tokens=max_output_tokens,
                        task_tier=task_tier or "extraction",
                        task_label=task_label or "Bóc tách chỉ tiêu HSNL",
                        fallback_models=fallback_models,
                    )
                    if retry_text:
                        retry_parsed = safe_json_loads(retry_text, expected_type="dict")
                        if isinstance(retry_parsed, dict):
                            for k in missing_keys:
                                rv = retry_parsed.get(k, {})
                                if isinstance(rv, dict) and (
                                    str(rv.get("sop_text") or "").strip() or str(rv.get("yeu_cau") or "").strip()
                                ):
                                    result[k] = {
                                        "ten": clean_translation_prefix_compat(str(rv.get("ten") or "").strip()),
                                        "yeu_cau": clean_translation_prefix_compat(str(rv.get("yeu_cau") or "").strip()),
                                        "gioi_han": clean_translation_prefix_compat(str(rv.get("gioi_han") or "").strip()),
                                        "sop_text": clean_translation_prefix_compat(str(rv.get("sop_text") or "").strip()),
                                    }
                except Exception as retry_err:
                    logger.warning("[Gemma Retry] Lỗi retry (%s): %s", source_label, retry_err)

        if any(
            v.get("sop_text") or v.get("yeu_cau") or v.get("gioi_han")
            for v in result.values()
        ):
            set_cached_extraction(batch_cache_key, result, kind="hsnl_source", total_input_bytes=total_bytes)

        return result
    except Exception as e:
        logger.warning("Lỗi worker_task_extract_from_source (%s): %s", source_label, e)
        return {k: {"ten": "", "yeu_cau": "", "gioi_han": "", "sop_text": ""} for k in criteria_subset.keys()}


def clean_bilingual_slashes_to_vietnamese(text: str) -> str:
    """Loại bỏ phần tiếng Anh sau dấu gạch chéo ' / ' khi người dùng chọn đơn ngữ Tiếng Việt."""
    if not text or not isinstance(text, str):
        return text or ""

    lines = text.split("\n")
    cleaned_lines = []

    english_standalone_prefixes = [
        "method:", "requirement:", "acceptance criteria:", "test sample:", "procedure:",
        "loss on drying", "sulfated ash", "identification", "related substances", "assay",
    ]

    for line in lines:
        stripped = line.strip()
        if not stripped:
            cleaned_lines.append(line)
            continue

        if " / " in stripped:
            parts = stripped.split(" / ")
            cleaned_lines.append(parts[0].strip())
        elif " /" in stripped and not any(u in stripped.lower() for u in ["cfu/", "mg/", "ml/", "g/"]):
            parts = stripped.split(" /")
            cleaned_lines.append(parts[0].strip())
        elif "/ " in stripped and not any(u in stripped.lower() for u in ["/g", "/ml", "/kg", "/l", "/min", "/phút"]):
            parts = stripped.split("/ ")
            cleaned_lines.append(parts[0].strip())
        else:
            stripped_lower = stripped.lower()
            has_vietnamese_accent = bool(
                re.search(
                    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
                    stripped_lower,
                )
            )
            if not has_vietnamese_accent and any(stripped_lower.startswith(ep) for ep in english_standalone_prefixes):
                continue
            cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


def node_phase_2_deep_extract_v2(
    source_files_dict,
    extra_files_data,
    criteria_config,
    dictionary_rules,
    provider,
    model,
    google_keys,
    openai_keys,
    bilingual=True,
    chunk_size=6,
    max_workers=None,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
    scanned_coa_criteria: list[dict] | None = None,
    skip_coa_no_procedure: bool = True,
):
    """Bóc tách song song theo từng nguồn tài liệu riêng biệt kết hợp chia nhỏ chỉ tiêu."""
    if not criteria_config:
        return {}

    SOURCE_KEY_MAP = {
        "Dược điển": "duoc_dien",
        "Tiêu chuẩn nguyên liệu": "tieu_chuan",
        "COA": "coa",
        "MOA": "moa",
        "Phụ lục": "phu_luc",
    }
    PRIORITY_ORDER = ["phu_luc", "tieu_chuan", "duoc_dien", "coa", "moa"]

    effective_criteria = _prune_unused_dinh_tinh_keys(
        criteria_config,
        source_files_dict,
        extra_files_data,
    )

    keys = list(effective_criteria.keys())
    is_gemma = "gemma" in model.lower()
    if not chunk_size or chunk_size <= 0:
        chunk_size = 3 if is_gemma else 6

    criteria_batches = []
    for i in range(0, len(keys), chunk_size):
        batch_keys = keys[i:i + chunk_size]
        criteria_batches.append({k: effective_criteria[k] for k in batch_keys})

    source_results = {}
    warmup_tasks = []
    parallel_tasks = []
    for label, files_data in source_files_dict.items():
        if not (files_data and criteria_batches):
            continue
        if skip_coa_no_procedure and str(label or "").strip().upper() == "COA":
            coa_has_proc = _coa_has_procedure_text(files_data)
            if coa_has_proc is False or (scanned_coa_criteria is not None and coa_has_proc is not True):
                logger.info("[HSNL FastPath] Skipping Deep Extract on COA (no procedure text detected).")
                source_results["coa"] = _build_coa_direct_results(
                    effective_criteria, files_data, scanned_coa_criteria=scanned_coa_criteria
                )
                continue
        warmup_tasks.append((label, files_data, criteria_batches[0]))
        for batch_dict in criteria_batches[1:]:
            parallel_tasks.append((label, files_data, batch_dict))
    if extra_files_data and criteria_batches:
        warmup_tasks.append(("Phụ lục", extra_files_data, criteria_batches[0]))
        for batch_dict in criteria_batches[1:]:
            parallel_tasks.append(("Phụ lục", extra_files_data, batch_dict))

    total_tasks = len(warmup_tasks) + len(parallel_tasks)
    if total_tasks == 0 and not source_results:
        empty_entry = {
            "ten": "", "yeu_cau": "", "gioi_han": "",
            "duoc_dien": "", "tieu_chuan": "", "coa": "", "moa": "", "phu_luc": "",
            "chot": "XOA_HANG",
        }
        return {k: empty_entry.copy() for k in effective_criteria.keys()}
    if max_workers is None or max_workers <= 0:
        n_keys = len(google_keys) if google_keys else 1
        safe_workers = min(n_keys * 2, total_tasks, 8)
    else:
        safe_workers = min(max_workers, total_tasks)
    safe_workers = max(1, safe_workers)

    def _run_task_group(task_group):
        if not task_group:
            return
        group_workers = max(1, min(safe_workers, len(task_group)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=group_workers) as executor:
            future_to_task = {
                executor.submit(
                    worker_task_extract_from_source,
                    label, files_data, batch_dict,
                    dictionary_rules, provider, model, google_keys, openai_keys,
                    bilingual,
                    thinking_level=thinking_level,
                    max_output_tokens=max_output_tokens,
                    temperature=temperature,
                    task_tier=task_tier,
                    task_label=task_label,
                    fallback_models=fallback_models,
                ): (label, batch_dict)
                for label, files_data, batch_dict in task_group
            }
            for future in concurrent.futures.as_completed(future_to_task):
                label, batch_dict = future_to_task[future]
                src_key = SOURCE_KEY_MAP.get(label, label.lower().replace(" ", "_"))
                if src_key not in source_results:
                    source_results[src_key] = {}
                try:
                    res_dict = future.result()
                    source_results[src_key].update(res_dict)
                except Exception as e:
                    logger.warning("Lỗi bóc tách nguồn '%s' cho batch %s: %s", label, list(batch_dict.keys()), e)
                    for k in batch_dict.keys():
                        source_results[src_key][k] = {"ten": "", "yeu_cau": "", "gioi_han": "", "sop_text": ""}

    if total_tasks > 0:
        _run_task_group(warmup_tasks)
        if parallel_tasks:
            _run_task_group(parallel_tasks)

    merged = {}
    _CHOT_SENTINELS = {"XOA_HANG", "XOA_DONG", "NONE", "NULL", "N/A", "KHÔNG CÓ"}
    for k in effective_criteria.keys():
        entry = {
            "ten": "", "yeu_cau": "", "gioi_han": "",
            "duoc_dien": "", "tieu_chuan": "", "coa": "", "moa": "", "phu_luc": "",
            "chot": "",
        }

        for src_key in PRIORITY_ORDER:
            if src_key not in source_results:
                continue
            entry[src_key] = source_results[src_key].get(k, {}).get("sop_text", "").strip()

        for src_key in PRIORITY_ORDER:
            src_data = source_results.get(src_key, {}).get(k, {})
            if src_data.get("sop_text", "").strip():
                if not entry["ten"]:
                    entry["ten"] = src_data.get("ten", "").strip()
                if not entry["yeu_cau"]:
                    entry["yeu_cau"] = src_data.get("yeu_cau", "").strip()
                if not entry["gioi_han"]:
                    entry["gioi_han"] = src_data.get("gioi_han", "").strip()

        if not entry["ten"]:
            for src_key in PRIORITY_ORDER:
                t = source_results.get(src_key, {}).get(k, {}).get("ten", "").strip()
                if t:
                    entry["ten"] = t
                    break
        if not entry["yeu_cau"]:
            for src_key in PRIORITY_ORDER:
                yc = source_results.get(src_key, {}).get(k, {}).get("yeu_cau", "").strip()
                if yc:
                    entry["yeu_cau"] = yc
                    break
        if not entry["gioi_han"]:
            for src_key in PRIORITY_ORDER:
                gh = source_results.get(src_key, {}).get(k, {}).get("gioi_han", "").strip()
                if gh:
                    entry["gioi_han"] = gh
                    break

        chot = ""
        for src_key in PRIORITY_ORDER:
            val = entry.get(src_key, "").strip()
            if val and val.upper() not in _CHOT_SENTINELS:
                chot = val
                break

        if not chot and entry.get("yeu_cau", "").strip():
            chot = f"[Chỉ có giới hạn, không có SOP chi tiết] {entry['yeu_cau']}"

        if not chot:
            chot = "XOA_HANG"
        chot_upper = chot.upper()
        if chot_upper in ["NONE", "NULL", "KHÔNG", "KHÔNG CÓ", "{}"]:
            chot = "XOA_DONG" if k == "dinh_tinh" else "XOA_HANG"

        entry["chot"] = chot
        merged[k] = entry

    return merged


def node_phase_2_extract_other_criteria(
    uploaded_files_main,
    uploaded_files_extra,
    existing_names,
    provider,
    model,
    google_keys,
    openai_keys,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
    pdf_mode: str | None = "auto_layout",
):
    """Mắt thần quét lại file một lần nữa để nhặt những chỉ tiêu bị bỏ quên."""
    files_data_main = _prepare_files_compat(uploaded_files_main, pdf_mode=pdf_mode)
    files_data_extra = _prepare_files_compat(uploaded_files_extra, pdf_mode=pdf_mode)
    files_data_main, _ = _preprocess_pharma_payloads(files_data_main, source_label="Dược điển")
    all_files = files_data_main + files_data_extra

    training_instructions, _, _ = get_relevant_method_instructions(
        target_criteria_names=list(existing_names) if existing_names else ["__unmapped_other__"]
    )
    system_prompt = build_extract_other_criteria_prompt(
        existing_names,
        training_instructions,
        use_object_wrapper=True,
    )

    try:
        ai_text = call_ai_engine_compat(
            system_prompt,
            "Quét tìm các chỉ tiêu ngoại lệ.",
            provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature, files=all_files,
            response_schema=HSNL_OTHER_CRITERIA_SCHEMA,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "extraction",
            task_label=task_label or "Quét bù chỉ tiêu HSNL",
            fallback_models=fallback_models,
        )
        if not ai_text:
            return []
        res = safe_json_loads(ai_text, expected_type="dict")
        if isinstance(res, dict):
            if isinstance(res.get("items"), list):
                return res["items"]
            for _k, v in res.items():
                if isinstance(v, list):
                    return v
        if isinstance(res, list):
            return res
        return []
    except Exception as exc:
        logger.warning("node_phase_2_extract_other_criteria failed: %s", exc)
        return []
