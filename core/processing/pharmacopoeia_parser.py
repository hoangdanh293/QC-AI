# -*- coding: utf-8 -*-
"""
Deterministic Pharmacopoeia Preprocessor & Digital COA Table Extractor:
- Multi-monograph boundary slicing (with confidence < 0.75 fallback)
- USP-NF revision state machine (100% deterministic removal of 'Delete the following:')
- Auxiliary boilerplate stripping
- Section slicing & page_map tracking
- Post-delete general chapter extraction
- 0-token deterministic digital COA table extraction (PDF & DOCX)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import io
import logging
import re
from typing import TYPE_CHECKING

from core.processing.docx_omml_parser import DocxNumberingResolver, get_element_rich_text
from core.processing.general_chapters_kb import extract_chapter_refs

if TYPE_CHECKING:
    from core.processing.file_ingestion import PageAnalysis

logger = logging.getLogger(__name__)

_PAGE_OPEN_RE = re.compile(r"^\[PAGE\s+(\d+)\s*\|[^\]]*\]$")
_PAGE_CLOSE_RE = re.compile(r"^\[/PAGE\s+(\d+)\]$")

_DIRECTIVE_DELETE_RE = re.compile(r"^\s*Delete\s+the\s+following\s*:\s*$", re.IGNORECASE)
_DIRECTIVE_ADD_RE = re.compile(r"^\s*Add\s+the\s+following\s*:\s*$", re.IGNORECASE)
_DIRECTIVE_CHANGE_RE = re.compile(r"^\s*Change\s+to\s+read\s*:\s*$", re.IGNORECASE)
_NF_REVISION_END_RE = re.compile(r"▲\s*\((?:NF|USP)\s+[^)]+\)\s*$")

_SECTION_MAP = {
    "DEFINITION": "HEADER_DEFINITION",
    "CHARACTERS": "CHARACTERS",
    "CHARACTERISTICS": "CHARACTERS",
    "DESCRIPTION": "CHARACTERS",
    "IDENTIFICATION": "IDENTIFICATION",
    "TESTS": "TESTS",
    "SPECIFIC TESTS": "TESTS",
    "OTHER TESTS": "TESTS",
    "MICROBIAL ENUMERATION TESTS": "TESTS",
    "IMPURITIES": "IMPURITIES",
    "ASSAY": "ASSAY",
    "ADDITIONAL REQUIREMENTS": "ADDITIONAL_REQUIREMENTS",
    "PACKAGING AND STORAGE": "ADDITIONAL_REQUIREMENTS",
    "LABELLING": "ADDITIONAL_REQUIREMENTS",
    "LABELING": "ADDITIONAL_REQUIREMENTS",
    "STORAGE": "ADDITIONAL_REQUIREMENTS",
}

_TOP_SECTION_RE = re.compile(
    r"^(DEFINITION|CHARACTERS|CHARACTERISTICS|DESCRIPTION|IDENTIFICATION|"
    r"SPECIFIC TESTS|OTHER TESTS|TESTS|IMPURITIES|ASSAY|ADDITIONAL REQUIREMENTS|"
    r"PACKAGING AND STORAGE|LABELLING|LABELING|STORAGE)\s*:?\s*$"
)

_BOILERPLATE_PATTERNS = (
    re.compile(r"^\|\s*Topic/Question\s*\|\s*Contact\s*\|\s*Expert Committee\s*\|", re.IGNORECASE),
    re.compile(r"^\|\s*POTASSIUM SORBATE\s*\|\s*Documentary Standards Support\b", re.IGNORECASE),
    re.compile(r"^\|\s*REFERENCE STANDARD SUPPORT\s*\|\s*RS Technical Services\b", re.IGNORECASE),
    re.compile(r"^(?:Topic/Question|Expert Committee|REFERENCE STANDARD SUPPORT)\b", re.IGNORECASE),
    re.compile(r"^(?:Chromatographic Database Information|Most Recently Appeared In|Pharmacopeial Forum)\b", re.IGNORECASE),
    re.compile(r"^(?:Current DocID|DocId|DOI(?:\s+Ref)?|Status:\s*Currently Official|Official Date:|Document Type:)\b", re.IGNORECASE),
    re.compile(r"^(?:©\s*\d{4}\s*USPC|Do not distribute|Auxiliary Information\s*[-–])\b", re.IGNORECASE),
    re.compile(r"^OFFICIAL\s*$"),
)

_MONOGRAPH_START_RE = re.compile(
    r"^(?:Status:\s*Currently Official|DocId:\s*GUID-|([A-Z][A-Za-z0-9 ,\-()]+)$)"
)


@dataclass
class RevisionAction:
    directive: str          # "delete" | "add" | "change_to_read"
    section: str            # e.g., "ASSAY", "IDENTIFICATION", "DEFINITION", "IMPURITIES"
    line_start: int
    line_end: int
    removed_preview: str    # first <= 200 chars for UI audit notice
    line_count: int


@dataclass
class MonographSlice:
    monograph_name: str
    confidence: float               # 0.0..1.0; if < 0.75 fallback to full text
    clean_text: str                 # full cleaned text after Delete removal, ▲ cleanup, boilerplate removal
    sections: dict[str, str]        # HEADER_DEFINITION, CHARACTERS, IDENTIFICATION, TESTS, IMPURITIES, ASSAY, ADDITIONAL_REQUIREMENTS
    page_map: dict[str, list[int]]  # section_name -> [1-based page numbers]
    revisions: list[RevisionAction] = field(default_factory=list)
    general_chapters: list[str] = field(default_factory=list)
    dropped_boilerplate_chars: int = 0


def _is_boilerplate_line(line: str, in_boilerplate_table: bool) -> tuple[bool, bool]:
    """Return (should_drop, still_in_boilerplate_table)."""
    s = line.strip()
    if in_boilerplate_table:
        if s.startswith("|"):
            return True, True
        return False, False
    if s.startswith("|") and re.search(r"Topic/Question|REFERENCE STANDARD SUPPORT|Documentary Standards Support", s, re.IGNORECASE):
        return True, True
    for pat in _BOILERPLATE_PATTERNS:
        if pat.match(s):
            return True, False
    return False, False


def _clean_revision_markers(line: str) -> str:
    """Strip noisy ▲ delimiters and trailing (NF/USP dd-Mon-yyyy) revision tags."""
    out = re.sub(r"\s*\((?:NF|USP)\s+\d{1,2}-[A-Za-z]{3}-\d{4}\)", "", line)
    out = out.replace("▲", "")
    out = re.sub(r"[ \t]{2,}", " ", out).strip()
    return out


def _detect_monograph_title(lines: list[str]) -> str:
    """Infer monograph substance name from early non-boilerplate lines."""
    for ln in lines[:30]:
        s = ln.strip()
        if not s or _PAGE_OPEN_RE.match(s) or _PAGE_CLOSE_RE.match(s):
            continue
        if _TOP_SECTION_RE.match(s) or _DIRECTIVE_CHANGE_RE.match(s) or _DIRECTIVE_ADD_RE.match(s) or _DIRECTIVE_DELETE_RE.match(s):
            continue
        if any(pat.match(s) for pat in _BOILERPLATE_PATTERNS):
            continue
        if re.match(r"^(?:USP-NF|EP|BP|JP)\s+", s, re.IGNORECASE):
            cand = re.sub(r"^(?:USP-NF|EP|BP|JP)\s+", "", s, flags=re.IGNORECASE).strip()
            if 2 <= len(cand) <= 80:
                return cand
        if 2 <= len(s) <= 80 and not re.search(r"\d{2,}", s) and re.match(r"^[A-Za-z][A-Za-z0-9 ,\-()]+$", s):
            return s
    return ""


def _slice_target_monograph(text: str, target_monograph: str) -> tuple[str, float]:
    """
    If text contains multiple monographs (marked by Status:/DocId: or multiple DEFINITION headers),
    slice the section matching target_monograph when confidence >= 0.75.
    """
    if not target_monograph or not target_monograph.strip():
        return text, 1.0

    target_norm = re.sub(r"\s+", " ", target_monograph).strip().lower()
    lines = text.splitlines()
    # Find candidate monograph start indices (lines followed shortly by DEFINITION / formula)
    starts: list[tuple[int, str]] = []
    for idx, ln in enumerate(lines):
        s = ln.strip()
        if not s or _PAGE_OPEN_RE.match(s) or _PAGE_CLOSE_RE.match(s):
            continue
        if _TOP_SECTION_RE.match(s) or s.startswith("|"):
            continue
        lookahead = "\n".join(lines[idx + 1 : min(len(lines), idx + 12)])
        if "DEFINITION" in lookahead or "IDENTIFICATION" in lookahead:
            if 2 <= len(s) <= 80 and re.match(r"^[A-Za-z][A-Za-z0-9 ,\-()]+$", s):
                # Avoid splitting on short subheadings inside an already active monograph
                if not any(kw in s.lower() for kw in ("change to read", "add the following", "delete the following")):
                    # Check if previous line is page break or boilerplate or start of file
                    prev_nonempty = ""
                    for p_i in range(idx - 1, -1, -1):
                        ps = lines[p_i].strip()
                        if ps and not _PAGE_OPEN_RE.match(ps) and not _PAGE_CLOSE_RE.match(ps):
                            prev_nonempty = ps
                            break
                    if idx < 10 or any(pat.match(prev_nonempty) for pat in _BOILERPLATE_PATTERNS):
                        starts.append((idx, s))

    if len(starts) <= 1:
        # Single monograph document
        inferred = _detect_monograph_title(lines).lower()
        if inferred and (target_norm in inferred or inferred in target_norm):
            return text, 0.98
        return text, 0.90 if target_norm in text.lower() else 0.70

    # Multiple monograph boundaries detected
    best_idx = -1
    best_conf = 0.0
    for pos, (line_idx, title) in enumerate(starts):
        t_low = title.lower()
        if t_low == target_norm:
            best_idx, best_conf = pos, 0.98
            break
        if target_norm in t_low or t_low in target_norm:
            if 0.85 > best_conf:
                best_idx, best_conf = pos, 0.85

    if best_idx < 0 or best_conf < 0.75:
        return text, 0.50

    start_line = starts[best_idx][0]
    end_line = starts[best_idx + 1][0] if best_idx + 1 < len(starts) else len(lines)
    return "\n".join(lines[start_line:end_line]), best_conf


def parse_pharmacopoeia_text(text: str, target_monograph: str | None = None) -> MonographSlice:
    """
    Parse pharmacopoeial text deterministically:
    1. Multi-monograph boundary slicing (fallback if confidence < 0.75).
    2. Strip auxiliary boilerplate.
    3. Deterministic USP-NF revision state machine removing 100% of 'Delete the following:'.
    4. Partition into canonical sections + page_map.
    5. Extract general chapter references ONLY from post-delete clean text.
    """
    raw_text = text or ""
    if not raw_text.strip():
        return MonographSlice(
            monograph_name=(target_monograph or "").strip(),
            confidence=0.0,
            clean_text="",
            sections={},
            page_map={},
            revisions=[],
            general_chapters=[],
            dropped_boilerplate_chars=0,
        )

    sliced_text, confidence = _slice_target_monograph(raw_text, target_monograph or "")
    lines = sliced_text.splitlines()
    inferred_name = _detect_monograph_title(lines) or (target_monograph or "").strip()

    state = "NORMAL"  # "NORMAL" | "DELETE" | "ADD" | "CHANGE_TO_READ"
    delete_started_with_triangle = False
    delete_buf: list[str] = []
    delete_start_line = 0
    delete_section = "HEADER_DEFINITION"

    current_section = "HEADER_DEFINITION"
    current_page = 1
    in_bp_table = False
    dropped_bp_chars = 0

    revisions: list[RevisionAction] = []
    section_lines: dict[str, list[str]] = {}
    page_map: dict[str, list[int]] = {}
    clean_lines: list[str] = []

    def _flush_delete(end_line: int) -> None:
        nonlocal delete_buf, delete_started_with_triangle
        if delete_buf:
            joined = "\n".join(delete_buf)
            revisions.append(RevisionAction(
                directive="delete",
                section=delete_section,
                line_start=delete_start_line,
                line_end=end_line,
                removed_preview=re.sub(r"\s+", " ", joined).strip()[:200],
                line_count=len(delete_buf),
            ))
            delete_buf = []
        delete_started_with_triangle = False

    def _record_clean_line(ln: str, sec: str, pg: int, is_page_marker: bool = False) -> None:
        clean_lines.append(ln)
        if not is_page_marker and ln.strip():
            section_lines.setdefault(sec, []).append(ln)
            p_list = page_map.setdefault(sec, [])
            if pg not in p_list:
                p_list.append(pg)

    for idx, raw_ln in enumerate(lines, 1):
        stripped = raw_ln.strip()

        # Track [PAGE N | ...] and [/PAGE N] across all states
        m_open = _PAGE_OPEN_RE.match(stripped)
        if m_open:
            current_page = int(m_open.group(1))
            if state != "DELETE":
                clean_lines.append(raw_ln)
            continue
        m_close = _PAGE_CLOSE_RE.match(stripped)
        if m_close:
            if state != "DELETE":
                clean_lines.append(raw_ln)
            continue

        # Strip auxiliary boilerplate (tables, DocId, DOI, Contact, OFFICIAL)
        drop_bp, in_bp_table = _is_boilerplate_line(stripped, in_bp_table)
        if drop_bp:
            dropped_bp_chars += len(raw_ln)
            continue

        # Check top-level section header
        m_sec = _TOP_SECTION_RE.match(stripped)
        if m_sec:
            if state == "DELETE":
                _flush_delete(idx - 1)
            state = "NORMAL"
            sec_raw = m_sec.group(1)
            current_section = _SECTION_MAP.get(sec_raw, sec_raw)
            _record_clean_line(stripped, current_section, current_page)
            continue

        # Check revision directives
        if _DIRECTIVE_DELETE_RE.match(stripped):
            if state == "DELETE":
                _flush_delete(idx - 1)
            state = "DELETE"
            delete_started_with_triangle = False
            delete_start_line = idx
            delete_section = current_section
            delete_buf = []
            continue

        if _DIRECTIVE_ADD_RE.match(stripped):
            if state == "DELETE":
                _flush_delete(idx - 1)
            state = "ADD"
            revisions.append(RevisionAction(
                directive="add",
                section=current_section,
                line_start=idx,
                line_end=idx,
                removed_preview="",
                line_count=1,
            ))
            continue

        if _DIRECTIVE_CHANGE_RE.match(stripped):
            if state == "DELETE":
                _flush_delete(idx - 1)
            state = "CHANGE_TO_READ"
            revisions.append(RevisionAction(
                directive="change_to_read",
                section=current_section,
                line_start=idx,
                line_end=idx,
                removed_preview="",
                line_count=1,
            ))
            continue

        if state == "DELETE":
            if stripped:
                is_end_marker = bool(_NF_REVISION_END_RE.search(stripped)) or (
                    len(stripped) > 1 and stripped.endswith("▲")
                )
                if not delete_buf and stripped.startswith("▲"):
                    delete_buf.append(stripped)
                    if is_end_marker:
                        _flush_delete(idx)
                        state = "NORMAL"
                    else:
                        delete_started_with_triangle = True
                else:
                    delete_buf.append(stripped)
                    if delete_started_with_triangle and is_end_marker:
                        _flush_delete(idx)
                        state = "NORMAL"
            continue

        # NORMAL / ADD / CHANGE_TO_READ: clean ▲ and (NF ...) noise
        cleaned = _clean_revision_markers(raw_ln) if ("▲" in raw_ln or "(NF " in raw_ln or "(USP " in raw_ln) else raw_ln
        if cleaned.strip() or (clean_lines and clean_lines[-1].strip()):
            _record_clean_line(cleaned, current_section, current_page)

    if state == "DELETE":
        _flush_delete(len(lines))

    # Remove empty [PAGE N | ...]\n[/PAGE N] wrappers left behind after stripping boilerplate/Delete
    final_lines: list[str] = []
    i = 0
    while i < len(clean_lines):
        cur = clean_lines[i].strip()
        if _PAGE_OPEN_RE.match(cur):
            j = i + 1
            inner: list[str] = []
            while j < len(clean_lines) and not _PAGE_CLOSE_RE.match(clean_lines[j].strip()):
                inner.append(clean_lines[j])
                j += 1
            has_content = any(x.strip() for x in inner)
            if has_content:
                final_lines.append(clean_lines[i])
                final_lines.extend(inner)
                if j < len(clean_lines):
                    final_lines.append(clean_lines[j])
            i = j + 1 if j < len(clean_lines) else j
        else:
            final_lines.append(clean_lines[i])
            i += 1

    clean_text = re.sub(r"\n{3,}", "\n\n", "\n".join(final_lines)).strip()
    sections = {sec: "\n".join(lns).strip() for sec, lns in section_lines.items() if any(x.strip() for x in lns)}
    general_chapters = extract_chapter_refs(clean_text)

    return MonographSlice(
        monograph_name=inferred_name,
        confidence=confidence,
        clean_text=clean_text,
        sections=sections,
        page_map=page_map,
        revisions=revisions,
        general_chapters=general_chapters,
        dropped_boilerplate_chars=dropped_bp_chars,
    )


def slice_monograph_for_batch(
    slice_obj: MonographSlice,
    criteria_names: list[str],
    char_threshold: int = 25000,
) -> str:
    """
    Slice clean monograph text down to relevant sections for Step 2 batch SOP generation
    when clean_text exceeds char_threshold.
    """
    if not slice_obj or not slice_obj.clean_text:
        return ""
    if len(slice_obj.clean_text) <= char_threshold or not slice_obj.sections:
        return slice_obj.clean_text

    wanted: list[str] = []
    for base_sec in ("HEADER_DEFINITION",):
        if base_sec in slice_obj.sections:
            wanted.append(base_sec)

    joined_crit = " ".join(str(c or "") for c in (criteria_names or [])).lower()

    if any(k in joined_crit for k in ("định tính", "dinh tinh", "identification", "identity", "ir", "uv", "phổ", "spectro")):
        if "IDENTIFICATION" in slice_obj.sections:
            wanted.append("IDENTIFICATION")
            id_txt = slice_obj.sections["IDENTIFICATION"].lower()
            if "see tests" in id_txt or "see specific tests" in id_txt:
                if "TESTS" in slice_obj.sections:
                    wanted.append("TESTS")

    if any(k in joined_crit for k in ("định lượng", "dinh luong", "assay", "content", "hàm lượng", "potency")):
        if "ASSAY" in slice_obj.sections:
            wanted.append("ASSAY")

    if any(k in joined_crit for k in ("tạp chất", "tap chat", "impuri", "related", "aldehyde", "solvent", "dung môi", "kim loại", "heavy metal", "elemental")):
        for sec in ("IMPURITIES", "TESTS"):
            if sec in slice_obj.sections:
                wanted.append(sec)

    if any(k in joined_crit for k in (
        "cảm quan", "tính chất", "appearance", "character", "độ tan", "solubil",
        "ph", "mất khối lượng", "loss on drying", "nước", "water", "tro", "ash",
        "cắn", "ignition", "acid", "alkal", "kiềm", "độ trong", "clarity", "màu sắc",
        "color", "colour", "nóng chảy", "melting", "góc quay", "rotation", "độ nhớt",
        "viscos", "độ dẫn", "conduct", "vi sinh", "microb", "nội độc tố", "endotoxin",
        "vô khuẩn", "steril", "clorid", "chloride", "sulfat", "sulfate",
    )):
        for sec in ("CHARACTERS", "TESTS"):
            if sec in slice_obj.sections:
                wanted.append(sec)

    if "ADDITIONAL_REQUIREMENTS" in slice_obj.sections:
        wanted.append("ADDITIONAL_REQUIREMENTS")

    # Preserve canonical order & deduplicate
    order = [
        "HEADER_DEFINITION",
        "CHARACTERS",
        "IDENTIFICATION",
        "TESTS",
        "IMPURITIES",
        "ASSAY",
        "ADDITIONAL_REQUIREMENTS",
    ]
    seen = set(wanted)
    if len(seen) <= 2 and len(slice_obj.sections) > 2:
        return slice_obj.clean_text

    ordered_blocks = [slice_obj.sections[sec] for sec in order if sec in seen and slice_obj.sections.get(sec)]
    for sec, txt in slice_obj.sections.items():
        if sec not in order and sec in seen and txt:
            ordered_blocks.append(txt)
    return "\n\n".join(ordered_blocks) if ordered_blocks else slice_obj.clean_text


_TEST_COL_RE = re.compile(
    r"^(?:test(?:\s*item)?s?|parameter(?:s)?|item(?:s)?|characteristic(?:s)?|analysis|"
    r"chỉ\s*tiêu(?:\s*kiểm\s*nghiệm)?|tên\s*chỉ\s*tiêu|phép\s*thử)$",
    re.IGNORECASE,
)
_SPEC_COL_RE = re.compile(
    r"^(?:specification(?:s)?|spec\.?|limit(?:s)?|standard(?:s)?|acceptance\s*criteria|"
    r"requirement(?:s)?|yêu\s*cầu|tiêu\s*chuẩn|giới\s*hạn|mức\s*chất\s*lượng)$",
    re.IGNORECASE,
)
_RESULT_COL_RE = re.compile(
    r"^(?:result(?:s)?|found|observed|actual|kết\s*quả)$",
    re.IGNORECASE,
)
_META_ROW_RE = re.compile(
    r"^(?:approved\s*by|tested\s*by|checked\s*by|date|signature|conclusion|note|remark|page\s*\d+)$",
    re.IGNORECASE,
)


def _find_coa_columns(header_row: list[str]) -> tuple[int | None, int | None, int | None]:
    test_idx: int | None = None
    spec_idx: int | None = None
    result_idx: int | None = None

    for idx, cell in enumerate(header_row):
        c = " ".join(str(cell or "").split()).strip(" :.-")
        if not c:
            continue
        if test_idx is None and _TEST_COL_RE.match(c):
            test_idx = idx
        elif spec_idx is None and _SPEC_COL_RE.match(c):
            spec_idx = idx
        elif result_idx is None and _RESULT_COL_RE.match(c):
            result_idx = idx

    return test_idx, spec_idx, result_idx


def _extract_rows_from_table_matrix(
    rows: list[list[str]],
    file_name: str,
    page_num: int,
) -> list[dict]:
    if not rows or len(rows) < 3:
        return []
    header_idx = None
    test_idx = spec_idx = result_idx = None
    for r_i, row in enumerate(rows[:3]):
        t_i, s_i, res_i = _find_coa_columns(row)
        if t_i is not None and s_i is not None:
            header_idx = r_i
            test_idx, spec_idx, result_idx = t_i, s_i, res_i
            break

    if header_idx is None or test_idx is None or spec_idx is None:
        return []

    extracted: list[dict] = []
    for row in rows[header_idx + 1 :]:
        if max(test_idx, spec_idx) >= len(row):
            continue
        name = " ".join(str(row[test_idx] or "").split()).strip()
        spec = " ".join(str(row[spec_idx] or "").split()).strip()
        if not name or not spec:
            continue
        if _META_ROW_RE.match(name) or _TEST_COL_RE.match(name):
            continue
        extracted.append({
            "ten_chi_tieu": name,
            "gioi_han": spec,
            "source_file": file_name,
            "source_page": page_num,
            "source_section": "COA Table",
            "source_quote": f"{name} | {spec}",
        })
    return extracted if len(extracted) >= 2 else []


def extract_digital_coa_table(
    pages: list[PageAnalysis] | None = None,
    docx_bytes: bytes | None = None,
    file_name: str = "",
) -> list[dict] | None:
    """
    0-token deterministic COA table extractor for clean digital PDFs & DOCX tables.
    Returns None whenever OCR quality or table structure confidence is below threshold.
    """
    if pages is not None:
        if not pages:
            return None
        for p in pages:
            if (
                p.classification != "digital"
                or p.clean_char_count < 80
                or p.garbage_char_ratio >= 0.02
                or p.noisy_token_ratio >= 0.05
                or p.image_coverage >= 0.70
            ):
                return None

        all_items: list[dict] = []
        for p in pages:
            for tbl in (p.tables or []):
                rows = tbl.get("rows") or []
                items = _extract_rows_from_table_matrix(rows, file_name or "COA.pdf", p.page_num)
                if items:
                    all_items.extend(items)
        return all_items if len(all_items) >= 2 else None

    if docx_bytes:
        try:
            import docx

            doc = docx.Document(io.BytesIO(docx_bytes))
            resolver = DocxNumberingResolver(doc=doc, resolve_xml=True)
            all_items = []
            for table in doc.tables:
                matrix: list[list[str]] = []
                for row in table.rows:
                    row_vals: list[str] = []
                    for cell in row.cells:
                        cell_parts = [
                            get_element_rich_text(p._p, p, numbering_resolver=resolver)
                            for p in cell.paragraphs
                        ]
                        row_vals.append(" ".join(x for x in cell_parts if x).strip())
                    matrix.append(row_vals)
                items = _extract_rows_from_table_matrix(matrix, file_name or "COA.docx", 1)
                if items:
                    all_items.extend(items)
            return all_items if len(all_items) >= 2 else None
        except Exception as err:
            logger.debug("extract_digital_coa_table DOCX error for '%s': %s", file_name, err)
            return None

    return None
