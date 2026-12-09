# -*- coding: utf-8 -*-
"""
HSNL (Ho So Kiem Nghiem Nguyen Lieu) extraction pipeline:
metadata scan, deep per-source/parallel extraction, and bilingual slash cleanup.
"""

import ast
import concurrent.futures
import json
import logging
import re

from core.processing._ai_bridge import call_ai_engine_compat, clean_translation_prefix_compat
from core.processing.file_ingestion import prepare_file_for_ai
from core.processing.json_repair import safe_json_loads
from core.processing.prompt_builders import (
    build_deep_extract_prompt,
    build_extract_from_source_prompt,
    build_extract_from_source_retry_prompt,
    build_extract_other_criteria_prompt,
    build_phase_1_scan_metadata_prompt,
)
from core.processing.style_cache import (
    get_dynamic_method_instructions,
    get_personal_style_instructions,
    get_relevant_method_instructions,
    get_relevant_style_examples,
)

logger = logging.getLogger(__name__)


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
):
    """
    Giai đoạn 1: Quét Metadata và Tên các chỉ tiêu (Phục vụ cho Bảng Ma Trận).
    """
    if not uploaded_files:
        return {"Danh_sach_TEN_cac_chi_tieu": []}

    files_data = prepare_file_for_ai(uploaded_files)
    system_prompt = build_phase_1_scan_metadata_prompt()

    try:
        ai_text = call_ai_engine_compat(
            system_prompt,
            "Scan document metadata and list all test criteria names.",
            provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature, files=files_data,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "extraction",
            task_label=task_label or "Quét thông tin HSNL",
            fallback_models=fallback_models,
        )
        if not ai_text:
            return {"Danh_sach_TEN_cac_chi_tieu": []}
        return safe_json_loads(ai_text, expected_type="dict") or {"Danh_sach_TEN_cac_chi_tieu": []}
    except Exception as e:
        logger.warning("Lỗi Node 1 (Scan Metadata): %s", e)
        return {"Danh_sach_TEN_cac_chi_tieu": []}


