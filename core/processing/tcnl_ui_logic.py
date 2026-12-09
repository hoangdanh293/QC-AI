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


def _evaluate_comparison_decision(dd_val, coa_val):
    """Đánh giá độ nghiêm ngặt và đề xuất quyết định giữa Dược điển vs COA."""
    dd_str = str(dd_val or "").strip()
    coa_str = str(coa_val or "").strip()

    if not dd_str and not coa_str:
        return ("⚪ Không có dữ liệu", "Không có dữ liệu đối chiếu", "", "none")

    if dd_str and not coa_str:
        return (
            "🔵 Chỉ có Dược điển",
            "Chỉ tiêu quy định trong Dược điển nhưng thiếu trên COA. Bắt buộc kiểm nghiệm thêm tại Lab.",
            dd_str,
            "dd_only",
        )

    if coa_str and not dd_str:
        return (
            "🟣 Chỉ có COA",
            "Chỉ tiêu kiểm soát riêng của Nhà sản xuất (không có trong Dược điển). Cân nhắc đưa vào TCCS.",
            coa_str,
            "coa_only",
        )

    norm_dd = _normalize_name(dd_str)
    norm_coa = _normalize_name(coa_str)
    if norm_dd == norm_coa or dd_str.lower() == coa_str.lower():
        return (
            "🟢 Tương đương",
            "Mức tiêu chuẩn giữa Dược điển và COA đồng nhất.",
            dd_str,
            "equivalent",
        )

    nums_dd = [float(x.replace(",", ".")) for x in re.findall(r"\b\d+(?:[.,]\d+)?\b", dd_str)]
    nums_coa = [float(x.replace(",", ".")) for x in re.findall(r"\b\d+(?:[.,]\d+)?\b", coa_str)]

    if len(nums_dd) >= 2 and len(nums_coa) >= 2:
        low_dd, high_dd = min(nums_dd[0], nums_dd[1]), max(nums_dd[0], nums_dd[1])
        low_coa, high_coa = min(nums_coa[0], nums_coa[1]), max(nums_coa[0], nums_coa[1])

        if (low_dd > 1.0 and low_coa > 1.0) and abs(low_dd - low_coa) < 20:
            if low_coa >= low_dd and high_coa <= high_dd and (low_coa > low_dd or high_coa < high_dd):
                return (
                    "🟡 COA nghiêm ngặt hơn",
                    f"COA ({low_coa}–{high_coa}%) có khoảng hẹp hơn Dược điển ({low_dd}–{high_dd}%). Khuyến nghị chọn COA để nâng cao chất lượng.",
                    coa_str,
                    "coa_stricter",
                )
            elif low_coa <= low_dd and high_coa >= high_dd and (low_coa < low_dd or high_coa > high_dd):
                return (
                    "🔴 COA nới lỏng hơn",
                    f"⚠️ CẢNH BÁO: COA ({low_coa}–{high_coa}%) rộng hơn Dược điển ({low_dd}–{high_dd}%)! Bắt buộc chọn mức Dược điển.",
                    dd_str,
                    "coa_looser",
                )
            elif low_coa == low_dd and high_coa == high_dd:
                return (
                    "🟢 Tương đương",
                    f"Khoảng hàm lượng hai bên đồng nhất ({low_dd}–{high_dd}%).",
                    dd_str,
                    "equivalent",
                )

    max_pattern = r"(?:không quá|not more than|nmt|\u2264|<=|<)\s*(\d+(?:[.,]\d+)?)\s*(%|ppm|mg/kg|ug/g)?"
    m_max_dd = re.findall(max_pattern, dd_str.lower())
    m_max_coa = re.findall(max_pattern, coa_str.lower())

    if m_max_dd and m_max_coa:
        try:
            val_dd = float(m_max_dd[0][0].replace(",", "."))
            val_coa = float(m_max_coa[0][0].replace(",", "."))
            unit_dd = m_max_dd[0][1]
            unit_coa = m_max_coa[0][1]

            if unit_dd == unit_coa or not unit_dd or not unit_coa:
                if val_coa < val_dd:
                    return (
                        "🟡 COA nghiêm ngặt hơn",
                        f"COA (≤ {val_coa}{unit_coa}) thấp hơn Dược điển (≤ {val_dd}{unit_dd}). Khuyến nghị chọn mức COA.",
                        coa_str,
                        "coa_stricter",
                    )
                elif val_coa > val_dd:
                    return (
                        "🔴 COA nới lỏng hơn",
                        f"⚠️ CẢNH BÁO: COA cho phép mức tạp (≤ {val_coa}) cao hơn Dược điển (≤ {val_dd})! Bắt buộc chọn Dược điển.",
                        dd_str,
                        "coa_looser",
                    )
                elif val_coa == val_dd:
                    return (
                        "🟢 Tương đương",
                        f"Mức giới hạn hai bên bằng nhau (≤ {val_dd}{unit_dd}).",
                        dd_str,
                        "equivalent",
                    )
        except Exception:
            pass

    return (
        "🔍 Khác biệt mô tả",
        "Có sự khác biệt trong cách diễn đạt hoặc điều kiện kèm theo. Vui lòng đối chiếu văn bản gốc.",
        dd_str if dd_str else coa_str,
        "diff_text",
    )


def _find_matched_sop(criteria_name, sop_library):
    if not criteria_name or not sop_library:
        return None
    norm_name = _normalize_name(criteria_name)
    for sop_id, sop_data in sop_library.items():
        keywords = sop_data.get("tu_khoa_khoi_tao", [])
        for kw in keywords:
            norm_kw = _normalize_name(kw)
            if norm_kw and norm_kw in norm_name:
                return sop_id
    return None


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
