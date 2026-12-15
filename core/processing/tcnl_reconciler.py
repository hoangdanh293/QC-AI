# -*- coding: utf-8 -*-
"""
TCNL semantic cross-document reconciliation, method generation, and monograph extraction.
"""

import base64
import concurrent.futures
import json
import logging
import re
import unicodedata
from difflib import SequenceMatcher

from core import ai_handler, model_routing, token_tracker
from core.processing._ai_bridge import call_ai_engine_compat, clean_translation_prefix_compat
from core.processing.criteria_matcher import (
    _SALT_ESTER_ACID_RE,
    _match_name_to_master,
    match_criteria_id_by_name,
)
from core.processing.extraction_cache import (
    get_cached_extraction,
    make_sop_cache_key,
    set_cached_extraction,
)
from core.processing.file_ingestion import extract_first_page_payload, prepare_file_for_ai
from core.processing.general_chapters_kb import format_general_chapters_context
from core.processing.hsnl_extractor import (
    clean_bilingual_slashes_to_vietnamese,
    extract_sop_text_from_value,
)
from core.processing.json_repair import safe_json_loads
from core.processing.limit_comparator import compare_limits, reconcile_multi_source_limits
from core.processing.pharmacopoeia_parser import (
    MonographSlice,
    parse_pharmacopoeia_text,
    slice_monograph_for_batch,
)
from core.processing.prompt_builders import (
    build_extract_monograph_name_prompt,
    build_reconciliation_prompt,
    build_reconciliation_user_prompt,
    build_tcnl_generate_methods_prompt,
    build_tcnl_generate_methods_retry_prompt,
)
from core.processing.schemas import (
    TCNL_METHODS_SCHEMA,
    TCNL_RECONCILIATION_SCHEMA,
    build_tcnl_methods_schema,
)
from core.processing.style_cache import (
    get_dynamic_method_instructions,
    get_reconciler_style_hints,
    get_relevant_method_instructions,
)

logger = logging.getLogger(__name__)


def _has_any_key(val) -> bool:
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, tuple, set)):
        return any(_has_any_key(v) for v in val)
    if isinstance(val, dict):
        return any(_has_any_key(v) for v in val.values())
    return bool(val)


def _infer_active_providers(provider: str | None, google_keys, openai_keys) -> set[str]:
    active: set[str] = set()
    if _has_any_key(google_keys):
        active.add("Google API")
    if isinstance(openai_keys, dict):
        prov_map = {
            "openai": "OpenAI",
            "deepseek": "DeepSeek",
            "google": "Google API",
            "google api": "Google API",
            "openrouter": "OpenRouter",
            "groq": "Groq",
        }
        for k, v in openai_keys.items():
            if _has_any_key(v):
                ks = str(k or "").strip()
                active.add(prov_map.get(ks.lower(), ks))
    elif _has_any_key(openai_keys):
        if str(provider or "").strip() == "DeepSeek":
            active.add("DeepSeek")
        else:
            active.add("OpenAI")
    if not active and str(provider or "").strip():
        active.add(str(provider).strip())
    return active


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


_ION_GROUP_MAP = {
    "kali": "K", "potassium": "K",
    "natri": "Na", "sodium": "Na",
    "sat": "Fe", "iron": "Fe",
    "nhom": "Al", "aluminium": "Al", "aluminum": "Al",
    "calci": "Ca", "calcium": "Ca",
    "magnesi": "Mg", "magnesium": "Mg",
    "kem": "Zn", "zinc": "Zn",
    "chi": "Pb", "lead": "Pb",
    "cadmi": "Cd", "cadmium": "Cd",
    "thuy": "Hg", "mercury": "Hg",
    "cobalt": "Co",
    "nickel": "Ni",
    "vanadi": "V", "vanadium": "V",
    "dong": "Cu", "copper": "Cu",
    "crom": "Cr", "chromium": "Cr",
    "selen": "Se", "selenium": "Se",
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
    r"\b(?:phep\s*thu|impurity|procedure|test|dinh\s*tinh|identification)\s+([a-z0-9]+)\b"
    r"|\btap\s*chat\s+([a-g1-9])\b",
    re.IGNORECASE,
)

_SALT_COMPOUND_PHRASE_RE = re.compile(
    r"\b(?:potassium|kali|sodium|natri|calcium|calci|magnesium|magnesi|zinc|kem)\s+"
    r"(?:[a-z]{4,}(?:ate|oate|ide|ite)|sorbat\w*|benzoat\w*|chlorid\w*|clorid\w*|"
    r"sulfat\w*|citrat\w*|lactat\w*|tartrat\w*|acetat\w*|aspartat\w*|stearat\w*|"
    r"gluconat\w*|carbonat\w*|hydroxyd\w*|phosphat\w*)\b",
    re.IGNORECASE,
)

