# -*- coding: utf-8 -*-
"""
Document ingestion utilities:
- PyMuPDF (fitz) layout-aware PDF analysis, OCR garbage detection, Type3 sub/sup recovery,
  lines_strict GFM table extraction, and selective page image rendering
- DOCX rich extraction (XML body order, nested tables, headers/footers, OMML formulas, embedded images)
- Base64 payload preparation for AI models
"""

import base64
from dataclasses import dataclass
import logging
import re
import statistics

import fitz

from core.processing.docx_omml_parser import extract_docx_for_ai

logger = logging.getLogger(__name__)

_MAX_AUTO_LAYOUT_VISION_PAGES = 30

# Boilerplate lines found in USP-NF / EP / BP PDF exports
_BOILERPLATE_LINE_RE = re.compile(
    r"^(?:"
    r"Status:\s*Currently Official.*|"
    r"Official Date:\s*Official as of.*|"
    r"Document Type:\s*(?:NF|USP).*|"
    r"DocId:\s*GUID-[A-Za-z0-9_-]+.*|"
    r"Current DocID:\s*GUID-[A-Za-z0-9_-]+.*|"
    r"DOI(?:\s+Ref)?:\s*(?:https?://doi\.org/|[a-z0-9]{4,10}$).*|"
    r"©\s*\d{4}\s*USPC.*|"
    r"Do not distribute.*|"
    r"Auxiliary Information\s*[-–].*|"
    r"Chromatographic Database Information:.*|"
    r"Most Recently Appeared In:.*|"
    r"Pharmacopeial Forum:\s*Volume No\..*|"
    r"\d{1,2}/\d{1,2}/\d{2,4},\s*\d{1,2}:\d{2}\s*(?:AM|PM)"
    r")$",
    re.IGNORECASE,
)

_WATERMARK_TEXTS = frozenset({
    "OFFICIAL",
    "DO NOT DISTRIBUTE",
    "DRAFT",
    "CONFIDENTIAL",
    "UNOFFICIAL",
    "COPY",
})

# Characters that are expected in clean Vietnamese/English pharmaceutical monographs & COAs
_SAFE_TEXT_CHAR_RE = re.compile(
    r"[\w\s%.,:;()/\-+°±µμ≤≥×÷αβγδλσΩ〈〉<>®©™•▲●▪◦–—=≈≠~\"'\[\]\u2002\u2003\u2009\xa0]"
)
_GARBAGE_CHAR_RE = re.compile(r"[*$&|{}#\\^`\ufffd]")
_VALID_RATIO_OR_DATE_RE = re.compile(
    r"^(?:"
    r"https?://\S+|"
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
    r"\d+(?:[.,]\d+)?%?(?:[–-]\d+(?:[.,]\d+)?%?)?|"
    r"[A-Za-z0-9_-]+@[A-Za-z0-9.-]+|"
    r"(?:v/v|w/w|w/v|mg/mL|µg/mL|ug/mL|mg/kg|µg/g|ug/g|IU/mg|U/g|CFU/g|mL/min|g/L|mg/L|e\.g\.|i\.e\.)|"
    r"GUID-[A-Za-z0-9_-]+|"
    r"USPNF_[A-Za-z0-9_]+"
    r")$",
    re.IGNORECASE,
)


@dataclass
class PageAnalysis:
    page_num: int                    # 1-based page index
    classification: str              # "digital" | "hybrid_visual" | "scanned_or_garbage_ocr"
    raw_char_count: int
    clean_char_count: int
    image_coverage: float            # 0.0..1.0 sum of image bbox areas / page area
    noisy_token_ratio: float         # 0.0..1.0 ratio of OCR-garbage tokens
    garbage_char_ratio: float        # 0.0..1.0 ratio of non-standard symbol/control chars
    drawings_count: int
    tables_strict_count: int
    markdown_text: str               # clean GFM markdown with Type3 sub/sup, stripped watermarks, lines_strict tables
    tables: list[dict]               # [{"page": int, "rows": list[list[str]]}]
    needs_vision: bool               # True if classification in ("hybrid_visual", "scanned_or_garbage_ocr")


