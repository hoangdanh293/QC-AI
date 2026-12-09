# -*- coding: utf-8 -*-
"""
TCNL semantic cross-document reconciliation, method generation, and monograph extraction.
"""

import concurrent.futures
import json
import logging
import re
import unicodedata
from difflib import SequenceMatcher

from core.processing._ai_bridge import call_ai_engine_compat, clean_translation_prefix_compat
from core.processing.criteria_matcher import _match_name_to_master, match_criteria_id_by_name
from core.processing.file_ingestion import extract_first_page_payload, prepare_file_for_ai
from core.processing.hsnl_extractor import (
    clean_bilingual_slashes_to_vietnamese,
    extract_sop_text_from_value,
)
from core.processing.json_repair import safe_json_loads
from core.processing.prompt_builders import (
    build_extract_monograph_name_prompt,
    build_reconciliation_prompt,
    build_reconciliation_user_prompt,
    build_tcnl_generate_methods_prompt,
    build_tcnl_generate_methods_retry_prompt,
)
from core.processing.style_cache import (
    get_dynamic_method_instructions,
    get_relevant_method_instructions,
)

logger = logging.getLogger(__name__)


def tcnl_ai_semantic_reconciliation(
    source_results_dict,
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
    """
    AI Semantic Alignment & Cross-Document Reconciliation Engine.
    """
    if not source_results_dict or not any(source_results_dict.values()):
        return []

    sources_json_str = json.dumps(source_results_dict, ensure_ascii=False, indent=2)
    system_prompt = build_reconciliation_prompt(bilingual=bilingual)
    prompt = build_reconciliation_user_prompt(sources_json_str)

    try:
        ai_text = call_ai_engine_compat(
            system_prompt, prompt, provider, model, google_keys, openai_keys,
            is_json=True, temperature=temperature,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "reasoning",
            task_label=task_label or "Đối chiếu pháp quy TCNL",
            fallback_models=fallback_models,
        )
        reconciled_list = []
        if ai_text:
            stripped = ai_text.strip()
            if stripped.startswith("```"):
                lines_r = stripped.split("\n")
                if lines_r[-1].strip() == "```":
                    lines_r = lines_r[1:-1]
                elif lines_r[0].strip().startswith("```"):
                    lines_r = lines_r[1:]
                ai_text = "\n".join(lines_r).strip()

            res = safe_json_loads(ai_text, expected_type="list")
            if isinstance(res, list) and len(res) > 0:
                reconciled_list = res
            elif isinstance(res, dict):
                for k, v in res.items():
                    if isinstance(v, list) and len(v) > 0:
                        reconciled_list = v
                        break

        if source_results_dict and isinstance(reconciled_list, list):
            try:
                _, _rec_criteria_master, _ = get_dynamic_method_instructions()
            except Exception:
                _rec_criteria_master = {}

            _ION_GROUP_MAP = {
                "kali": "K", "potassium": "K",
                "natri": "Na", "sodium": "Na",
                "sat": "Fe", "iron": "Fe",
                "nhom": "Al", "aluminium": "Al", "aluminum": "Al",
                "calci": "Ca", "calcium": "Ca",
                "magnesi": "Mg", "magnesium": "Mg",
                "kem": "Zn", "zinc": "Zn",
                "chi": "Pb", "lead": "Pb",
                "arsenic": "As", "arsen": "As",
                "barium": "Ba", "bari": "Ba",
                "clorid": "Cl", "clorua": "Cl", "chloride": "Cl", "chlorides": "Cl",
                "sulfat": "SO4", "sulfate": "SO4", "sulfates": "SO4",
                "bromid": "Br", "bromide": "Br", "bromides": "Br",
                "iodid": "I", "iodide": "I", "iodides": "I",
                "nitrit": "NO2", "nitrite": "NO2", "nitrites": "NO2",
                "phosphat": "PO4", "phosphate": "PO4", "phosphates": "PO4",
                "amoni": "NH4", "ammonium": "NH4",
                "ferrocyanide": "FeCN",
            }
            _SUBTEST_RE = re.compile(
                r"\b(?:tap|impurity|phep\s*thu|test|procedure)\s*([a-z0-9]+)\b",
                re.IGNORECASE,
            )

            def _rec_norm(txt):
                if not txt:
                    return ""
                s = str(txt).replace("đ", "d").replace("Đ", "d")
                nfkd = unicodedata.normalize("NFKD", s.lower())
                cleaned = "".join(c for c in nfkd if not unicodedata.combining(c))
                cleaned = re.sub(r"\(\s*[\d.]+\s*\)", " ", cleaned)
                return re.sub(r"[^a-z0-9\s]", " ", cleaned).strip()

            def _rec_segments(raw_name):
                segs = []
                full = _rec_norm(raw_name)
                if full:
                    segs.append(full)
                for part in str(raw_name or "").split("/"):
                    p = _rec_norm(part)
                    if p and p not in segs:
                        segs.append(p)
                return segs

            def _extract_ions(segs):
                ions = set()
                for seg in segs:
                    for w in seg.split():
                        if w in _ION_GROUP_MAP:
                            ions.add(_ION_GROUP_MAP[w])
                return ions

            def _extract_subtests(segs):
                subs = set()
                for seg in segs:
                    for m in _SUBTEST_RE.finditer(seg):
                        subs.add(m.group(1).lower())
                return subs

            def _classify_role(segs):
                joined = " ".join(segs)
                words = set(joined.split())
                if any(kw in joined for kw in ("nuoc", "water", "moisture", "ham am")):
                    return "water"
                if any(kw in joined for kw in ("tap chat", "related substances", "impurities", "impurity")):
                    return "impurity"
                if any(
                    kw in joined
                    for kw in (
                        "mat khoi luong", "loss on drying", "loss on ignition",
                        "tro sulfat", "sulfated ash", "residue on ignition", "can sau nung",
                    )
                ):
                    return "lod_ash"
                if ("dinh luong" in joined or "assay" in words) and not _extract_ions(segs):
                    return "assay"
                return "other"

            def _resolve_master_ids(raw_name, segs):
                ids = set()
                if not _rec_criteria_master:
                    return ids
                for cand in [raw_name] + [p.strip() for p in str(raw_name or "").split("/")]:
                    if not cand:
                        continue
                    mid = match_criteria_id_by_name(cand, _rec_criteria_master)
                    if mid:
                        if mid == "dinh_luong_hplc":
                            mid = "dinh_luong"
                        ids.add(mid)
                return ids

            def _build_entry_sig(raw_name):
                segs = _rec_segments(raw_name)
                return {
                    "segs": segs,
                    "ions": _extract_ions(segs),
                    "subs": _extract_subtests(segs),
                    "role": _classify_role(segs),
                    "mids": _resolve_master_ids(raw_name, segs),
                }

            def _has_conflict(sig_a, sig_b):
                if sig_a["ions"] != sig_b["ions"]:
                    return True
                if sig_a["subs"] and sig_b["subs"] and sig_a["subs"] != sig_b["subs"]:
                    return True
                if sig_a["role"] != "other" and sig_b["role"] != "other" and sig_a["role"] != sig_b["role"]:
                    return True
                return False

            def _entries_match(sig_a, sig_b):
                if _has_conflict(sig_a, sig_b):
                    return False
                if set(sig_a["segs"]) & set(sig_b["segs"]):
                    return True
                if sig_a["mids"] and sig_b["mids"] and (sig_a["mids"] & sig_b["mids"]):
                    return True
                for sa in sig_a["segs"]:
                    if len(sa) < 4:
                        continue
                    for sb in sig_b["segs"]:
                        if len(sb) < 4:
                            continue
                        if SequenceMatcher(None, sa, sb).ratio() >= 0.86:
                            return True
                return False

            reconciled_sigs = [_build_entry_sig(r_it.get("ten_chi_tieu", "")) for r_it in reconciled_list]
            _APPEARANCE_KEYS = {"cam quan", "tinh chat", "appearance", "characters", "description"}
            _APPEARANCE_SUBS = {
                "trang thai", "mau sac", "mau", "mui", "appearance", "color",
                "colour", "state", "odour", "cam quan", "tinh chat", "mo ta", "characters",
            }
            _IDENT_KEYS = {"dinh tinh", "identification"}

            has_reconciled_appearance = any(
                any(ak in seg for seg in rsig["segs"] for ak in _APPEARANCE_KEYS)
                for rsig in reconciled_sigs
            )
            has_reconciled_ident = any(
                any(ik in seg for seg in rsig["segs"] for ik in _IDENT_KEYS)
                for rsig in reconciled_sigs
            )

            for src_lbl, src_items in source_results_dict.items():
                if not isinstance(src_items, list):
                    continue
                for s_it in src_items:
                    s_name = s_it.get("ten_chi_tieu", "").strip()
                    s_limit = s_it.get("gioi_han", "").strip()
                    if not s_name:
                        continue

                    s_sig = _build_entry_sig(s_name)

                    if has_reconciled_appearance and any(cw in seg for seg in s_sig["segs"] for cw in _APPEARANCE_SUBS):
                        if (
                            not s_sig["ions"]
                            and s_sig["role"] == "other"
                            and not any(sol in seg for seg in s_sig["segs"] for sol in ("dung dich", "solution"))
                        ):
                            continue

                    if has_reconciled_ident and any(dw in seg for seg in s_sig["segs"] for dw in _IDENT_KEYS):
                        continue

                    is_present = any(_entries_match(s_sig, r_sig) for r_sig in reconciled_sigs)
                    if not is_present:
                        recovered_item = {
                            "ten_chi_tieu": s_name,
                            "gia_tri_theo_nguon": {src_lbl: s_limit},
                            "danh_gia": f"🟣 Chỉ có {src_lbl}" if src_lbl == "COA" else f"🔵 Chỉ có {src_lbl}",
                            "khuyen_nghi": f"Chỉ tiêu bóc tách từ {src_lbl}, cần bổ sung vào hồ sơ.",
                            "gioi_han_chot": s_limit,
                            "status_code": "coa_only" if src_lbl == "COA" else "dd_only",
                        }
                        reconciled_list.append(recovered_item)
                        reconciled_sigs.append(s_sig)
                        logger.info(
                            "[Reconciliation Audit] Đã phục hồi chỉ tiêu '%s' từ nguồn '%s'.",
                            s_name, src_lbl,
                        )

        return reconciled_list
    except Exception as e:
        logger.warning("Lỗi tcnl_ai_semantic_reconciliation: %s", e)
        return []


def _normalize_methods_response(raw_res, batch_criteria, bilingual: bool) -> dict[str, str]:
    """Normalize dict or list AI output into {canonical_criterion_name: clean_sop_text}."""
    _SENTINEL_VALUES = {"XOA_HANG", "XOA_DONG", "N/A", "NULL", "NONE", "UNDEFINED"}
    _NAME_FIELDS = ("ten", "ten_chi_tieu", "criterion", "name", "id")
    _SOP_FIELDS = (
        "sop", "sop_text", "noi_dung", "phuong_phap", "method",
        "chot", "content", "text", "cach_tien_hanh", "value",
    )

    def _norm_key(s: str) -> str:
        return " ".join(str(s or "").strip().split()).lower()

    exact_map: dict[str, str] = {}
    norm_map: dict[str, str] = {}
    alias_counts: dict[str, int] = {}
    alias_map: dict[str, str] = {}

    for c in batch_criteria:
        c_ten = c["ten"]
        exact_map[c_ten] = c_ten
        norm_map[_norm_key(c_ten)] = c_ten
        norm_map[_norm_key(clean_translation_prefix_compat(c_ten))] = c_ten

        candidates = set()
        if "/" in c_ten:
            candidates.add(_norm_key(c_ten.split("/")[0]))
        vn_only = _norm_key(clean_bilingual_slashes_to_vietnamese(c_ten))
        if vn_only:
            candidates.add(vn_only)
        for cand in candidates:
            if cand and cand not in norm_map:
                alias_counts[cand] = alias_counts.get(cand, 0) + 1
                alias_map[cand] = c_ten

    for cand, cnt in alias_counts.items():
        if cnt == 1:
            norm_map[cand] = alias_map[cand]

    def _resolve_key(raw_k: str) -> str:
        raw_s = str(raw_k or "").strip()
        if raw_s in exact_map:
            return exact_map[raw_s]
        k_clean = clean_translation_prefix_compat(raw_s).strip()
        nk = _norm_key(k_clean)
        if nk in norm_map:
            return norm_map[nk]
        if not bilingual:
            k_vn = clean_bilingual_slashes_to_vietnamese(k_clean).strip()
            nk_vn = _norm_key(k_vn)
            if nk_vn in norm_map:
                return norm_map[nk_vn]
            return k_vn
        return k_clean

    def _clean_val(v) -> str:
        val_text = extract_sop_text_from_value(v)
        val_clean = clean_translation_prefix_compat(val_text).strip()
        if val_clean.strip().upper() in _SENTINEL_VALUES or val_clean.strip() in ("", "{}"):
            return ""
        if not bilingual:
            val_clean = clean_bilingual_slashes_to_vietnamese(val_clean)
        return val_clean.strip()

    payload = raw_res
    if isinstance(payload, dict) and len(payload) == 1:
        only_k, only_v = next(iter(payload.items()))
        if isinstance(only_v, list) and only_k not in exact_map and _norm_key(only_k) not in norm_map:
            payload = only_v

    pairs: list[tuple[str, object]] = []
    if isinstance(payload, dict):
        pairs = list(payload.items())
    elif isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict) or not item:
                continue
            found_name = None
            for nf in _NAME_FIELDS:
                if nf in item and isinstance(item[nf], str) and item[nf].strip():
                    found_name = item[nf].strip()
                    break
            if found_name is not None:
                found_sop = None
                for sf in _SOP_FIELDS:
                    if sf in item and item[sf] is not None and str(item[sf]).strip():
                        found_sop = item[sf]
                        break
                if found_sop is None:
                    rem = {ik: iv for ik, iv in item.items() if ik not in _NAME_FIELDS}
                    found_sop = rem if rem else ""
                pairs.append((found_name, found_sop))
            elif len(item) == 1:
                ik, iv = next(iter(item.items()))
                pairs.append((ik, iv))
            else:
                for ik, iv in item.items():
                    pairs.append((ik, iv))

    cleaned_res: dict[str, str] = {}
    for rk, rv in pairs:
        resolved_k = _resolve_key(rk)
        if not resolved_k:
            continue
        val_clean = _clean_val(rv)
        if val_clean or resolved_k not in cleaned_res:
            cleaned_res[resolved_k] = val_clean
    return cleaned_res