_MICRO_SUB_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("tamc", re.compile(r"\b(?:tamc|total\s+aerobic\s+microbial|tong\s+so\s+vi\s+khuan\s+hieu\s+khi)\b")),
    ("tymc", re.compile(r"\b(?:tymc|total\s+combined\s+yeasts|molds|nam\s+men|nam\s+moc)\b")),
    ("e_coli", re.compile(r"\be\s*\.?\s*coli\b")),
    ("salmonella", re.compile(r"\bsalmonella\b")),
    ("s_aureus", re.compile(r"\b(?:s\s*\.?\s*aureus|staphylococcus\s+aureus)\b")),
    ("p_aeruginosa", re.compile(r"\b(?:p\s*\.?\s*aeruginosa|pseudomonas\s+aeruginosa)\b")),
    ("coliform", re.compile(r"\bcoliforms?\b")),
]


def _rec_norm(txt) -> str:
    if not txt:
        return ""
    s = str(txt).replace("đ", "d").replace("Đ", "d")
    nfkd = unicodedata.normalize("NFKD", s.lower())
    cleaned = "".join(c for c in nfkd if not unicodedata.combining(c))
    cleaned = re.sub(r"\(\s*[\d.]+\s*\)", " ", cleaned)
    return re.sub(r"[^a-z0-9\s]", " ", cleaned).strip()


def _rec_segments(raw_name) -> list[str]:
    segs: list[str] = []
    full = _rec_norm(raw_name)
    if full:
        segs.append(full)
    for part in str(raw_name or "").split("/"):
        p = _rec_norm(part)
        if p and p not in segs:
            segs.append(p)
    return segs


def _extract_ions(segs: list[str]) -> set[str]:
    ions: set[str] = set()
    for seg in segs:
        # Mask salt/ester compounds (e.g., "potassium sorbate", "sodium benzoate")
        # so main substance assay isn't misclassified as an ion-content test.
        masked = _SALT_COMPOUND_PHRASE_RE.sub(" ", seg)
        if "thuy ngan" in masked:
            ions.add("Hg")
        words = masked.split()
        for w in words:
            if w in _ION_GROUP_MAP and w != "thuy":
                ions.add(_ION_GROUP_MAP[w])
    return ions


def _extract_subtests(segs: list[str]) -> set[str]:
    subs: set[str] = set()
    for seg in segs:
        for m in _SUBTEST_RE.finditer(seg):
            val = m.group(1) or m.group(2)
            if val:
                subs.add(val.lower())
    return subs


def _extract_micro_subs(segs: list[str]) -> set[str]:
    micro: set[str] = set()
    for seg in segs:
        for code, pat in _MICRO_SUB_PATTERNS:
            if pat.search(seg):
                micro.add(code)
    return micro


def _classify_role(segs: list[str]) -> str:
    joined = " ".join(segs)
    words = set(joined.split())
    if any(kw in joined for kw in ("nuoc", "water", "moisture", "ham am")) and "insoluble" not in joined and "khong tan" not in joined:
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
    ions = _extract_ions(segs)
    if (
        "dinh luong" in joined
        or "assay" in words
        or ("content of" in joined and bool(_SALT_COMPOUND_PHRASE_RE.search(joined) or _SALT_ESTER_ACID_RE.search(joined)))
    ) and not ions:
        return "assay"
    return "other"


def _resolve_master_ids(raw_name: str, criteria_master: dict) -> set[str]:
    ids: set[str] = set()
    if not criteria_master:
        return ids
    for cand in [raw_name] + [p.strip() for p in str(raw_name or "").split("/")]:
        if not cand:
            continue
        mid = match_criteria_id_by_name(cand, criteria_master)
        if mid:
            if mid == "dinh_luong_hplc":
                mid = "dinh_luong"
            ids.add(mid)
    return ids


def _build_entry_sig(raw_name: str, criteria_master: dict | None = None) -> dict:
    segs = _rec_segments(raw_name)
    return {
        "segs": segs,
        "ions": _extract_ions(segs),
        "subs": _extract_subtests(segs),
        "micro_subs": _extract_micro_subs(segs),
        "role": _classify_role(segs),
        "mids": _resolve_master_ids(raw_name, criteria_master or {}),
    }


def _has_conflict(sig_a: dict, sig_b: dict) -> bool:
    if sig_a["ions"] != sig_b["ions"]:
        return True
    if sig_a["subs"] and sig_b["subs"] and sig_a["subs"] != sig_b["subs"]:
        return True
    if sig_a.get("micro_subs") and sig_b.get("micro_subs") and sig_a["micro_subs"] != sig_b["micro_subs"]:
        return True
    if sig_a["role"] != "other" and sig_b["role"] != "other" and sig_a["role"] != sig_b["role"]:
        return True
    return False