def _compute_text_quality(text: str) -> dict:
    """Evaluate OCR noise & garbage character ratios for raw extracted page text."""
    stripped = (text or "").strip()
    if not stripped:
        return {
            "token_count": 0,
            "noisy_token_count": 0,
            "noisy_token_ratio": 0.0,
            "garbage_char_ratio": 0.0,
            "clean_char_count": 0,
        }

    non_ws_chars = [ch for ch in stripped if not ch.isspace()]
    total_non_ws = len(non_ws_chars)
    garbage_chars = 0
    for ch in non_ws_chars:
        if ord(ch) < 32 or _GARBAGE_CHAR_RE.match(ch) or not _SAFE_TEXT_CHAR_RE.match(ch):
            garbage_chars += 1
    garbage_char_ratio = (garbage_chars / total_non_ws) if total_non_ws > 0 else 0.0

    raw_tokens = stripped.split()
    noisy_tokens = 0
    for raw_tok in raw_tokens:
        tok = raw_tok.strip(".,:;()[]")
        if not tok:
            continue
        if _VALID_RATIO_OR_DATE_RE.match(tok):
            continue

        is_noisy = False
        # 1. Garbage symbols embedded in token (*, $, &, |, {, }, #, \, ^, `, \ufffd)
        if _GARBAGE_CHAR_RE.search(tok):
            is_noisy = True
        # 2. Unexpected quote/exclamation/question inside an alphanumeric token (e.g. t"o, rcc'r?lE?tlr, 100"1)
        elif re.search(r"[A-Za-z0-9][\"?!'][A-Za-z0-9]", tok) or re.search(r"[\"?!][A-Za-z0-9]", tok):
            is_noisy = True
        # 3. Digit-letter-punctuation collision typical of OCR garbage (e.g. s8.o,t[1.n, 0"I, 3ffi)
        elif re.search(r"[a-z]\d+[.,][a-z]|\d+[A-Za-z]*[\"'\[\]][A-Za-z0-9]", tok):
            is_noisy = True
        # 4. Internal comma/dot/colon between letters without whitespace (e.g. Frft:rrg, s8.o,t)
        elif re.search(r"[A-Za-z]{2,}[,:;][A-Za-z]{2,}", tok):
            is_noisy = True
        # 5. Multiple internal case flips in a non-camel chemical/code word (e.g. Futa*sl, rcc'r?lE?tlr, T-I*IIGtsO)
        elif (
            len(tok) >= 5
            and sum(1 for a, b in zip(tok[1:], tok[2:]) if a.islower() and b.isupper()) >= 2
        ):
            is_noisy = True
        # 6. Strange ffi/ffl ligature noise mixed with uppercase/digits (e.g. 3ffiSRfi, f,ffiflnfi)
        elif re.search(r"(?:\d|[,*])[A-Za-z]*ffi|ffi[A-Z]{2,}", tok):
            is_noisy = True
        # 7. Low alphanumeric density in multi-char token
        elif len(tok) >= 3:
            alnum = sum(1 for c in tok if c.isalnum())
            if (alnum / len(tok)) < 0.45 and not all(c in "-–—=×÷±≤≥°%." for c in tok):
                is_noisy = True

        if is_noisy:
            noisy_tokens += 1

    token_count = len(raw_tokens)
    noisy_token_ratio = (noisy_tokens / token_count) if token_count > 0 else 0.0
    return {
        "token_count": token_count,
        "noisy_token_count": noisy_tokens,
        "noisy_token_ratio": round(noisy_token_ratio, 4),
        "garbage_char_ratio": round(garbage_char_ratio, 4),
        "clean_char_count": len(stripped),
    }


def _compute_image_coverage(page) -> tuple[float, bool]:
    """Return (image_coverage_ratio, has_large_image_or_structure)."""
    rect = page.rect
    page_area = max(1.0, float(rect.width * rect.height))
    covered_area = 0.0
    has_large = False
    try:
        img_infos = page.get_image_info(xrefs=False)
    except Exception:
        img_infos = []

    for info in img_infos:
        bbox = info.get("bbox")
        if not bbox or len(bbox) < 4:
            continue
        x0 = max(rect.x0, float(bbox[0]))
        y0 = max(rect.y0, float(bbox[1]))
        x1 = min(rect.x1, float(bbox[2]))
        y1 = min(rect.y1, float(bbox[3]))
        bw = max(0.0, x1 - x0)
        bh = max(0.0, y1 - y0)
        covered_area += bw * bh
        px_w = float(info.get("width") or 0)
        px_h = float(info.get("height") or 0)
        if (bw >= 100 and bh >= 100) or (px_w >= 100 and px_h >= 100) or (bw >= 100 and bh >= 60) or (px_w >= 100 and px_h >= 60):
            has_large = True

    coverage = min(1.0, covered_area / page_area)
    return round(coverage, 4), has_large


