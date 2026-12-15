# -*- coding: utf-8 -*-
"""
Pure-Python TCNL & Ho-So UI business logic extracted from ui_modules/.
Zero Streamlit imports — allows ui_ho_so.py, ui_tcnl.py, and ui_sop_library.py
to depend strictly downward on core/processing/ without cross-UI imports.
"""

import html
import io
import os
import re
import uuid
from typing import Callable

from core.processing.criteria_matcher import (
    CriteriaMatcher,
    fuzzy_match as _fuzzy_match,
    fuzzy_match_single as _fuzzy_match_single,
    normalize_search_name as _normalize_name,
    split_combined_criteria as _split_combined,
)
from core.processing.file_ingestion import extract_pdf_pages_text
from core.processing.limit_comparator import compare_limits
from core.storage import atomic_write_json, resolve_repo_path, safe_read_json


def _load_master(
    master_file: str = "criteria_master.json",
    on_error: Callable[[str], None] | None = None,
) -> dict:
    target = resolve_repo_path(master_file)
    data, meta = safe_read_json(
        target,
        default_factory=dict,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    if not meta["ok"]:
        if on_error is not None:
            on_error(
                f"❌ Không thể đọc {os.path.basename(target)}: {meta['error']}. "
                "Dữ liệu gốc được giữ nguyên (không ghi đè)."
            )
        return {}
    return data


def load_sop_lib(
    sop_file: str = "sop_reference_library.json",
    on_error: Callable[[str], None] | None = None,
) -> dict:
    target = resolve_repo_path(sop_file)
    data, meta = safe_read_json(
        target,
        default_factory=dict,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    if not meta["ok"]:
        if on_error is not None:
            on_error(
                f"❌ Không thể đọc thư viện SOP ({os.path.basename(target)}): {meta['error']}. "
                "Dữ liệu gốc được giữ nguyên (không ghi đè)."
            )
        return {}
    return data


def save_sop_lib(data: dict, sop_file: str = "sop_reference_library.json") -> None:
    atomic_write_json(resolve_repo_path(sop_file), data, indent=4)


def _match_name_to_master_id(name: str, master_data: dict) -> tuple[str | None, str | None]:
    return CriteriaMatcher(master_data).match_to_master_id(name)


def _match_name_to_master_tcnl(name: str, master_data: dict) -> str | None:
    return CriteriaMatcher(master_data).match_to_master_tcnl(name)


def _merge_related_substances_in_source(items):
    """Gộp các chỉ tiêu liên quan đến Tạp chất liên quan trong cùng 1 nguồn."""
    if not items:
        return []
    new_items = []
    related_items = []
    for item in items:
        ten = item.get("ten_chi_tieu", "").strip()
        norm = _normalize_name(ten)
        if "tap chat lien quan" in norm:
            related_items.append(item)
        else:
            new_items.append(item)

    if related_items:
        unified_name = "Tạp chất liên quan"
        for ri in related_items:
            t_orig = ri.get("ten_chi_tieu", "").strip()
            if t_orig.lower() in ("tạp chất liên quan", "related substances", "related substance", "tạp chất"):
                unified_name = t_orig
                break

        if len(related_items) == 1:
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": related_items[0].get("gioi_han", "").strip(),
            })
        else:
            limit_lines = []
            for ri in related_items:
                t_orig = ri.get("ten_chi_tieu", "").strip()
                lim_val = ri.get("gioi_han", "").strip()
                sub_title = ""
                for sep in (" - ", " -", "- ", "-", " : ", " :", ": ", ":"):
                    if sep in t_orig:
                        parts = t_orig.split(sep, 1)
                        if "tap chat" in _normalize_name(parts[0]) or "related" in _normalize_name(parts[0]):
                            sub_title = parts[1].strip()
                            break
                if not sub_title:
                    sub_title = t_orig
                if sub_title:
                    sub_title = sub_title[0].upper() + sub_title[1:]
                limit_lines.append(f"- {sub_title}: {lim_val}")

            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": "\n".join(limit_lines),
            })

    return new_items