def _entries_match(sig_a: dict, sig_b: dict) -> bool:
    if _has_conflict(sig_a, sig_b):
        return False
    # Block merging a specific sub-test (e.g. "Định tính A") with a different/generic test
    if (sig_a["subs"] or sig_b["subs"]) and sig_a["subs"] != sig_b["subs"]:
        return False
    if (sig_a.get("micro_subs") or sig_b.get("micro_subs")) and sig_a.get("micro_subs") != sig_b.get("micro_subs"):
        return False
    if sig_a.get("micro_subs") and sig_b.get("micro_subs") and (sig_a["micro_subs"] & sig_b["micro_subs"]):
        return True
    if set(sig_a["segs"]) & set(sig_b["segs"]):
        return True
    if sig_a["role"] == "assay" and sig_b["role"] == "assay":
        return True
    if sig_a["mids"] and sig_b["mids"] and (sig_a["mids"] & sig_b["mids"]):
        return True
    # Match identical single/multi ion limit tests (e.g. "Lead (Pb)" vs "Giới hạn chì"),
    # while keeping Identification tests separate from limit tests.
    if sig_a["ions"] and sig_b["ions"] and sig_a["ions"] == sig_b["ions"]:
        is_id_a = any("dinh tinh" in s or "identification" in s for s in sig_a["segs"])
        is_id_b = any("dinh tinh" in s or "identification" in s for s in sig_b["segs"])
        if is_id_a == is_id_b:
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