def _format_gfm_table(rows: list[list[str]]) -> str:
    """Format cleaned table rows as a GitHub-Flavored Markdown table."""
    if not rows:
        return ""
    max_cols = max(len(r) for r in rows)
    if max_cols == 0:
        return ""
    norm_rows = []
    for row in rows:
        cells = [(" ".join(str(c or "").split())).replace("|", "\\|") for c in row]
        while len(cells) < max_cols:
            cells.append("")
        norm_rows.append(cells)

    lines = [
        "| " + " | ".join(norm_rows[0]) + " |",
        "| " + " | ".join(["---"] * max_cols) + " |",
    ]
    for r in norm_rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _point_in_bbox(cx: float, cy: float, bbox: tuple[float, float, float, float], pad: float = 1.5) -> bool:
    return (bbox[0] - pad) <= cx <= (bbox[2] + pad) and (bbox[1] - pad) <= cy <= (bbox[3] + pad)


def _extract_strict_tables(page, page_num: int) -> list[tuple[tuple[float, float, float, float], list[list[str]], str]]:
    """Extract genuine tables via strategy='lines_strict', filtering out empty/1-row non-data tables."""
    results = []
    try:
        finder = page.find_tables(strategy="lines_strict")
        raw_tables = getattr(finder, "tables", None) or []
    except Exception:
        return results

    for tbl in raw_tables:
        try:
            rows = tbl.extract() or []
        except Exception:
            continue
        cleaned_rows: list[list[str]] = []
        non_empty_cells = 0
        for row in rows:
            c_row = [" ".join(str(c or "").split()) for c in (row or [])]
            if any(c_row):
                cleaned_rows.append(c_row)
                non_empty_cells += sum(1 for c in c_row if c)
        if len(cleaned_rows) < 2 or non_empty_cells < 2:
            continue
        md = _format_gfm_table(cleaned_rows)
        if md:
            bbox = tuple(float(v) for v in tbl.bbox)
            results.append((bbox, cleaned_rows, md))
    return results


def _collect_margin_candidates(doc) -> set[str]:
    """Identify repeating top/bottom margin boilerplate texts across >= 2 pages."""
    if len(doc) < 2:
        return set()
    counts: dict[str, int] = {}
    for page in doc:
        h = float(page.rect.height)
        seen_on_page: set[str] = set()
        try:
            blocks = page.get_text("dict", sort=True).get("blocks", [])
        except Exception:
            continue
        for b in blocks:
            if b.get("type") != 0:
                continue
            for ln in b.get("lines", []):
                y0 = float(ln["bbox"][1])
                y1 = float(ln["bbox"][3])
                if y0 < 30.0 or y1 > (h - 30.0):
                    txt = " ".join("".join(s.get("text", "") for s in ln.get("spans", [])).split())
                    if txt and 5 <= len(txt) <= 120:
                        seen_on_page.add(txt)
        for txt in seen_on_page:
            counts[txt] = counts.get(txt, 0) + 1
    return {txt for txt, c in counts.items() if c >= 2}