def _merge_identifications_in_source(items):
    """Gộp toàn bộ phép thử Định tính / Identification trong cùng 1 nguồn."""
    if not items:
        return []
    new_items = []
    id_items = []
    for item in items:
        ten = item.get("ten_chi_tieu", "").strip()
        norm = _normalize_name(ten)
        if "dinh tinh" in norm or "identification" in norm or "nhom dinh tinh" in norm or "quy dinh dinh tinh" in norm:
            id_items.append(item)
        else:
            new_items.append(item)

    if id_items:
        unified_name = "Định tính / Identification"
        if len(id_items) == 1:
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": id_items[0].get("gioi_han", "").strip(),
            })
        else:
            group_lines = []
            test_items = []
            for item in id_items:
                t_orig = item.get("ten_chi_tieu", "").strip()
                lim_val = item.get("gioi_han", "").strip()
                norm_t = _normalize_name(t_orig)
                if any(k in norm_t for k in ("quy dinh", "nhom", "first identification", "second identification", "group")):
                    group_text = lim_val if lim_val else t_orig
                    if group_text and group_text not in group_lines:
                        group_lines.append(group_text)
                else:
                    test_items.append(item)

            def get_suffix(name):
                m = re.search(r"(?i)(?:định tính|identification)\s+([a-g1-9])", name)
                if m:
                    return m.group(1).upper()
                return name

            test_items_sorted = sorted(test_items, key=lambda x: get_suffix(x.get("ten_chi_tieu", "")))
            sub_lines = []
            for item in test_items_sorted:
                t_orig = item.get("ten_chi_tieu", "").strip()
                lim_val = item.get("gioi_han", "").strip()
                suffix = get_suffix(t_orig)
                if len(suffix) == 1:
                    sub_lines.append(f"- {suffix}: {lim_val}")
                else:
                    sub_lines.append(f"- {t_orig}: {lim_val}")

            full_parts = []
            if group_lines:
                full_parts.append("\n".join(group_lines))
            if sub_lines:
                full_parts.append("\n".join(sub_lines))

            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": "\n".join(full_parts),
            })

    return new_items


def _merge_microbial_limits_in_source(items):
    """Gộp các chỉ tiêu Giới hạn nhiễm khuẩn / Vi sinh trong cùng 1 nguồn."""
    if not items:
        return []
    new_items = []
    microbial_items = []
    for item in items:
        ten = item.get("ten_chi_tieu", "").strip()
        norm = _normalize_name(ten)
        if "nhiem khuan" in norm or "vi sinh" in norm or "microbial" in norm or "microbiological" in norm:
            microbial_items.append(item)
        else:
            new_items.append(item)

    if microbial_items:
        has_bilingual = any("/" in mi.get("ten_chi_tieu", "") for mi in microbial_items)
        unified_name = "Giới hạn nhiễm khuẩn / Microbial limits" if has_bilingual else "Giới hạn nhiễm khuẩn"

        if len(microbial_items) == 1:
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": microbial_items[0].get("gioi_han", "").strip(),
            })
        else:
            limit_lines = []
            for mi in microbial_items:
                t_orig = mi.get("ten_chi_tieu", "").strip()
                lim_val = mi.get("gioi_han", "").strip()
                sub_title = ""
                for sep in (" - ", " -", "- ", "-", " : ", " :", ": ", ":"):
                    if sep in t_orig:
                        parts = t_orig.split(sep, 1)
                        norm_part = _normalize_name(parts[0])
                        if any(k in norm_part for k in ("nhiem khuan", "vi sinh", "microbial", "microbiological")):
                            sub_title = parts[1].strip()
                            break
                if not sub_title:
                    sub_title = t_orig
                if sub_title:
                    sub_title = sub_title[0].upper() + sub_title[1:]
                limit_lines.append(f"- {sub_title}: {lim_val}")

            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": "\n".join(limit_lines),
            })

    return new_items