def _source_sort_priority(label: str) -> tuple[int, str]:
    low = str(label or "").lower()
    if "dược điển" in low or "duoc dien" in low:
        return (0, low)
    if "tiêu chuẩn" in low or "tccs" in low:
        return (1, low)
    if "moa" in low:
        return (2, low)
    if "coa" in low:
        return (3, low)
    return (4, low)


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
    complexity_score: int | dict | None = None,
):
    """
    Hybrid Neuro-Symbolic Alignment & Cross-Document Reconciliation Engine.
    1) Deterministic Pre-Pass aligns unambiguous criteria & resolves numeric/unit/basis limits at 0 tokens.
    2) Routes ONLY ambiguous / qualitative-diff / unaligned criteria to Tier 1 LLM.
    3) Post-Audit recovers any missed source items + Neuro-Symbolic Post-Override enforces math/basis/unit invariants.
    """
    if not source_results_dict or not any(source_results_dict.values()):
        return []

    eff_provider = provider
    eff_model = model
    eff_thinking = thinking_level
    eff_max_tokens = max_output_tokens
    eff_fallbacks = fallback_models
    eff_tier = task_tier or "reasoning"
    active_providers = _infer_active_providers(provider, google_keys, openai_keys)

    if complexity_score is not None and task_tier in (None, "reasoning"):
        try:
            sr = model_routing.resolve_smart_routing(
                "reasoning",
                complexity_score,
                active_providers=active_providers or None,
            )
            if sr.get("smart_routed"):
                eff_provider = sr["provider"]
                eff_model = sr["model"]
                eff_thinking = sr.get("thinking_level")
                eff_max_tokens = sr.get("max_output_tokens")
                eff_fallbacks = sr.get("fallback_models")
                eff_tier = sr["effective_tier"]
                logger.info("[SmartRouting] Reconciliation downscaled to %s/%s (score=%s).", eff_provider, eff_model, sr.get("complexity_score"))
        except Exception as sr_exc:
            logger.debug("Smart routing skipped for reconciliation: %s", sr_exc)

    try:
        _, _rec_criteria_master, _ = get_dynamic_method_instructions()
    except Exception:
        _rec_criteria_master = {}

    non_empty_sources = [
        k for k, v in source_results_dict.items()
        if isinstance(v, list) and len(v) > 0
    ]

    det_rows: list[dict] = []
    llm_input_dict = source_results_dict

    # Step 1: Deterministic Pre-Pass (active when >= 2 non-empty sources exist)
    if len(non_empty_sources) >= 2:
        ordered_sources = sorted(non_empty_sources, key=_source_sort_priority)
        clusters: list[dict] = []
        for src_lbl in ordered_sources:
            for s_it in source_results_dict.get(src_lbl, []):
                if not isinstance(s_it, dict):
                    continue
                s_name = str(s_it.get("ten_chi_tieu", "") or "").strip()
                s_limit = str(s_it.get("gioi_han", "") or "").strip()
                if not s_name:
                    continue
                s_sig = _build_entry_sig(s_name, _rec_criteria_master)
                matched_cluster = None
                for cl in clusters:
                    if any(_entries_match(s_sig, csig) for csig in cl["sigs"]):
                        matched_cluster = cl
                        break
                if matched_cluster is not None:
                    matched_cluster["sigs"].append(s_sig)
                    if src_lbl not in matched_cluster["values"]:
                        matched_cluster["values"][src_lbl] = s_limit
                        matched_cluster["raw_items"].append((src_lbl, s_name, s_limit))
                else:
                    clusters.append({
                        "name": s_name,
                        "sigs": [s_sig],
                        "values": {src_lbl: s_limit},
                        "raw_items": [(src_lbl, s_name, s_limit)],
                    })

        ambiguous_sources: dict[str, list[dict]] = {}
        for cl in clusters:
            src_vals = {
                src: cl["values"].get(src, "")
                for src in source_results_dict.keys()
            }
            non_empty_in_cluster = sum(1 for v in src_vals.values() if str(v or "").strip())
            cmp_res = reconcile_multi_source_limits(src_vals, criterion_name=cl["name"])
            if non_empty_in_cluster >= 2 and cmp_res.confidence >= 0.7:
                det_rows.append({
                    "ten_chi_tieu": cl["name"],
                    "gia_tri_theo_nguon": src_vals,
                    "danh_gia": cmp_res.danh_gia,
                    "khuyen_nghi": cmp_res.khuyen_nghi,
                    "gioi_han_chot": cmp_res.gioi_han_chot,
                    "status_code": cmp_res.status_code,
                })
            else:
                for src_lbl, raw_name, raw_lim in cl["raw_items"]:
                    ambiguous_sources.setdefault(src_lbl, []).append({
                        "ten_chi_tieu": raw_name,
                        "gioi_han": raw_lim,
                    })

        llm_input_dict = ambiguous_sources
        logger.info(
            "[Pre-Pass Reconciliation] %d deterministic, %d ambiguous clusters routed to LLM.",
            len(det_rows),
            sum(len(v) for v in ambiguous_sources.values()),
        )

    reconciled_list: list[dict] = list(det_rows)

    try:
        # Step 2: Call Tier 1 LLM only if single-source OR ambiguous items remain
        if llm_input_dict and any(llm_input_dict.values()):
            use_schema = _supports_object_schema(eff_model)
            sources_json_str = json.dumps(llm_input_dict, ensure_ascii=False, indent=2)
            system_prompt = build_reconciliation_prompt(bilingual=bilingual, use_object_wrapper=use_schema)
            try:
                style_hints = get_reconciler_style_hints(max_examples=2)
                if style_hints:
                    system_prompt = f"{system_prompt}\n\n{style_hints}"
            except Exception as hint_exc:
                logger.debug("get_reconciler_style_hints skipped: %s", hint_exc)
            prompt = build_reconciliation_user_prompt(sources_json_str, use_object_wrapper=use_schema)

            ai_text = call_ai_engine_compat(
                system_prompt, prompt, eff_provider, eff_model, google_keys, openai_keys,
                is_json=True, temperature=temperature,
                response_schema=TCNL_RECONCILIATION_SCHEMA if use_schema else None,
                thinking_level=eff_thinking,
                max_output_tokens=eff_max_tokens,
                task_tier=eff_tier,
                task_label=task_label or "Đối chiếu pháp quy TCNL",
                fallback_models=eff_fallbacks,
            )
            llm_rows = []
            if ai_text:
                stripped = ai_text.strip()
                if stripped.startswith("```"):
                    lines_r = stripped.split("\n")
                    if lines_r[-1].strip() == "```":
                        lines_r = lines_r[1:-1]
                    elif lines_r[0].strip().startswith("```"):
                        lines_r = lines_r[1:]
                    ai_text = "\n".join(lines_r).strip()

                res = safe_json_loads(ai_text, expected_type="dict" if use_schema else "list")
                if isinstance(res, list) and len(res) > 0:
                    llm_rows = res
                elif isinstance(res, dict):
                    if isinstance(res.get("items"), list):
                        llm_rows = res["items"]
                    else:
                        for k, v in res.items():
                            if isinstance(v, list) and len(v) > 0:
                                llm_rows = v
                                break

            if llm_rows:
                reconciled_list.extend(it for it in llm_rows if isinstance(it, dict))

        # Step 3: Post-Audit recovery loop
        if source_results_dict and isinstance(reconciled_list, list):
            reconciled_sigs = [
                _build_entry_sig(r_it.get("ten_chi_tieu", ""), _rec_criteria_master)
                for r_it in reconciled_list
            ]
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

                    s_sig = _build_entry_sig(s_name, _rec_criteria_master)

                    if has_reconciled_appearance and any(cw in seg for seg in s_sig["segs"] for cw in _APPEARANCE_SUBS):
                        if (
                            not s_sig["ions"]
                            and s_sig["role"] == "other"
                            and not any(
                                sol in seg
                                for seg in s_sig["segs"]
                                for sol in ("dung dich", "solution", "do trong", "clarity", "opalescen", "nhuom mau")
                            )
                        ):
                            continue

                    if has_reconciled_ident and any(dw in seg for seg in s_sig["segs"] for dw in _IDENT_KEYS):
                        if not s_sig["subs"] and not any(rs["subs"] for rs in reconciled_sigs):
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

        # Step 4: Neuro-Symbolic Post-Override — verify deterministic limit algebra on all rows
        for r_it in reconciled_list:
            if not isinstance(r_it, dict):
                continue
            src_vals = r_it.get("gia_tri_theo_nguon")
            if not isinstance(src_vals, dict) or not any(str(v or "").strip() for v in src_vals.values()):
                continue
            r_name = str(r_it.get("ten_chi_tieu", "") or "")
            non_empty_vals = [(k, str(v or "").strip()) for k, v in src_vals.items() if str(v or "").strip()]
            if len(non_empty_vals) >= 2:
                cmp_res = reconcile_multi_source_limits(src_vals, criterion_name=r_name)
                if cmp_res.confidence >= 0.7:
                    old_status = str(r_it.get("status_code", "") or "")
                    old_limit = str(r_it.get("gioi_han_chot", "") or "").strip()
                    if old_status != cmp_res.status_code or (
                        cmp_res.status_code in ("coa_looser", "coa_stricter", "dd_only", "coa_only")
                        and old_limit != cmp_res.gioi_han_chot.strip()
                    ):
                        logger.info(
                            "[Neuro-Symbolic Override] '%s': status %s->%s, limit '%s'->'%s'",
                            r_name, old_status, cmp_res.status_code, old_limit, cmp_res.gioi_han_chot,
                        )
                        r_it["status_code"] = cmp_res.status_code
                        r_it["danh_gia"] = cmp_res.danh_gia
                        r_it["khuyen_nghi"] = cmp_res.khuyen_nghi
                        r_it["gioi_han_chot"] = cmp_res.gioi_han_chot

        return reconciled_list
    except Exception as e:
        logger.warning("Lỗi tcnl_ai_semantic_reconciliation: %s", e)
        return det_rows if det_rows else []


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
    if isinstance(payload, dict):
        if isinstance(payload.get("items"), list) and "items" not in exact_map and _norm_key("items") not in norm_map:
            payload = payload["items"]
        elif len(payload) == 1:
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