_VALID_SHORT_SOP_BOILERPLATE = (
    "theo tiêu chuẩn của nhà sản xuất",
    "theo chuyên luận của nhà sản xuất",
    "theo tiêu chuẩn nhà sản xuất",
    "according to the manufacturer's specification",
    "according to manufacturer's specification",
    "manufacturer's specifications",
    "theo chuyên luận của dược điển hiện hành",
    "theo chuyên luận dược điển hiện hành",
    "theo dược điển hiện hành",
)
_SHORT_SOP_METHOD_CUES = (
    "phương pháp:",
    "phuong phap:",
    "method:",
    "cách tiến hành:",
    "cach tien hanh:",
    "procedure:",
    "theo ",
)
_SHORT_SOP_REQ_CUES = (
    "yêu cầu:",
    "yeu cau:",
    "requirement:",
    "giới hạn:",
    "gioi han:",
    "đạt",
    "không quá",
    "không ít hơn",
    "bột",
    "tinh thể",
    "tan",
    "complies",
    "passes",
    "powder",
    "soluble",
    "ph ",
)
_SOP_SENTINEL_EXACT = {"XOA_HANG", "XOA_DONG", "N/A", "NULL", "NONE", "UNDEFINED", "{}"}


def _is_valid_short_sop(sop_text: str) -> bool:
    """Smart Retry Guard: phân biệt SOP ngắn hợp lệ với SOP rỗng/lỗi/bị cắt cụt."""
    txt = str(sop_text or "").strip() if isinstance(sop_text, str) else ""
    if not txt:
        return False
    txt_upper = txt.upper()
    if txt.startswith(("[CẢNH BÁO", "LOI:", "LỖI")) or txt_upper in _SOP_SENTINEL_EXACT:
        return False
    if len(txt) >= 100:
        return True
    if (
        txt.endswith((":", ",", "..."))
        or txt.count("(") > txt.count(")")
        or txt.count("[") > txt.count("]")
        or txt.count("{") > txt.count("}")
    ):
        return False

    low = txt.lower()
    if len(txt) >= 20 and any(phrase in low for phrase in _VALID_SHORT_SOP_BOILERPLATE):
        return True
    if (
        len(txt) >= 45
        and any(mc in low for mc in _SHORT_SOP_METHOD_CUES)
        and any(rc in low for rc in _SHORT_SOP_REQ_CUES)
    ):
        return True
    return False