def _build_criteria_desc_lines(
    criteria_subset: dict,
    criteria_master: dict,
    method_library: dict,
    source_label: str | None = None,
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
            if tu_dien:
                desc += f"    + Hướng dẫn dịch/từ điển: {tu_dien}\n"
            if quy_tac and isinstance(quy_tac, dict):
                desc += "    + Quy tắc phân biệt ngữ cảnh (Dạy AI):\n"
                for src_type, rule_text in quy_tac.items():
                    if rule_text.strip():
                        if source_label is not None:
                            is_current = (
                                " (BẮT BUỘC ÁP DỤNG cho nguồn hiện tại)"
                                if src_type.lower() == source_label.lower()
                                else ""
                            )
                            desc += f"      * Đối với {src_type}{is_current}: {rule_text.strip()}\n"
                        else:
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
    criteria_desc = _build_criteria_desc_lines(criteria_subset, criteria_master, method_library)
    system_prompt = build_deep_extract_prompt(
        criteria_desc=criteria_desc,
        dictionary_rules=dictionary_rules,
        training_instructions=training_instructions,
        personal_style_str=personal_style_str,
        style_examples_str=style_examples_str,
        bilingual=bilingual,
    )

    try:
        ai_text = call_ai_engine_compat(
            system_prompt,
            "Bóc tách chi tiết các chỉ tiêu được yêu cầu.",
            provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature, files=all_files,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "extraction",
            task_label=task_label or "Bóc tách chỉ tiêu HSNL",
            fallback_models=fallback_models,
        )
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
                    "ten": clean_translation_prefix_compat(v.get("ten", "").strip()),
                    "yeu_cau": clean_translation_prefix_compat(v.get("yeu_cau", "").strip()),
                    "gioi_han": clean_translation_prefix_compat(v.get("gioi_han", "").strip()),
                    "duoc_dien": clean_translation_prefix_compat(v.get("duoc_dien", "").strip()),
                    "tieu_chuan": clean_translation_prefix_compat(v.get("tieu_chuan", "").strip()),
                    "coa": clean_translation_prefix_compat(v.get("coa", "").strip()),
                    "moa": clean_translation_prefix_compat(v.get("moa", "").strip()),
                    "phu_luc": clean_translation_prefix_compat(v.get("phu_luc", "").strip()),
                    "chot": clean_translation_prefix_compat(v.get("chot", "").strip()),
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
):
    """Điều phối bóc tách đa luồng siêu tốc cho Thì 2."""
    if not criteria_config:
        return {}

    files_data_main = prepare_file_for_ai(uploaded_files_main)
    files_data_extra = prepare_file_for_ai(uploaded_files_extra)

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

    criteria_desc = _build_criteria_desc_lines(
        criteria_subset, criteria_master, method_library, source_label=source_label
    )
    system_prompt = build_extract_from_source_prompt(
        source_label=source_label,
        criteria_desc=criteria_desc,
        dictionary_rules=dictionary_rules,
        training_instructions=training_instructions,
        personal_style_str=personal_style_str,
        style_examples_str=style_examples_str,
        bilingual=bilingual,
        model=model,
        criteria_keys=list(criteria_subset.keys()),
    )

    try:
        ai_text = call_ai_engine_compat(
            system_prompt,
            f"Bóc tách chi tiết phương pháp từ {source_label}.",
            provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature, files=files_data,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "extraction",
            task_label=task_label or "Bóc tách chỉ tiêu HSNL",
            fallback_models=fallback_models,
        )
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
                    "ten": clean_translation_prefix_compat(v.get("ten", "").strip()),
                    "yeu_cau": clean_translation_prefix_compat(v.get("yeu_cau", "").strip()),
                    "gioi_han": clean_translation_prefix_compat(v.get("gioi_han", "").strip()),
                    "sop_text": clean_translation_prefix_compat(v.get("sop_text", "").strip()),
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
                        is_json=True, temperature=temperature, files=files_data,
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
                                    rv.get("sop_text", "").strip() or rv.get("yeu_cau", "").strip()
                                ):
                                    result[k] = {
                                        "ten": clean_translation_prefix_compat(rv.get("ten", "").strip()),
                                        "yeu_cau": clean_translation_prefix_compat(rv.get("yeu_cau", "").strip()),
                                        "gioi_han": clean_translation_prefix_compat(rv.get("gioi_han", "").strip()),
                                        "sop_text": clean_translation_prefix_compat(rv.get("sop_text", "").strip()),
                                    }
                except Exception as retry_err:
                    logger.warning("[Gemma Retry] Lỗi retry (%s): %s", source_label, retry_err)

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

    keys = list(criteria_config.keys())
    is_gemma = "gemma" in model.lower()
    if not chunk_size or chunk_size <= 0:
        chunk_size = 3 if is_gemma else 6

    criteria_batches = []
    for i in range(0, len(keys), chunk_size):
        batch_keys = keys[i:i + chunk_size]
        criteria_batches.append({k: criteria_config[k] for k in batch_keys})

    warmup_tasks = []
    parallel_tasks = []
    for label, files_data in source_files_dict.items():
        if files_data and criteria_batches:
            warmup_tasks.append((label, files_data, criteria_batches[0]))
            for batch_dict in criteria_batches[1:]:
                parallel_tasks.append((label, files_data, batch_dict))
    if extra_files_data and criteria_batches:
        warmup_tasks.append(("Phụ lục", extra_files_data, criteria_batches[0]))
        for batch_dict in criteria_batches[1:]:
            parallel_tasks.append(("Phụ lục", extra_files_data, batch_dict))

    total_tasks = len(warmup_tasks) + len(parallel_tasks)
    if total_tasks == 0:
        empty_entry = {
            "ten": "", "yeu_cau": "", "gioi_han": "",
            "duoc_dien": "", "tieu_chuan": "", "coa": "", "moa": "", "phu_luc": "",
            "chot": "XOA_HANG",
        }
        return {k: empty_entry.copy() for k in criteria_config.keys()}

    source_results = {}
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

    _run_task_group(warmup_tasks)
    if parallel_tasks:
        _run_task_group(parallel_tasks)

    merged = {}
    _CHOT_SENTINELS = {"XOA_HANG", "XOA_DONG", "NONE", "NULL", "N/A", "KHÔNG CÓ"}
    for k in criteria_config.keys():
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
):
    """Mắt thần quét lại file một lần nữa để nhặt những chỉ tiêu bị bỏ quên."""
    files_data_main = prepare_file_for_ai(uploaded_files_main)
    files_data_extra = prepare_file_for_ai(uploaded_files_extra)
    all_files = files_data_main + files_data_extra

    training_instructions, _, _ = get_dynamic_method_instructions()
    system_prompt = build_extract_other_criteria_prompt(existing_names, training_instructions)

    try:
        ai_text = call_ai_engine_compat(
            system_prompt,
            "Quét tìm các chỉ tiêu ngoại lệ.",
            provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature, files=all_files,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "extraction",
            task_label=task_label or "Quét bù chỉ tiêu HSNL",
            fallback_models=fallback_models,
        )
        if not ai_text:
            return []
        res = safe_json_loads(ai_text, expected_type="list")

        if isinstance(res, list):
            return res
        if isinstance(res, dict):
            for k, v in res.items():
                if isinstance(v, list):
                    return v
        return []
    except Exception as exc:
        logger.warning("node_phase_2_extract_other_criteria failed: %s", exc)
        return []