def _merge_criteria_union(source_data_dict):
    """Gộp tất cả tên chỉ tiêu từ nhiều nguồn thành danh sách hợp nhất."""
    unified_names = []
    source_map = {}

    def sort_key(k):
        kl = k.lower()
        if "dược điển" in kl:
            return 0
        if "tiêu chuẩn" in kl:
            return 1
        if "coa" in kl:
            return 2
        return 3

    sorted_sources = sorted(source_data_dict.keys(), key=sort_key)

    for source_label in sorted_sources:
        criteria_list = _merge_related_substances_in_source(source_data_dict[source_label])
        criteria_list = _merge_identifications_in_source(criteria_list)
        criteria_list = _merge_microbial_limits_in_source(criteria_list)
        for item in criteria_list:
            ten = item.get("ten_chi_tieu", "").strip()
            gioi_han = item.get("gioi_han", "").strip()
            if not ten:
                continue

            matched_names = [en for en in unified_names if _fuzzy_match(ten, en)]
            if matched_names:
                for matched_name in matched_names:
                    is_gop = (
                        "và" in ten.lower()
                        or "and" in ten.lower()
                        or "hoac" in ten.lower()
                        or "or" in ten.lower()
                        or "/" in ten
                        or "+" in ten
                    )
                    if is_gop and len(matched_names) >= 1 and ten.lower() != matched_name.lower() and "dược điển" not in source_label.lower():
                        source_map[matched_name][source_label] = f"{gioi_han} (Ghi chú {source_label} gộp: {ten})"
                    else:
                        source_map[matched_name][source_label] = gioi_han
            else:
                unified_names.append(ten)
                source_map[ten] = {source_label: gioi_han}

    return unified_names, source_map


def _evaluate_comparison_decision(dd_val, coa_val, criterion_name: str = ""):
    """Đánh giá độ nghiêm ngặt và đề xuất quyết định giữa Dược điển vs COA (qua limit_comparator)."""
    cmp_res = compare_limits(dd_val, coa_val, criterion_name=criterion_name)
    return (
        cmp_res.danh_gia,
        cmp_res.khuyen_nghi,
        cmp_res.gioi_han_chot,
        cmp_res.status_code,
    )


_SOP_CATEGORY_MAP: dict[str, tuple[str, ...]] = {
    "gioi_han_nhiem_khuan": ("gioi_han_vi_sinh", "vi_sinh", "nhiem_khuan"),
    "kim_loai_nang": ("kim_loai_nang",),
    "gioi_han_sat": ("gioi_han_sat",),
    "gioi_han_sulfat": ("gioi_han_sulfat", "gioi_han_sulfate"),
    "gioi_han_clorid": ("gioi_han_chloride", "gioi_han_clorid"),
    "gioi_han_amoni": ("gioi_han_ammonium", "gioi_han_amoni"),
    "gioi_han_arsenic": ("gioi_han_arsenic",),
    "chi_so_acid": ("chi_so_acid",),
    "chi_so_peroxide": ("chi_so_peroxide",),
    "chi_so_iodine": ("chi_so_iodine",),
    "chi_so_hydroxyl": ("chi_so_hydroxyl",),
    "chi_so_xa_phong_hoa": ("chi_so_xa_phong_hoa",),
    "chat_khong_xa_phong_hoa": ("chat_khong_xa_phong_hoa",),
    "chat_co_the_chiet_bang_ether": ("chat_co_the_chiet_bang_ether",),
    "ty_trong": ("ty_trong",),
}