def tcnl_generate_methods(
    uploaded_files_all,
    criteria_list,
    provider,
    model,
    google_keys,
    openai_keys,
    chunk_size=None,
    max_workers=None,
    bilingual=True,
    files_data=None,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
):
    """Nhận danh sách chỉ tiêu đã chốt (tên + giới hạn), gọi AI sinh phương pháp kiểm nghiệm SOP chi tiết."""
    if not criteria_list:
        return {}

    if files_data is None:
        files_data = prepare_file_for_ai(uploaded_files_all)

    is_gemma_gen = "gemma" in model.lower()
    batches = []
    if is_gemma_gen:
        sensitive_keywords = [
            "định tính", "identification", "tính chất", "characters",
            "appearance", "độ tan", "solubility", "hàm lượng nước", "water",
        ]
        normal_criteria = []
        for c in criteria_list:
            name_lower = c["ten"].lower()
            if any(kw in name_lower for kw in sensitive_keywords):
                batches.append([c])
            else:
                normal_criteria.append(c)

        c_size = 3
        for i in range(0, len(normal_criteria), c_size):
            batches.append(normal_criteria[i:i + c_size])
    else:
        if chunk_size is None or chunk_size <= 0:
            chunk_size = max(1, (len(criteria_list) + 1) // 2)
        batches = [criteria_list[i:i + chunk_size] for i in range(0, len(criteria_list), chunk_size)]

    if max_workers is None or max_workers <= 0:
        n_keys = len(google_keys) if google_keys else 1
        max_concurrent = min(n_keys * 2, 8)
        safe_workers = min(max_concurrent, len(batches))
    else:
        safe_workers = min(max_workers, len(batches))
        safe_workers = max(1, safe_workers)

    def worker_generate(batch_criteria):
        training_instructions, criteria_master, method_library = get_relevant_method_instructions(
            target_criteria_names=[c["ten"] for c in batch_criteria]
        )

        criteria_desc_lines = []
        for c in batch_criteria:
            c_name = c["ten"]
            c_limit = c["gioi_han"]

            ma_id = _match_name_to_master(c_name, criteria_master)
            if ma_id:
                c_info = criteria_master[ma_id]
                lenh_ai = c_info.get("lenh_ai_trich_xuat", "")
                tu_dien = c_info.get("tu_dien_dich", "")
                methods = c_info.get("phuong_phap_ap_dung", [])
                quy_tac = c_info.get("quy_tac_ngu_canh", {})

                desc = f'  - Chỉ tiêu: "{c_name}"\n'
                desc += f"    + Giới hạn chốt: {c_limit}\n"
                if lenh_ai:
                    desc += f"    + Lệnh trích xuất: {lenh_ai}\n"
                if tu_dien:
                    desc += f"    + Hướng dẫn dịch/từ điển: {tu_dien}\n"
                if quy_tac and isinstance(quy_tac, dict):
                    desc += "    + Quy tắc phân biệt ngữ cảnh (Dạy AI):\n"
                    for src_type, rule_text in quy_tac.items():
                        if rule_text.strip():
                            desc += f"      * Khi bóc tách từ nguồn {src_type}: {rule_text.strip()}\n"

                if isinstance(methods, (list, tuple, set)) and methods:
                    method_lines = []
                    for m_id in methods:
                        if m_id in method_library:
                            m_info = method_library[m_id]
                            line = f'      * Phương pháp áp dụng: {m_info.get("ten_phuong_phap", m_id)} (Mã: {m_id})'
                            cau_truc = m_info.get("cau_truc_dau_ra", {})
                            if isinstance(cau_truc, dict) and cau_truc:
                                tags_csv = ", ".join(str(tk) for tk in cau_truc.keys())
                                line += f" — Các tag bắt buộc: {tags_csv}"
                            method_lines.append(line + "\n")
                    if method_lines:
                        desc += "    + Các phương pháp áp dụng tương ứng:\n" + "".join(method_lines)
                criteria_desc_lines.append(desc)
            else:
                criteria_desc_lines.append(f'  - Chỉ tiêu: "{c_name}"\n    + Giới hạn chốt: {c_limit}')

        criteria_desc = "\n".join(criteria_desc_lines)
        system_prompt = build_tcnl_generate_methods_prompt(
            criteria_desc=criteria_desc,
            training_instructions=training_instructions,
            bilingual=bilingual,
            model=model,
            batch_criteria=batch_criteria,
        )

        try:
            ai_text = call_ai_engine_compat(
                system_prompt,
                "Sinh phuong phap kiem nghiem chi tiet.",
                provider, model, google_keys, openai_keys,
                is_json=True, temperature=temperature, files=files_data,
                thinking_level=thinking_level,
                max_output_tokens=max_output_tokens,
                task_tier=task_tier or "extraction",
                task_label=task_label or "Sinh phương pháp TCNL",
                fallback_models=fallback_models,
            )
            if ai_text and "gemma" in model.lower():
                stripped_m = ai_text.strip()
                if stripped_m.startswith("```"):
                    lines_m = stripped_m.split("\n")
                    if lines_m[-1].strip() == "```":
                        lines_m = lines_m[1:-1]
                    elif lines_m[0].strip().startswith("```"):
                        lines_m = lines_m[1:]
                    ai_text = "\n".join(lines_m).strip()
            raw_res = safe_json_loads(ai_text, expected_type="dict") if ai_text else {}
            cleaned_res = _normalize_methods_response(raw_res, batch_criteria, bilingual)

            missing = [
                c["ten"]
                for c in batch_criteria
                if not _is_valid_short_sop(cleaned_res.get(c["ten"], ""))
            ]
            if missing:
                logger.info("[TCNL Retry] %d/%d methods thiếu/ngắn -> retry...", len(missing), len(batch_criteria))
                retry_batch = [c for c in batch_criteria if c["ten"] in missing]
                retry_prompt = build_tcnl_generate_methods_retry_prompt(retry_batch, bilingual)
                try:
                    retry_text = call_ai_engine_compat(
                        retry_prompt,
                        "Generate test methods.",
                        provider, model, google_keys, openai_keys,
                        is_json=True, temperature=temperature, files=files_data,
                        thinking_level=thinking_level,
                        max_output_tokens=max_output_tokens,
                        task_tier=task_tier or "extraction",
                        task_label=task_label or "Sinh phương pháp TCNL",
                        fallback_models=fallback_models,
                    )
                    if retry_text:
                        rt_stripped = retry_text.strip()
                        if rt_stripped.startswith("```"):
                            rt_lines = rt_stripped.split("\n")
                            if rt_lines[-1].strip() == "```":
                                rt_lines = rt_lines[1:-1]
                            elif rt_lines[0].strip().startswith("```"):
                                rt_lines = rt_lines[1:]
                            retry_text = "\n".join(rt_lines).strip()
                        retry_res = safe_json_loads(retry_text, expected_type="dict")
                        retry_cleaned = _normalize_methods_response(retry_res, retry_batch, bilingual)
                        for rk, rv_clean in retry_cleaned.items():
                            if rv_clean and (len(rv_clean) > 30 or not cleaned_res.get(rk, "").strip()):
                                if len(rv_clean) > len(cleaned_res.get(rk, "")):
                                    cleaned_res[rk] = rv_clean
                except Exception as re_err:
                    logger.warning("[TCNL Retry] Lỗi: %s", re_err)

            for c in batch_criteria:
                if not cleaned_res.get(c["ten"], "").strip():
                    cleaned_res[c["ten"]] = f"[CẢNH BÁO: Không trích xuất được SOP cho '{c['ten']}' sau khi thử lại]"

            return cleaned_res
        except Exception as e:
            return {c["ten"]: f"LOI: {str(e)}" for c in batch_criteria}

    merged = {}
    if len(batches) == 1:
        try:
            merged.update(worker_generate(batches[0]))
        except Exception as e:
            logger.warning("Lỗi batch method generation: %s", e)
    else:
        try:
            merged.update(worker_generate(batches[0]))
        except Exception as e:
            logger.warning("Lỗi batch 1 warm-up method generation: %s", e)

        remaining_batches = batches[1:]
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(safe_workers, len(remaining_batches))
        ) as executor:
            futures = [executor.submit(worker_generate, batch) for batch in remaining_batches]
            for future in concurrent.futures.as_completed(futures):
                try:
                    merged.update(future.result())
                except Exception as e:
                    logger.warning("Lỗi batch method generation: %s", e)

    return merged


def tcnl_extract_monograph_name(
    uploaded_files,
    provider,
    model,
    google_keys,
    openai_keys,
    files_data=None,
    thinking_level=None,
    max_output_tokens=None,
    temperature=None,
    task_tier=None,
    task_label=None,
    fallback_models=None,
):
    """Quét tài liệu Dược điển để trích xuất tên chuyên luận gốc."""
    if files_data is None:
        if not uploaded_files:
            return ""
        files_data = prepare_file_for_ai(uploaded_files)
    if not files_data:
        return ""

    truncated_files_data = [extract_first_page_payload(f) for f in files_data]

    system_prompt = build_extract_monograph_name_prompt()
    try:
        res = call_ai_engine_compat(
            system_prompt,
            "Trích xuất tên chuyên luận từ Dược điển.",
            provider, model, google_keys, openai_keys,
            is_json=False, temperature=temperature, files=truncated_files_data,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier or "fast",
            task_label=task_label or "Nhận diện chuyên luận TCNL",
            fallback_models=fallback_models,
        )
        if res:
            val = res.strip().replace('"', "").replace("'", "")
            return val if val != '""' else ""
        return ""
    except Exception as e:
        logger.warning("Lỗi trích xuất tên chuyên luận: %s", e)
        return ""