def _looks_already_bilingual(sop_text: str) -> bool:
    txt = str(sop_text or "").strip()
    if not txt:
        return False
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return False
    slash_lines = sum(1 for ln in lines if " / " in ln)
    return slash_lines >= max(1, len(lines) // 2)


def _translate_boilerplate_deterministically(sop_text: str) -> str | None:
    """0-token deterministic bilingual alignment for known short SOP boilerplate phrases."""
    txt = str(sop_text or "").strip()
    if not txt or len(txt) >= 120 or _looks_already_bilingual(txt):
        return None
    low = txt.lower()
    if any(
        ph in low
        for ph in (
            "theo tiêu chuẩn của nhà sản xuất",
            "theo chuyên luận của nhà sản xuất",
            "theo tiêu chuẩn nhà sản xuất",
        )
    ):
        return f"{txt} / Procedure: According to the manufacturer's specifications."
    if any(
        ph in low
        for ph in (
            "theo chuyên luận của dược điển hiện hành",
            "theo chuyên luận dược điển hiện hành",
            "theo dược điển hiện hành",
        )
    ):
        return f"{txt} / Procedure: Perform according to the current pharmacopoeial monograph."
    return None


def _batch_translate_sops_via_tier3(
    vn_items: list[dict],
    tier3_exec: dict,
    google_keys,
    openai_keys,
) -> dict[str, str]:
    """1-shot Tier 3 translation from clean Vietnamese SOPs to `[Tiếng Việt] / [English]`."""
    if not vn_items:
        return {}
    t3_prov = str(tier3_exec.get("provider") or "Google API")
    t3_model = str(tier3_exec.get("model") or "gemini-3.5-flash-lite")
    use_schema = _supports_object_schema(t3_model)
    criteria_names = [it["ten"] for it in vn_items]
    schema_arg = build_tcnl_methods_schema(criteria_names) if use_schema else None

    sys_p = (
        "Bạn là chuyên gia dịch thuật Dược điển QA/QC song ngữ Việt - Anh.\n"
        "NHIỆM VỤ: Chuyển các quy trình SOP Tiếng Việt dưới đây sang định dạng song ngữ từng dòng/câu "
        "`[Câu Tiếng Việt] / [English Translation]`.\n"
        "QUY TẮC:\n"
        "- Giữ nguyên 100% giá trị số, đơn vị đo, công thức hóa học/toán học và tên hóa chất gốc.\n"
        "- Không thêm 'Dịch:', '(Dịch: ...)', hay chú thích thừa.\n"
        '- Trả về JSON object {"items": [{"ten": "<tên chính xác>", "sop": "<nội dung song ngữ>"}]}.'
    )
    user_payload = json.dumps(
        [{"ten": it["ten"], "sop_vn": it["sop"]} for it in vn_items],
        ensure_ascii=False,
        indent=2,
    )
    ai_text = call_ai_engine_compat(
        sys_p,
        f"Dịch song ngữ Việt - Anh cho {len(vn_items)} SOP sau:\n{user_payload}",
        t3_prov,
        t3_model,
        google_keys,
        openai_keys,
        is_json=True,
        temperature=0.0,
        response_schema=schema_arg,
        thinking_level=tier3_exec.get("thinking_level"),
        max_output_tokens=max(8192, int(tier3_exec.get("max_output_tokens") or 4096)),
        task_tier="fast",
        task_label="Dịch song ngữ SOP (Tier 3)",
        fallback_models=tier3_exec.get("fallback_models"),
    )
    if not ai_text:
        return {}
    parsed = safe_json_loads(ai_text, expected_type="dict" if use_schema else "list")
    return _normalize_methods_response(parsed, [{"ten": it["ten"]} for it in vn_items], bilingual=True)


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
    monograph_slice: MonographSlice | None = None,
    monograph_name: str | None = None,
    complexity_score: int | dict | None = None,
    pdf_mode: str | None = None,
):
    """Nhận danh sách chỉ tiêu đã chốt (tên + giới hạn), gọi AI sinh phương pháp kiểm nghiệm SOP chi tiết."""
    if not criteria_list:
        return {}

    if files_data is None:
        files_data = _prepare_files_compat(uploaded_files_all, pdf_mode=pdf_mode)

    eff_provider = provider
    eff_model = model
    eff_thinking = thinking_level
    eff_max_tokens = max_output_tokens
    eff_fallbacks = fallback_models
    eff_tier = task_tier or "extraction"
    active_providers = _infer_active_providers(provider, google_keys, openai_keys)

    if complexity_score is not None and task_tier in (None, "extraction"):
        try:
            sr = model_routing.resolve_smart_routing(
                "extraction",
                complexity_score,
                active_providers=active_providers or None,
            )
            if sr.get("smart_routed"):
                eff_provider = sr["provider"]
                eff_model = sr["model"]
                eff_thinking = sr.get("thinking_level")
                eff_max_tokens = sr.get("max_output_tokens")
                eff_fallbacks = sr.get("fallback_models")
                eff_tier = sr["effective_tier"]
                logger.info("[SmartRouting] Method generation downscaled to %s/%s (score=%s).", eff_provider, eff_model, sr.get("complexity_score"))
        except Exception as sr_exc:
            logger.debug("Smart routing skipped for method generation: %s", sr_exc)

    # Check persistent SHA-256 SOP cache per criterion
    raw_bytes = _files_data_raw_bytes(files_data)
    total_input_bytes = sum(len(b) for b in raw_bytes)
    merged: dict[str, str] = {}
    remaining_criteria: list[dict] = []
    for c in criteria_list:
        ckey = make_sop_cache_key(
            raw_bytes,
            criterion_name=c.get("ten", ""),
            gioi_han_chot=c.get("gioi_han", ""),
            bilingual=bilingual,
        )
        hit = get_cached_extraction(ckey, total_input_bytes=total_input_bytes)
        if isinstance(hit, str) and hit.strip():
            merged[c["ten"]] = hit
        else:
            remaining_criteria.append(c)

    if not remaining_criteria:
        logger.info("[ExtractionCache HIT] All %d SOP(s) served from cache (0 AI tokens).", len(merged))
        return merged

    # Lazily parse pharmacopoeia text from text/plain files_data when not pre-supplied
    if monograph_slice is None and files_data:
        text_parts: list[str] = []
        for fd in files_data:
            if isinstance(fd, dict) and str(fd.get("mime_type", "")).lower().startswith("text/") and fd.get("data"):
                try:
                    txt = base64.b64decode(fd["data"]).decode("utf-8", errors="replace")
                    if len(txt.strip()) >= 80:
                        text_parts.append(txt)
                except Exception:
                    pass
        if text_parts:
            combined_txt = "\n\n".join(text_parts)
            try:
                monograph_slice = parse_pharmacopoeia_text(combined_txt, target_monograph=monograph_name)
            except Exception as pp_exc:
                logger.debug("Lazy parse_pharmacopoeia_text skipped: %s", pp_exc)

    # Decide VN-First on Tier 2 + 1-shot Tier 3 bilingual optimization
    try:
        _rt_cfg = model_routing.load_routing_config()
        _tier3_exec = model_routing.resolve_task_execution(
            "fast",
            active_providers=active_providers or None,
        )
    except Exception:
        _rt_cfg = {}
        _tier3_exec = {}
    _tier3_prov = str(_tier3_exec.get("provider") or "").strip()
    _tier3_model = str(_tier3_exec.get("model") or "").strip()
    _tier3_prov_ok = bool(_tier3_prov) and (
        (_tier3_prov == eff_provider)
        or (bool(active_providers) and _tier3_prov in active_providers)
    )
    _tier2_out_price = float((token_tracker.get_model_pricing(eff_model) or {}).get("output", 0.0) or 0.0)
    use_vn_first_tier3 = (
        bool(bilingual)
        and bool(_rt_cfg.get("optimize_bilingual_via_tier3", True))
        and bool(_tier3_model)
        and _tier3_prov_ok
        and _tier3_model != eff_model
        and _tier2_out_price > 2.50
    )
    gen_bilingual = False if use_vn_first_tier3 else bilingual

    is_gemma_gen = "gemma" in eff_model.lower()
    batches = []
    if is_gemma_gen:
        sensitive_keywords = [
            "định tính", "identification", "tính chất", "characters",
            "appearance", "độ tan", "solubility", "hàm lượng nước", "water",
        ]
        normal_criteria = []
        for c in remaining_criteria:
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
            chunk_size = max(1, (len(remaining_criteria) + 1) // 2)
        batches = [remaining_criteria[i:i + chunk_size] for i in range(0, len(remaining_criteria), chunk_size)]

    if max_workers is None or max_workers <= 0:
        n_keys = len(google_keys) if google_keys else 1
        max_concurrent = min(n_keys * 2, 8)
        safe_workers = min(max_concurrent, len(batches))
    else:
        safe_workers = min(max_workers, len(batches))
        safe_workers = max(1, safe_workers)

    def worker_generate(batch_criteria, force_bilingual: bool | None = None):
        batch_bilingual = gen_bilingual if force_bilingual is None else bool(force_bilingual)
        training_instructions, criteria_master, method_library = get_relevant_method_instructions(
            target_criteria_names=[c["ten"] for c in batch_criteria]
        )

        # Append compact General Chapters KB & cross-referenced TESTS snippets in dynamic_tail
        if monograph_slice is not None and monograph_slice.clean_text:
            batch_names = [c["ten"] for c in batch_criteria]
            sliced_txt = slice_monograph_for_batch(monograph_slice, batch_names)
            refs_source = monograph_slice.general_chapters or sliced_txt
            tests_sec = monograph_slice.sections.get("TESTS", "")
            kb_ctx = format_general_chapters_context(
                refs_source,
                tests_section_text=tests_sec,
                bilingual=batch_bilingual,
            )
            if kb_ctx:
                training_instructions = f"{training_instructions}\n\n{kb_ctx}"
            if len(monograph_slice.clean_text) > 25000 and sliced_txt and len(sliced_txt) < len(monograph_slice.clean_text):
                training_instructions = (
                    f"{training_instructions}\n\n[MONOGRAPH RELEVANT SLICE]\n{sliced_txt}"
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

        use_schema = _supports_object_schema(eff_model)
        schema_arg = build_tcnl_methods_schema([c["ten"] for c in batch_criteria]) if use_schema else None

        criteria_desc = "\n".join(criteria_desc_lines)
        system_prompt = build_tcnl_generate_methods_prompt(
            criteria_desc=criteria_desc,
            training_instructions=training_instructions,
            bilingual=batch_bilingual,
            model=eff_model,
            batch_criteria=batch_criteria,
            use_object_wrapper=use_schema,
        )

        try:
            try:
                ai_text = call_ai_engine_compat(
                    system_prompt,
                    "Sinh phuong phap kiem nghiem chi tiet.",
                    eff_provider, eff_model, google_keys, openai_keys,
                    is_json=True, temperature=temperature, files=files_data,
                    response_schema=schema_arg,
                    thinking_level=eff_thinking,
                    max_output_tokens=eff_max_tokens,
                    task_tier=eff_tier,
                    task_label=task_label or "Sinh phương pháp TCNL",
                    fallback_models=eff_fallbacks,
                    raise_on_max_tokens=True,
                )
            except ai_handler.MaxTokensTruncatedError as trunc_err:
                if len(batch_criteria) > 1:
                    mid = max(1, len(batch_criteria) // 2)
                    logger.warning(
                        "tcnl_generate_methods MAX_TOKENS on %d criteria; halving into %d + %d.",
                        len(batch_criteria), mid, len(batch_criteria) - mid,
                    )
                    res_left = worker_generate(batch_criteria[:mid], force_bilingual=force_bilingual)
                    res_right = worker_generate(batch_criteria[mid:], force_bilingual=force_bilingual)
                    return {**res_left, **res_right}
                ai_text = trunc_err.partial_text

            if ai_text and "gemma" in eff_model.lower():
                stripped_m = ai_text.strip()
                if stripped_m.startswith("```"):
                    lines_m = stripped_m.split("\n")
                    if lines_m[-1].strip() == "```":
                        lines_m = lines_m[1:-1]
                    elif lines_m[0].strip().startswith("```"):
                        lines_m = lines_m[1:]
                    ai_text = "\n".join(lines_m).strip()
            raw_res = safe_json_loads(ai_text, expected_type="dict") if ai_text else {}
            cleaned_res = _normalize_methods_response(raw_res, batch_criteria, batch_bilingual)

            missing = [
                c["ten"]
                for c in batch_criteria
                if not _is_valid_short_sop(cleaned_res.get(c["ten"], ""))
            ]
            if missing:
                logger.info("[TCNL Retry] %d/%d methods thiếu/ngắn -> retry...", len(missing), len(batch_criteria))
                retry_batch = [c for c in batch_criteria if c["ten"] in missing]
                retry_prompt = build_tcnl_generate_methods_retry_prompt(retry_batch, batch_bilingual)
                try:
                    retry_text = call_ai_engine_compat(
                        retry_prompt,
                        "Generate test methods.",
                        eff_provider, eff_model, google_keys, openai_keys,
                        is_json=True, temperature=temperature, files=files_data,
                        response_schema=build_tcnl_methods_schema([c["ten"] for c in retry_batch]) if use_schema else None,
                        thinking_level=eff_thinking,
                        max_output_tokens=eff_max_tokens,
                        task_tier=eff_tier,
                        task_label=task_label or "Sinh phương pháp TCNL",
                        fallback_models=eff_fallbacks,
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
                        retry_cleaned = _normalize_methods_response(retry_res, retry_batch, batch_bilingual)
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

    batch_generated: dict[str, str] = {}
    if len(batches) == 1:
        try:
            batch_generated.update(worker_generate(batches[0]))
        except Exception as e:
            logger.warning("Lỗi batch method generation: %s", e)
    else:
        try:
            batch_generated.update(worker_generate(batches[0]))
        except Exception as e:
            logger.warning("Lỗi batch 1 warm-up method generation: %s", e)

        remaining_batches = batches[1:]
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(safe_workers, len(remaining_batches))
        ) as executor:
            futures = [executor.submit(worker_generate, batch) for batch in remaining_batches]
            for future in concurrent.futures.as_completed(futures):
                try:
                    batch_generated.update(future.result())
                except Exception as e:
                    logger.warning("Lỗi batch method generation: %s", e)

    # Post-process VN-First Tier 3 bilingual translation if active
    if use_vn_first_tier3 and batch_generated:
        needs_t3: list[dict] = []
        for c in remaining_criteria:
            cname = c["ten"]
            sop_val = str(batch_generated.get(cname, "") or "").strip()
            if not sop_val or sop_val.startswith(("LOI:", "[CẢNH BÁO")):
                continue
            if _looks_already_bilingual(sop_val):
                continue
            det_bi = _translate_boilerplate_deterministically(sop_val)
            if det_bi is not None:
                batch_generated[cname] = det_bi
            else:
                needs_t3.append({"ten": cname, "sop": sop_val})

        if needs_t3:
            failed_t3_names: set[str] = set()
            try:
                t3_translated = _batch_translate_sops_via_tier3(
                    needs_t3,
                    _tier3_exec,
                    google_keys,
                    openai_keys,
                )
                for item in needs_t3:
                    cname = item["ten"]
                    orig_vn = item["sop"]
                    cand_bi = str((t3_translated or {}).get(cname, "") or "").strip()
                    if (
                        cand_bi
                        and " / " in cand_bi
                        and _looks_already_bilingual(cand_bi)
                        and len(cand_bi) >= int(0.7 * len(orig_vn))
                        and not cand_bi.startswith(("LOI:", "LỖI:", "[CẢNH BÁO"))
                    ):
                        batch_generated[cname] = cand_bi
                    else:
                        failed_t3_names.add(cname)
            except Exception as t3_exc:
                logger.warning("[VN-First Tier 3] Bilingual batch translation failed; falling back to Tier 2 bilingual=True: %s", t3_exc)
                failed_t3_names = {item["ten"] for item in needs_t3}

            if failed_t3_names:
                logger.info(
                    "[VN-First Tier 3] Re-running %d criterion/criteria on Tier 2 with single-pass bilingual=True.",
                    len(failed_t3_names),
                )
                fallback_criteria = [c for c in remaining_criteria if c["ten"] in failed_t3_names]
                fb_chunk = max(1, int(chunk_size or 6))
                for i in range(0, len(fallback_criteria), fb_chunk):
                    fb_batch = fallback_criteria[i:i + fb_chunk]
                    try:
                        fb_res = worker_generate(fb_batch, force_bilingual=True)
                    except Exception as fb_exc:
                        logger.warning("[VN-First Tier 2 fallback] Lỗi batch: %s", fb_exc)
                        continue
                    for c_fb in fb_batch:
                        cname = c_fb["ten"]
                        fb_val = str((fb_res or {}).get(cname, "") or "").strip()
                        if (
                            fb_val
                            and not fb_val.startswith(("LOI:", "LỖI:", "[CẢNH BÁO"))
                            and (_looks_already_bilingual(fb_val) or " / " in fb_val)
                        ):
                            batch_generated[cname] = fb_val

    merged.update(batch_generated)

    # Persist valid generated SOPs into SHA-256 extraction cache
    # Guard against cache poisoning: never store monolingual SOPs under a bilingual=True cache key.
    for c in remaining_criteria:
        cname = c["ten"]
        sop_val = str(merged.get(cname, "") or "").strip()
        if (
            sop_val
            and not sop_val.startswith(("LOI:", "LỖI:", "[CẢNH BÁO"))
            and (_is_valid_short_sop(sop_val) or len(sop_val) >= 30)
            and (not bilingual or _looks_already_bilingual(sop_val))
        ):
            ckey = make_sop_cache_key(
                raw_bytes,
                criterion_name=cname,
                gioi_han_chot=c.get("gioi_han", ""),
                bilingual=bilingual,
            )
            set_cached_extraction(ckey, sop_val, kind="tcnl_sop", total_input_bytes=total_input_bytes)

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