def _extract_page_layout(
    page,
    page_num: int,
    file_name: str,
    repeated_margins: set[str] | None = None,
) -> tuple[str, list[dict], int]:
    """
    Walk page dict blocks + strict tables, strip watermarks & boilerplate,
    re-attach Type3/small sub- & superscripts inline, and wrap in [PAGE n | file_name].
    Returns (markdown_text, tables_list, strict_tables_count).
    """
    strict_tables = _extract_strict_tables(page, page_num)
    table_bboxes = [t[0] for t in strict_tables]
    tables_out = [{"page": page_num, "rows": t[1]} for t in strict_tables]

    page_h = float(page.rect.height)
    d = page.get_text("dict", sort=True)
    raw_spans: list[dict] = []

    for b in d.get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            line_spans = ln.get("spans", [])
            line_txt = " ".join("".join(s.get("text", "") for s in line_spans).split())
            if not line_txt:
                continue
            ly0 = float(ln["bbox"][1])
            ly1 = float(ln["bbox"][3])

            # Strip repeated top/bottom page headers/footers & USP boilerplate lines
            if repeated_margins and (ly0 < 30.0 or ly1 > (page_h - 30.0)) and line_txt in repeated_margins:
                continue
            if _BOILERPLATE_LINE_RE.match(line_txt):
                continue
            if (ly0 < 30.0 or ly1 > (page_h - 30.0)) and line_txt.upper().startswith("USP-NF "):
                continue

            for sp in line_spans:
                txt = sp.get("text", "")
                if not txt:
                    continue
                size = float(sp.get("size", 0.0) or 0.0)
                bbox = tuple(float(v) for v in sp.get("bbox", (0, 0, 0, 0)))
                cx = (bbox[0] + bbox[2]) / 2.0
                cy = (bbox[1] + bbox[3]) / 2.0

                # Strip watermarks (size >= 28)
                stripped_sp = txt.strip().upper()
                if size >= 28.0 and (stripped_sp in _WATERMARK_TEXTS or len(stripped_sp) <= 30):
                    continue

                # Skip text already captured inside lines_strict tables
                if any(_point_in_bbox(cx, cy, tb) for tb in table_bboxes):
                    continue

                raw_spans.append({
                    "text": txt,
                    "size": size,
                    "font": str(sp.get("font", "") or ""),
                    "bbox": bbox,
                    "x0": bbox[0],
                    "y0": bbox[1],
                    "x1": bbox[2],
                    "y1": bbox[3],
                    "yc": cy,
                    "h": max(1.0, bbox[3] - bbox[1]),
                })

    if not raw_spans and not strict_tables:
        return "", tables_out, len(strict_tables)

    non_space_sizes = [sp["size"] for sp in raw_spans if sp["text"].strip() and sp["size"] > 0]
    body_size = statistics.median(non_space_sizes) if non_space_sizes else 9.0

    # Partition into base spans vs candidate sub/superscript spans
    normal_spans: list[dict] = []
    small_spans: list[dict] = []
    for sp in raw_spans:
        is_type3 = "type3" in (sp.get("font") or "").lower()
        is_small = sp["size"] > 0 and (
            sp["size"] <= (0.78 * body_size)
            or (is_type3 and sp["size"] < (0.92 * body_size))
        )
        # Keep revision markers ▲ and (NF ...) as normal spans unless tiny single char
        if is_small and sp["text"].strip() and len(sp["text"].strip()) <= 8 and sp["text"].strip() not in ("▲", "®", "©"):
            small_spans.append(sp)
        else:
            normal_spans.append(sp)

    # Group normal_spans into visual lines by y-center proximity
    normal_spans.sort(key=lambda s: (round(s["yc"], 1), s["x0"]))
    visual_lines: list[dict] = []
    for sp in normal_spans:
        placed = False
        # Check recent lines with compatible y-center
        for vline in reversed(visual_lines):
            if abs(sp["yc"] - vline["yc"]) <= max(4.2, 0.52 * vline["h"]):
                # Also check same vertical band; update running yc
                vline["spans"].append(sp)
                n_cnt = len(vline["spans"])
                vline["yc"] = (vline["yc"] * (n_cnt - 1) + sp["yc"]) / n_cnt
                vline["y0"] = min(vline["y0"], sp["y0"])
                vline["y1"] = max(vline["y1"], sp["y1"])
                vline["h"] = max(vline["h"], sp["h"])
                placed = True
                break
            if vline["yc"] < sp["yc"] - 15.0:
                break
        if not placed:
            visual_lines.append({
                "yc": sp["yc"],
                "y0": sp["y0"],
                "y1": sp["y1"],
                "h": sp["h"],
                "spans": [dict(sp, _role="normal")],
            })
            visual_lines[-1]["spans"][0]["_role"] = "normal"
        else:
            visual_lines[-1]["spans"][-1]["_role"] = "normal"

    # Re-attach small sub/superscript spans into matching visual lines
    for ssp in small_spans:
        best_line = None
        best_score = float("inf")
        for vline in visual_lines:
            # Must overlap vertically within tolerance (subscripts drop +2..+6 pt below line center)
            if ssp["y0"] <= (vline["y1"] + 5.0) and ssp["y1"] >= (vline["y0"] - 5.0):
                dy = abs(ssp["yc"] - vline["yc"])
                if dy <= max(7.5, vline["h"] * 1.1):
                    # Compute horizontal distance to nearest normal span in line
                    min_dx = min(
                        (
                            0.0 if (sp["x0"] - 1.0 <= ssp["x0"] <= sp["x1"] + 4.5 or sp["x0"] - 4.5 <= ssp["x1"] <= sp["x1"] + 1.0)
                            else min(abs(ssp["x0"] - sp["x1"]), abs(sp["x0"] - ssp["x1"]))
                        )
                        for sp in vline["spans"]
                    )
                    score = dy + 0.2 * min_dx
                    if score < best_score:
                        best_score = score
                        best_line = vline
        if best_line is not None:
            dy_signed = ssp["yc"] - best_line["yc"]
            role = "sub" if dy_signed >= 1.5 else ("sup" if dy_signed <= -1.5 else "normal")
            best_line["spans"].append(dict(ssp, _role=role, _base_yc=best_line["yc"]))
        else:
            visual_lines.append({
                "yc": ssp["yc"],
                "y0": ssp["y0"],
                "y1": ssp["y1"],
                "h": ssp["h"],
                "spans": [dict(ssp, _role="normal")],
            })

    # Reconstruct each visual line's text cleanly
    text_items: list[tuple[float, str]] = []
    for vline in visual_lines:
        spans = sorted(vline["spans"], key=lambda s: (s["x0"], s["y0"]))
        sub_sup_boxes = [(s["x0"], s["x1"]) for s in spans if s.get("_role") in ("sub", "sup")]

        # Filter placeholder space spans that overlap an attached sub/superscript span
        filtered_spans: list[dict] = []
        for s in spans:
            if not s["text"].strip() and sub_sup_boxes:
                sx0, sx1 = s["x0"], s["x1"]
                overlapped = any(
                    min(sx1, bx1) - max(sx0, bx0) >= 0.4 * max(0.5, min(sx1 - sx0, bx1 - bx0))
                    for bx0, bx1 in sub_sup_boxes
                )
                if overlapped:
                    continue
            filtered_spans.append(s)

        line_buf: list[str] = []
        prev_sp: dict | None = None
        for sp in filtered_spans:
            role = sp.get("_role", "normal")
            txt = sp["text"]
            if prev_sp is None:
                line_buf.append(txt.lstrip() if role != "normal" else txt)
                prev_sp = sp
                continue

            dx = sp["x0"] - prev_sp["x1"]
            if role == "sub" and dx <= 4.5:
                sub_txt = txt.strip()
                if not sub_txt:
                    continue
                prev_joined = "".join(line_buf)
                # Variable subscript like V_S, V_B, r_U, r_S, C_S, C_U vs chemical formula C6H7KO2
                m_var = re.search(r"([A-Za-z]+)$", prev_joined)
                prev_word = m_var.group(1) if m_var else ""
                if len(prev_word) == 1 and sub_txt.isalpha() and prev_word in ("V", "r", "C", "W", "M", "A", "P", "T", "k", "t", "n", "m", "f", "p", "E", "I"):
                    line_buf.append(f"_{sub_txt}")
                else:
                    line_buf.append(sub_txt)
            elif role == "sup" and dx <= 4.5:
                sup_txt = txt.strip()
                if not sup_txt:
                    continue
                if re.match(r"^[+-]?\d", sup_txt):
                    line_buf.append(f"^{sup_txt}")
                else:
                    line_buf.append(sup_txt)
            else:
                if prev_sp.get("_role") in ("sub", "sup"):
                    if dx > 2.5 and not txt.startswith((" ", ")", "]", ",", ".", ";", ":", "/", "-", "–", "}", "×")):
                        line_buf.append(" " + txt)
                    else:
                        line_buf.append(txt)
                else:
                    if dx > 2.8 and not (line_buf and line_buf[-1].endswith(" ")) and not txt.startswith(" "):
                        line_buf.append(" " + txt)
                    else:
                        line_buf.append(txt)
            prev_sp = sp

        reconstructed = re.sub(r"[ \t]{2,}", " ", "".join(line_buf)).strip()
        if reconstructed:
            text_items.append((vline["y0"], reconstructed))

    # Combine text lines and GFM tables in vertical y-order
    combined: list[tuple[float, str]] = list(text_items)
    for bbox, _rows, md in strict_tables:
        combined.append((bbox[1], f"\n{md}\n"))
    combined.sort(key=lambda item: item[0])

    body = "\n".join(item[1] for item in combined).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    if not body:
        return "", tables_out, len(strict_tables)
    return f"[PAGE {page_num} | {file_name}]\n{body}\n[/PAGE {page_num}]", tables_out, len(strict_tables)