def _find_matched_sop(
    criteria_name: str,
    sop_library: dict,
    limit_text: str = "",
    standard_hint: str = "",
) -> str | None:
    """
    3-tier 0-token SOP auto-matcher:
      1) CriteriaMatcher canonical ID & category alignment
      2) tu_khoa_khoi_tao whole-phrase / token matching
      3) Pharmacopoeia & method disambiguation (BP 2.4.8 vs USP <231> Method I/II vs DĐVN 13.6)
    Backward-compatible with 2-arg calls _find_matched_sop(criteria_name, sop_library).
    """
    if not criteria_name or not sop_library or not isinstance(sop_library, dict):
        return None

    norm_name = _normalize_name(criteria_name)
    raw_name_no_accent = _normalize_name(
        re.sub(r"[^a-zA-Z0-9À-ỹ\s./<>-]", " ", str(criteria_name))
    )
    ctx_raw = f"{criteria_name} {limit_text} {standard_hint}".strip()
    ctx_norm = _normalize_name(ctx_raw)
    ctx_lower = ctx_raw.lower()

    matched_cid = CriteriaMatcher().match_id(criteria_name)
    expected_prefixes = _SOP_CATEGORY_MAP.get(matched_cid or "", ())

    # Pharmacopoeia & method signals from context
    want_bp = bool(re.search(r"\b(?:bp|ep|ph\.?\s*eur\.?|2\.4\.\d+)\b", ctx_lower))
    want_usp = bool(re.search(r"\b(?:usp|nf)\b|[<〈]\s*(?:221|231|241)\s*[>〉]", ctx_lower))
    want_vn = bool(re.search(r"\b(?:dđvn|ddvn|viet\s*nam|13\.6|7\.2|7\.4|7\.5|7\.7|7\.8|9\.4\.\d+)\b", ctx_lower))
    want_jp = bool(re.search(r"\b(?:jp|japanese\s*pharmacopoeia)\b", ctx_lower))

    want_membrane = any(t in ctx_norm for t in ("mang loc", "membrane", "filtration"))
    want_plate = any(t in ctx_norm for t in ("dia thach", "plate", "truc tiep", "direct"))
    want_method_a = bool(re.search(r"(?i)(?:method|phuong phap|phương pháp)\s*a\b", ctx_norm))
    want_method_b = bool(re.search(r"(?i)(?:method|phuong phap|phương pháp)\s*b\b", ctx_norm))
    want_method_c = bool(re.search(r"(?i)(?:method|phuong phap|phương pháp)\s*c\b", ctx_norm))
    want_method_ii = bool(re.search(r"(?i)(?:method|phuong phap|phương pháp)\s*(?:ii|2)\b", ctx_norm))
    want_method_i = bool(re.search(r"(?i)(?:method|phuong phap|phương pháp)\s*(?:i|1)\b", ctx_norm)) and not want_method_ii
    want_method_3 = bool(re.search(r"(?i)(?:method|phuong phap|phương pháp)\s*(?:iii|3)\b", ctx_norm))

    best_sop_id = None
    best_score = 0.0

    for sop_id, sop_data in sop_library.items():
        if not isinstance(sop_data, dict):
            continue
        sop_id_low = sop_id.lower()
        disp_low = str(sop_data.get("ten_hien_thi", "")).lower()
        disp_norm = _normalize_name(sop_data.get("ten_hien_thi", ""))
        keywords = sop_data.get("tu_khoa_khoi_tao", []) or []

        base_score = 0.0

        # Tier 1: Canonical category match
        if expected_prefixes:
            if any(sop_id_low.startswith(pref) or pref in sop_id_low for pref in expected_prefixes):
                base_score += 25.0
            else:
                # Different criterion category altogether -> skip to avoid cross-criterion false hit
                continue

        # Tier 2: Keyword matching from tu_khoa_khoi_tao
        for kw in keywords:
            norm_kw = _normalize_name(kw)
            if not norm_kw:
                continue
            if re.search(r"(?<!\w)" + re.escape(norm_kw) + r"(?!\w)", ctx_norm):
                base_score += 12.0 + min(len(norm_kw) / 4.0, 8.0)
            elif norm_kw in norm_name or norm_kw in raw_name_no_accent:
                base_score += 8.0 + min(len(norm_kw) / 5.0, 5.0)
            elif norm_kw in ctx_norm:
                base_score += 6.0

        # Fallback match against ten_hien_thi if keywords yielded nothing
        if base_score == 0.0 and disp_norm:
            if disp_norm in norm_name or norm_name in disp_norm:
                base_score += 10.0

        if base_score <= 0.0:
            continue

        # Extra specific chapter code matching (2.4.8, 2.4.13, <231>, 13.6, etc.)
        for ch_code in ("2.4.8", "2.4.13", "2.4.9", "2.4.4", "2.4.1", "2.4.3", "13.6", "7.2", "7.4", "7.5", "7.7", "7.8"):
            if ch_code in ctx_lower and (ch_code in disp_low or any(ch_code in str(k).lower() for k in keywords)):
                base_score += 18.0
        for usp_num in ("221", "231", "241"):
            if re.search(rf"(?:usp\s*)?[<〈]?\s*{usp_num}\s*[>〉]?", ctx_lower):
                if f"usp" in sop_id_low and any(usp_num in str(k).lower() for k in keywords):
                    base_score += 18.0

        # Tier 3: Pharmacopoeia & method disambiguation
        is_bp = "_bp" in sop_id_low or "theo bp" in disp_low
        is_usp = "_usp" in sop_id_low or "theo usp" in disp_low
        is_vn = "_vn" in sop_id_low or "đdvn" in disp_low or "theo vn" in disp_low or "dđvn" in disp_low
        is_jp = "_jp" in sop_id_low or "theo jp" in disp_low

        if want_bp:
            base_score += 30.0 if is_bp else (-15.0 if (is_usp or is_vn or is_jp) else 0.0)
        if want_usp:
            base_score += 30.0 if is_usp else (-15.0 if (is_bp or is_vn or is_jp) else 0.0)
        if want_vn:
            base_score += 30.0 if is_vn else (-15.0 if (is_bp or is_usp or is_jp) else 0.0)
        if want_jp:
            base_score += 30.0 if is_jp else (-15.0 if (is_bp or is_usp or is_vn) else 0.0)

        if want_membrane:
            base_score += 40.0 if "mang_loc" in sop_id_low else (-30.0 if "truc_tiep" in sop_id_low else 0.0)
        if want_plate:
            base_score += 40.0 if "truc_tiep" in sop_id_low else (-30.0 if "mang_loc" in sop_id_low else 0.0)

        if want_method_a:
            base_score += 35.0 if ("_bp_a" in sop_id_low or "phương pháp a" in disp_low) else 0.0
        if want_method_b:
            base_score += 35.0 if ("phương pháp b" in disp_low) else 0.0
        if want_method_c:
            base_score += 35.0 if ("_bp_c" in sop_id_low or "phương pháp c" in disp_low) else 0.0
        if want_method_ii:
            base_score += 35.0 if ("_usp_ii" in sop_id_low or "phương pháp ii" in disp_low) else 0.0
        if want_method_i:
            base_score += 35.0 if (
                sop_id_low.endswith("_i") or sop_id_low.endswith("_1") or "phương pháp i" in disp_low or "phương pháp 1" in disp_low
            ) and "_ii" not in sop_id_low else 0.0
        if want_method_3:
            base_score += 35.0 if ("_vn_3" in sop_id_low or "phương pháp 3" in disp_low) else 0.0

        # Deterministic tie-breaker: prefer shorter generic or higher score
        if base_score > best_score:
            best_score = base_score
            best_sop_id = sop_id

    return best_sop_id


def _highlight_keywords_in_text(text, keywords):
    """Làm nổi bật các từ khóa trong văn bản HTML (escape an toàn trước khi đánh dấu)."""
    raw = str(text or "")
    if not raw or not keywords:
        return html.escape(raw, quote=True)

    valid_kws = [str(kw).strip() for kw in keywords if kw and len(str(kw).strip()) >= 2]
    valid_kws = sorted(list(set(valid_kws)), key=lambda x: len(x), reverse=True)[:12]
    if not valid_kws:
        return html.escape(raw, quote=True)

    pattern = re.compile("|".join(re.escape(kw) for kw in valid_kws), re.IGNORECASE)
    parts = []
    last = 0
    for m in pattern.finditer(raw):
        if m.start() > last:
            parts.append(html.escape(raw[last:m.start()], quote=True))
        parts.append(
            "<mark style='background-color: #ffe066; color: #1d1d1f; font-weight: 600; padding: 1px 4px; border-radius: 3px;'>"
            + html.escape(m.group(0), quote=True)
            + "</mark>"
        )
        last = m.end()
    if last < len(raw):
        parts.append(html.escape(raw[last:], quote=True))
    return "".join(parts)


def _extract_relevant_snippets(text, keywords, max_snippets=2):
    """Trích xuất các đoạn văn bản trọng tâm liên quan đến keywords, bỏ qua rác header/footer."""
    if not text:
        return []
    lines = text.split("\n")
    cleaned_lines = []
    ignore_prefixes = (
        "status:", "docid:", "doi:", "doi ref:", "©", "do not distribute",
        "official date:", "document type:", "auxiliary information", "usp-nf",
        "pharmacopeial forum", "expert committee", "reference standard",
        "parsmatafs", "detcripriort", "fflbraflim",
    )

    for l in lines:
        l_str = l.strip()
        if not l_str:
            continue
        l_low = l_str.lower()
        if any(l_low.startswith(p) for p in ignore_prefixes):
            continue
        cleaned_lines.append(l_str)

    valid_kws = [kw.strip() for kw in keywords if kw and len(kw.strip()) >= 3]
    if not valid_kws:
        return ["\n".join(cleaned_lines[:5])] if cleaned_lines else []

    norm_kws = [_normalize_name(kw) for kw in valid_kws]
    matched_chunks = []
    i = 0
    while i < len(cleaned_lines):
        line = cleaned_lines[i]
        norm_l = _normalize_name(line)
        if any(kw in norm_l for kw in norm_kws):
            start_idx = max(0, i - 1)
            end_idx = min(len(cleaned_lines), i + 4)
            matched_chunks.append("\n".join(cleaned_lines[start_idx:end_idx]))
            i = end_idx
        else:
            i += 1

    if not matched_chunks:
        return ["\n".join(cleaned_lines[:4])] if cleaned_lines else []
    return matched_chunks[:max_snippets]