def analyze_pdf_pages(
    pdf_bytes: bytes,
    file_name: str = "file.pdf",
    text_threshold: int = 40,
) -> list[PageAnalysis]:
    """Analyze every PDF page independently for digital vs hybrid_visual vs scanned_or_garbage_ocr."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    analyses: list[PageAnalysis] = []
    try:
        repeated_margins = _collect_margin_candidates(doc)
        for p_idx, page in enumerate(doc, 1):
            raw_text = page.get_text("text") or ""
            quality = _compute_text_quality(raw_text)
            image_coverage, has_large_img = _compute_image_coverage(page)
            try:
                drawings_count = len(page.get_drawings())
            except Exception:
                drawings_count = 0

            markdown_text, tables, tables_strict_count = _extract_page_layout(
                page, p_idx, file_name, repeated_margins=repeated_margins
            )

            # Strip [PAGE ...][/PAGE ...] wrapper when measuring content length
            inner_md = re.sub(r"^\[PAGE\s+\d+\s*\|[^\]]*\]\s*|\s*\[/PAGE\s+\d+\]$", "", markdown_text).strip()
            clean_char_count = len(inner_md) if inner_md else quality["clean_char_count"]
            noisy_ratio = quality["noisy_token_ratio"]
            garbage_ratio = quality["garbage_char_ratio"]

            is_scanned_or_garbage = (
                quality["clean_char_count"] < text_threshold
                or (image_coverage >= 0.65 and noisy_ratio >= 0.15)
                or noisy_ratio >= 0.25
                or garbage_ratio >= 0.08
            )

            if is_scanned_or_garbage:
                classification = "scanned_or_garbage_ocr"
                markdown_text = ""
                needs_vision = True
            elif (
                (has_large_img and 0.03 <= image_coverage < 0.65)
                or (drawings_count >= 40 and tables_strict_count == 0)
            ):
                classification = "hybrid_visual"
                needs_vision = True
            else:
                classification = "digital"
                needs_vision = False

            analyses.append(PageAnalysis(
                page_num=p_idx,
                classification=classification,
                raw_char_count=len(raw_text.strip()),
                clean_char_count=clean_char_count,
                image_coverage=image_coverage,
                noisy_token_ratio=noisy_ratio,
                garbage_char_ratio=garbage_ratio,
                drawings_count=drawings_count,
                tables_strict_count=tables_strict_count,
                markdown_text=markdown_text,
                tables=tables,
                needs_vision=needs_vision,
            ))
    finally:
        doc.close()
    return analyses


def inspect_pdf_content(pdf_bytes: bytes, text_threshold: int = 40) -> dict:
    """Extract per-page text from PDF bytes using PyMuPDF (fitz) and detect scanned/garbage-OCR PDFs."""
    analyses = analyze_pdf_pages(pdf_bytes, text_threshold=text_threshold)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        page_texts = [(page.get_text("text") or "") for page in doc]
    finally:
        doc.close()

    full_text = "\n".join(page_texts).strip()
    clean_pages = [a.markdown_text for a in analyses if a.markdown_text.strip()]
    clean_markdown = "\n\n".join(clean_pages).strip()

    if not analyses:
        is_scanned = True
    else:
        all_scanned = all(a.classification == "scanned_or_garbage_ocr" for a in analyses)
        is_scanned = len(full_text) < text_threshold or all_scanned

    return {
        "page_count": len(analyses),
        "page_texts": page_texts,
        "text": full_text,
        "is_scanned": is_scanned,
        "page_analyses": analyses,
        "clean_markdown": clean_markdown,
    }


def extract_pdf_pages_text(pdf_bytes: bytes, file_name: str = "file.pdf") -> list[dict]:
    """Extract non-empty per-page text records from PDF bytes via PyMuPDF (fitz)."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages: list[dict] = []
    try:
        for p_idx, page in enumerate(doc, 1):
            p_txt = page.get_text("text") or ""
            if p_txt.strip():
                pages.append({"file": file_name, "page": p_idx, "text": p_txt})
    finally:
        doc.close()
    return pages