def extract_raw_docs_pages(source_buckets: dict) -> dict[str, list[dict]]:
    """Extract per-page raw text for Dual Document Inspector using PyMuPDF (fitz) for PDFs and python-docx for DOCX."""
    raw_docs_text: dict[str, list[dict]] = {}
    for label, files in (source_buckets or {}).items():
        doc_pages: list[dict] = []
        for f in files or []:
            fname = getattr(f, "name", "file")
            try:
                content_bytes = f.getvalue() if hasattr(f, "getvalue") else f.read()
                if hasattr(f, "seek"):
                    f.seek(0)
                if fname.lower().endswith(".pdf"):
                    doc_pages.extend(extract_pdf_pages_text(content_bytes, file_name=fname))
                elif fname.lower().endswith(".docx"):
                    extracted_pages = None
                    try:
                        from core.processing import docx_omml_parser as _dop
                        _pages_fn = getattr(_dop, "extract_docx_pages_text", None)
                        if callable(_pages_fn):
                            extracted_pages = _pages_fn(content_bytes, fname)
                        else:
                            _ai_fn = getattr(_dop, "extract_docx_for_ai", None)
                            if callable(_ai_fn):
                                parts = _ai_fn(content_bytes, fname)
                                text_chunks = []
                                for part in parts or []:
                                    if isinstance(part, dict) and part.get("mime_type") == "text/plain" and part.get("data"):
                                        import base64
                                        text_chunks.append(base64.b64decode(part["data"]).decode("utf-8", errors="ignore"))
                                full_txt = "\n".join(t for t in text_chunks if t.strip())
                                if full_txt.strip():
                                    extracted_pages = [{"file": fname, "page": 1, "text": full_txt}]
                    except Exception:
                        extracted_pages = None
                    if extracted_pages is not None:
                        doc_pages.extend(extracted_pages)
                    else:
                        import docx
                        doc_in = docx.Document(io.BytesIO(content_bytes))
                        full_txt = "\n".join(p.text for p in doc_in.paragraphs if p.text.strip())
                        if full_txt.strip():
                            doc_pages.append({"file": fname, "page": 1, "text": full_txt})
            except Exception:
                pass
        raw_docs_text[label] = doc_pages
    return raw_docs_text


def make_comparison_row(
    stt: int,
    ten_chi_tieu: str,
    source_labels: list[str],
    source_values: dict | None = None,
    select_col: str = "✅ Chọn",
    selected: bool = True,
    gioi_han_chot: str = "",
    danh_gia: str = "🟢 Tương đương",
    recommendation: str = "",
    tightest_limit: str | None = None,
    status_code: str = "equivalent",
    row_id: str | None = None,
) -> dict:
    """Shared row builder for comparison DataFrames in ui_ho_so and ui_tcnl."""
    src_vals = source_values or {}
    row = {
        "_row_id": row_id or str(uuid.uuid4()),
        "STT": stt,
        "Tên Chỉ Tiêu": ten_chi_tieu,
        select_col: selected,
        "Giới hạn chốt": gioi_han_chot,
        "Đánh giá & Khuyến nghị": danh_gia,
        "_recommendation": recommendation,
        "_tightest_limit": gioi_han_chot if tightest_limit is None else tightest_limit,
        "_status_code": status_code,
    }
    for src in source_labels:
        row[src] = src_vals.get(src, "")
    return row