def render_pdf_pages_to_images(
    pdf_bytes: bytes,
    max_pages: int = 6,
    dpi: int = 150,
    file_name: str = "file.pdf",
    page_numbers: list[int] | None = None,
) -> list[dict]:
    """Render PDF pages (or specified 1-based page_numbers) to PNG base64 payloads using PyMuPDF (fitz)."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    rendered: list[dict] = []
    try:
        total_pages = len(doc)
        if page_numbers is not None:
            target_indices = [p - 1 for p in page_numbers if 1 <= p <= total_pages]
        else:
            target_indices = list(range(total_pages))

        if max_pages is not None and max_pages > 0:
            target_indices = target_indices[:max_pages]

        for page_idx in target_indices:
            pix = doc[page_idx].get_pixmap(dpi=dpi)
            png_b64 = base64.b64encode(pix.tobytes("png")).decode("utf-8")
            rendered.append({
                "file_name": f"{file_name}::page_{page_idx + 1}.png",
                "page": page_idx + 1,
                "mime_type": "image/png",
                "data": png_b64,
            })
    finally:
        doc.close()
    return rendered


def extract_pdf_for_openai_parts(
    pdf_bytes: bytes,
    file_label: str,
    max_vision_pages: int = 6,
) -> list[dict]:
    """Per-page layout + OCR garbage gate converting PDF bytes to OpenAI/DeepSeek message content parts."""
    analyses = analyze_pdf_pages(pdf_bytes, file_name=file_label)
    parts: list[dict] = []

    text_blocks = [
        a.markdown_text
        for a in analyses
        if a.classification in ("digital", "hybrid_visual") and a.markdown_text.strip()
    ]
    if text_blocks:
        parts.append({
            "type": "text",
            "text": f"Nội dung PDF {file_label}:\n" + "\n\n".join(text_blocks),
        })

    vision_pages = [a.page_num for a in analyses if a.needs_vision]
    if vision_pages:
        if max_vision_pages and max_vision_pages > 0 and len(vision_pages) > max_vision_pages:
            logger.warning(
                "PDF '%s' có %d trang cần Vision, giới hạn ở %d trang.",
                file_label,
                len(vision_pages),
                max_vision_pages,
            )
        rendered = render_pdf_pages_to_images(
            pdf_bytes,
            max_pages=max_vision_pages,
            dpi=150,
            file_name=file_label,
            page_numbers=vision_pages,
        )
        for img in rendered:
            parts.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{img['data']}"
                },
            })
    return parts


def extract_first_page_payload(
    file_item: dict,
    max_text_chars: int = 2500,
    text_threshold: int = 40,
) -> dict:
    """
    Rút gọn file payload chỉ còn trang 1 cho bước nhận diện tên chuyên luận:
    - text/plain: cắt tối đa max_text_chars ký tự.
    - application/pdf: dùng PageAnalysis trang 1; nếu sạch -> trích text/plain (giữ nguyên chỉ số dưới Type3);
      nếu là trang scan / OCR rác -> giữ/cắt thành PDF 1 trang duy nhất.
    Luôn trả về file_item gốc nếu gặp lỗi giải mã hoặc PyMuPDF.
    """
    if not isinstance(file_item, dict):
        return file_item

    file_name = file_item.get("file_name") or file_item.get("name") or "document"
    mime_type = file_item.get("mime_type", "")
    data = file_item.get("data", "")
    if not data:
        return file_item

    try:
        if mime_type == "text/plain":
            raw_text = base64.b64decode(data).decode("utf-8", errors="ignore")
            sliced = raw_text[:max_text_chars]
            return {
                "file_name": file_name,
                "mime_type": "text/plain",
                "data": base64.b64encode(sliced.encode("utf-8")).decode("utf-8"),
            }

        if mime_type == "application/pdf" or str(file_name).lower().endswith(".pdf"):
            pdf_bytes = base64.b64decode(data)
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            try:
                page_count = len(doc)
                if page_count == 0:
                    return file_item
                single_doc = fitz.open()
                try:
                    single_doc.insert_pdf(doc, from_page=0, to_page=0)
                    single_bytes = single_doc.tobytes()
                finally:
                    single_doc.close()
            finally:
                doc.close()

            p1_analyses = analyze_pdf_pages(
                single_bytes,
                file_name=str(file_name),
                text_threshold=text_threshold,
            )
            if p1_analyses:
                p1 = p1_analyses[0]
                if p1.classification != "scanned_or_garbage_ocr":
                    clean_p1 = re.sub(
                        r"^\[PAGE\s+\d+\s*\|[^\]]*\]\s*|\s*\[/PAGE\s+\d+\]$",
                        "",
                        p1.markdown_text,
                    ).strip()
                    if len(clean_p1) >= text_threshold:
                        return {
                            "file_name": file_name,
                            "mime_type": "text/plain",
                            "data": base64.b64encode(
                                clean_p1[:max_text_chars].encode("utf-8")
                            ).decode("utf-8"),
                        }

            if page_count == 1:
                return file_item
            return {
                "file_name": file_name,
                "mime_type": "application/pdf",
                "data": base64.b64encode(single_bytes).decode("utf-8"),
            }
    except Exception as err:
        logger.debug("Lỗi extract_first_page_payload cho '%s': %s", file_name, err)
        return file_item

    return file_item


def prepare_file_for_ai(
    uploaded_files,
    extract_pdf_text: bool = False,
    pdf_mode: str | None = None,
):
    """
    Chuyển đổi file tải lên sang định dạng Base64 cho AI API.
    - PDF:
      - pdf_mode=None & extract_pdf_text=False (hoặc pdf_mode="raw"): giữ nguyên application/pdf.
      - pdf_mode="auto_layout": phân tích từng trang (PageAnalysis) — xuất text/plain Markdown sạch
        cho trang digital/hybrid_visual và PNG dpi=200 (tối đa 30 trang) cho trang scan/OCR rác/hybrid_visual.
      - pdf_mode="text": ưu tiên text/plain Markdown sạch (fallback PNG nếu tất cả các trang là scan/OCR rác).
      - extract_pdf_text=True (khi pdf_mode is None): tách text hoặc render PNG nếu scan/OCR rác.
    - DOCX: trích xuất văn bản (thứ tự XML, bảng lồng nhau, header/footer, OMML) và ảnh nhúng.
    - Ảnh (.png, .jpg/.jpeg, .webp, .gif): chuẩn hóa MIME (.jpg -> image/jpeg).
    """
    if not uploaded_files:
        return []
    if not isinstance(uploaded_files, list):
        uploaded_files = [uploaded_files]

    eff_mode = pdf_mode.strip().lower() if isinstance(pdf_mode, str) and pdf_mode.strip() else None
    docx_min_img = 80 if eff_mode in ("auto_layout", "text") else 0

    file_list = []
    for file in uploaded_files:
        try:
            file.seek(0)
            file_bytes = file.read()
            if not file_bytes:
                continue

            fname = file.name.lower()
            embedded_images = []

            if fname.endswith(".pdf"):
                if eff_mode in ("auto_layout", "text"):
                    analyses = analyze_pdf_pages(file_bytes, file_name=file.name)
                    text_pages = [
                        a.markdown_text
                        for a in analyses
                        if a.classification in ("digital", "hybrid_visual") and a.markdown_text.strip()
                    ]
                    if text_pages:
                        combined_md = "\n\n".join(text_pages)
                        file_list.append({
                            "file_name": file.name,
                            "mime_type": "text/plain",
                            "data": base64.b64encode(combined_md.encode("utf-8")).decode("utf-8"),
                        })

                    if eff_mode == "auto_layout":
                        vision_pages = [a.page_num for a in analyses if a.needs_vision]
                    else:
                        # "text" mode falls back to vision only if no digital text could be extracted at all
                        vision_pages = [a.page_num for a in analyses if a.needs_vision] if not text_pages else []

                    if vision_pages:
                        if len(vision_pages) > _MAX_AUTO_LAYOUT_VISION_PAGES:
                            logger.warning(
                                "PDF '%s' có %d trang cần render Vision (> %d); cắt tại %d trang.",
                                file.name,
                                len(vision_pages),
                                _MAX_AUTO_LAYOUT_VISION_PAGES,
                                _MAX_AUTO_LAYOUT_VISION_PAGES,
                            )
                            vision_pages = vision_pages[:_MAX_AUTO_LAYOUT_VISION_PAGES]
                        rendered_imgs = render_pdf_pages_to_images(
                            file_bytes,
                            max_pages=_MAX_AUTO_LAYOUT_VISION_PAGES,
                            dpi=200,
                            file_name=file.name,
                            page_numbers=vision_pages,
                        )
                        for img in rendered_imgs:
                            file_list.append({
                                "file_name": img["file_name"],
                                "mime_type": img["mime_type"],
                                "data": img["data"],
                            })
                    continue

                if extract_pdf_text and eff_mode != "raw":
                    pdf_info = inspect_pdf_content(file_bytes)
                    if not pdf_info["is_scanned"]:
                        out_text = pdf_info.get("clean_markdown") or pdf_info["text"]
                        file_bytes = out_text.encode("utf-8")
                        mime_type = "text/plain"
                    else:
                        rendered_imgs = render_pdf_pages_to_images(file_bytes, file_name=file.name)
                        for img in rendered_imgs:
                            file_list.append({
                                "file_name": img["file_name"],
                                "mime_type": img["mime_type"],
                                "data": img["data"],
                            })
                        continue
                else:
                    mime_type = "application/pdf"
            elif fname.endswith(".docx"):
                try:
                    docx_text, embedded_images = extract_docx_for_ai(
                        file_bytes,
                        file.name,
                        min_image_dim=docx_min_img,
                    )
                    file_bytes = docx_text.encode("utf-8")
                    mime_type = "text/plain"
                except Exception as docx_err:
                    raise ValueError(
                        f"Không thể đọc file Word '{file.name}' (tệp có thể bị hỏng hoặc không đúng định dạng .docx): {docx_err}"
                    ) from docx_err
            elif fname.endswith(".png"):
                mime_type = "image/png"
            elif fname.endswith((".jpg", ".jpeg")):
                mime_type = "image/jpeg"
            elif fname.endswith(".webp"):
                mime_type = "image/webp"
            elif fname.endswith(".gif"):
                mime_type = "image/gif"
            else:
                mime_type = "text/plain"

            file_list.append({
                "file_name": file.name,
                "mime_type": mime_type,
                "data": base64.b64encode(file_bytes).decode("utf-8"),
            })
            if fname.endswith(".docx") and embedded_images:
                file_list.extend(embedded_images)
        except ValueError:
            raise
        except Exception as e:
            logger.warning("Lỗi chuẩn bị file %s: %s", getattr(file, "name", "<unknown>"), e)

    return file_list
