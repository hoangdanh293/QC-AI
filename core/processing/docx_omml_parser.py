# -*- coding: utf-8 -*-
"""
Pure-Python DOCX XML, numbering, OMML math-to-LaTeX, and table extraction helpers.
Zero Streamlit dependency.
"""

import base64
import html
import io
import logging
import os

logger = logging.getLogger(__name__)

_OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_BULLET_CHAR_MAP = {
    "\uf0fc": "✓",  # Wingdings checkmark
    "\uf0fe": "✓",  # Wingdings checkmark alt
    "\uf0b7": "•",  # Wingdings bullet
    "\uf0a7": "▪",  # Wingdings small square
    "o": "◦",       # Wingdings o -> white circle
    "✓": "✓",
    "✔": "✔",
    "•": "•",
    "●": "●",
    "■": "■",
    "–": "–",
}

_SUPPORTED_IMG_MIMES = {
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/webp": "image/webp",
    "image/gif": "image/gif",
}


def escape_katex(text: str) -> str:
    if not text:
        return ""
    s = text
    s = s.replace("\\", "\\backslash ")
    s = s.replace("%", "\\%")
    s = s.replace("_", "\\_")
    s = s.replace("{", "\\{")
    s = s.replace("}", "\\}")
    s = s.replace("&", "\\&")
    s = s.replace("#", "\\#")
    s = s.replace("$", "\\$")

    has_alpha = any(c.isalpha() for c in s)
    has_non_ascii = any(ord(c) > 127 for c in s)

    if has_alpha:
        is_single_ascii_alpha = len(s) == 1 and s.isalpha() and ord(s) <= 127
        if not is_single_ascii_alpha or has_non_ascii:
            return f"\\text{{{s}}}"
    return s


def parse_omml_to_latex(elem) -> str:
    """Convert Office Math XML (OMML) element tree to LaTeX math string."""
    if elem is None:
        return ""
    tag = elem.tag.split("}")[-1]
    if tag in ("oMath", "oMathPara"):
        return "".join(parse_omml_to_latex(child) for child in elem)
    elif tag == "r":
        t_elems = elem.findall(f".//{{{_OMML_NS}}}t")
        run_text = "".join(t.text for t in t_elems if t.text)
        return escape_katex(run_text)
    elif tag == "f":
        num_elem = elem.find(f"{{{_OMML_NS}}}num")
        den_elem = elem.find(f"{{{_OMML_NS}}}den")
        num_str = parse_omml_to_latex(num_elem) if num_elem is not None else ""
        den_str = parse_omml_to_latex(den_elem) if den_elem is not None else ""
        return f"\\frac{{{num_str}}}{{{den_str}}}"
    elif tag in ("num", "den", "e", "sub", "sup"):
        return "".join(parse_omml_to_latex(child) for child in elem)
    elif tag == "sSub":
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        sub_elem = elem.find(f"{{{_OMML_NS}}}sub")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        sub_str = parse_omml_to_latex(sub_elem) if sub_elem is not None else ""
        return f"{e_str}_{{{sub_str}}}"
    elif tag == "sSup":
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        sup_elem = elem.find(f"{{{_OMML_NS}}}sup")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        sup_str = parse_omml_to_latex(sup_elem) if sup_elem is not None else ""
        return f"{e_str}^{{{sup_str}}}"
    elif tag == "sSubSup":
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        sub_elem = elem.find(f"{{{_OMML_NS}}}sub")
        sup_elem = elem.find(f"{{{_OMML_NS}}}sup")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        sub_str = parse_omml_to_latex(sub_elem) if sub_elem is not None else ""
        sup_str = parse_omml_to_latex(sup_elem) if sup_elem is not None else ""
        return f"{e_str}_{{{sub_str}}}^{{{sup_str}}}"
    elif tag == "d":
        d_pr = elem.find(f"{{{_OMML_NS}}}dPr")
        beg = "("
        end = ")"
        if d_pr is not None:
            beg_el = d_pr.find(f"{{{_OMML_NS}}}begChr")
            if beg_el is not None:
                for k, v in beg_el.attrib.items():
                    if k.endswith("val") or k == "val":
                        beg = v
                        break
            end_el = d_pr.find(f"{{{_OMML_NS}}}endChr")
            if end_el is not None:
                for k, v in end_el.attrib.items():
                    if k.endswith("val") or k == "val":
                        end = v
                        break
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        beg_escaped = "\\" + beg if beg in ("{", "}") else beg
        end_escaped = "\\" + end if end in ("{", "}") else end
        return f"{beg_escaped}{e_str}{end_escaped}"
    elif tag == "limLow":
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        lim_elem = elem.find(f"{{{_OMML_NS}}}lim")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        lim_str = parse_omml_to_latex(lim_elem) if lim_elem is not None else ""
        return f"{{{e_str}}}_{{{lim_str}}}"
    elif tag == "limUpp":
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        lim_elem = elem.find(f"{{{_OMML_NS}}}lim")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        lim_str = parse_omml_to_latex(lim_elem) if lim_elem is not None else ""
        return f"{{{e_str}}}^{{{lim_str}}}"
    elif tag == "rad":
        deg_elem = elem.find(f"{{{_OMML_NS}}}deg")
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        deg_str = parse_omml_to_latex(deg_elem) if deg_elem is not None else ""
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        if deg_str:
            return f"\\sqrt[{deg_str}]{{{e_str}}}"
        return f"\\sqrt{{{e_str}}}"
    elif tag == "nary":
        nary_pr = elem.find(f"{{{_OMML_NS}}}naryPr")
        sub_elem = elem.find(f"{{{_OMML_NS}}}sub")
        sup_elem = elem.find(f"{{{_OMML_NS}}}sup")
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        op = "\\sum"
        if nary_pr is not None:
            chr_el = nary_pr.find(f"{{{_OMML_NS}}}chr")
            if chr_el is not None:
                val = ""
                for k, v in chr_el.attrib.items():
                    if k.endswith("val") or k == "val":
                        val = v
                        break
                if val == "∫" or "int" in val:
                    op = "\\int"
                elif val == "∏":
                    op = "\\prod"
                elif val == "∑":
                    op = "\\sum"
        sub_str = parse_omml_to_latex(sub_elem) if sub_elem is not None else ""
        sup_str = parse_omml_to_latex(sup_elem) if sup_elem is not None else ""
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        limits = ""
        if sub_str:
            limits += f"_{{{sub_str}}}"
        if sup_str:
            limits += f"^{{{sup_str}}}"
        return f"{op}{limits} {{{e_str}}}"
    else:
        return "".join(parse_omml_to_latex(child) for child in elem)


def _to_roman(n: int) -> str:
    vals = [
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
        (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
        (5, "V"), (4, "IV"), (1, "I"),
    ]
    res = ""
    for v, s in vals:
        while n >= v:
            res += s
            n -= v
    return res


def _format_by_fmt(count: int, fmt: str) -> str:
    if fmt == "upperLetter":
        return chr(ord("A") + (count - 1) % 26)
    elif fmt == "lowerLetter":
        return chr(ord("a") + (count - 1) % 26)
    elif fmt == "upperRoman":
        return _to_roman(count)
    elif fmt == "lowerRoman":
        return _to_roman(count).lower()
    return str(count)


class DocxNumberingResolver:
    """Stateful numbering.xml & counter resolver for paragraphs in a python-docx Document."""

    def __init__(self, doc=None, resolve_xml: bool = True):
        self.doc = doc
        self.resolve_xml = resolve_xml
        self.num_counters: dict[int, list[int]] = {}
        self._abs_num_cache: dict = {}
        self._cache_built = False

    def _build_abs_num_cache(self) -> None:
        if self._cache_built or not self.resolve_xml or self.doc is None:
            return
        self._cache_built = True
        try:
            numbering_part = self.doc.part.numbering_part
        except Exception:
            return
        if numbering_part is None:
            return
        root = numbering_part._element
        for abs_num in root.findall(f"{{{_W_NS}}}abstractNum"):
            abs_id_el = abs_num.get(f"{{{_W_NS}}}abstractNumId")
            if abs_id_el is None:
                continue
            abs_id = int(abs_id_el)
            self._abs_num_cache[abs_id] = {}
            for lvl in abs_num.findall(f"{{{_W_NS}}}lvl"):
                ilvl_val = int(lvl.get(f"{{{_W_NS}}}ilvl", 0))
                fmt_el = lvl.find(f"{{{_W_NS}}}numFmt")
                txt_el = lvl.find(f"{{{_W_NS}}}lvlText")
                fmt = fmt_el.get(f"{{{_W_NS}}}val", "") if fmt_el is not None else ""
                txt = txt_el.get(f"{{{_W_NS}}}val", "") if txt_el is not None else ""
                self._abs_num_cache[abs_id][ilvl_val] = {"numFmt": fmt, "lvlText": txt}
        self._abs_num_cache["__numid_map__"] = {}
        for num_el in root.findall(f"{{{_W_NS}}}num"):
            num_id_val = num_el.get(f"{{{_W_NS}}}numId")
            abs_ref = num_el.find(f"{{{_W_NS}}}abstractNumId")
            if num_id_val and abs_ref is not None:
                abs_ref_val = abs_ref.get(f"{{{_W_NS}}}val")
                if abs_ref_val is not None:
                    self._abs_num_cache["__numid_map__"][int(num_id_val)] = int(abs_ref_val)

    def _resolve_bullet_char(self, num_id: int, ilvl: int) -> str | None:
        self._build_abs_num_cache()
        numid_map = self._abs_num_cache.get("__numid_map__", {})
        abs_id = numid_map.get(num_id)
        if abs_id is None:
            return None
        lvl_data = self._abs_num_cache.get(abs_id, {}).get(ilvl, {})
        fmt = lvl_data.get("numFmt", "")
        txt = lvl_data.get("lvlText", "")
        if fmt == "bullet":
            resolved = _BULLET_CHAR_MAP.get(txt)
            if resolved:
                return resolved + " "
            if txt and len(txt) <= 2:
                return txt + " "
            return "• "
        return None

    def _get_num_fmt_local(self, nid: int, ilv: int) -> str:
        self._build_abs_num_cache()
        nmap = self._abs_num_cache.get("__numid_map__", {})
        aid = nmap.get(nid)
        if aid is None:
            return "decimal"
        return self._abs_num_cache.get(aid, {}).get(ilv, {}).get("numFmt", "decimal")

    def get_paragraph_prefix(self, p) -> str:
        p_pr = p._p.pPr
        if p_pr is None or p_pr.numPr is None:
            return ""
        num_pr = p_pr.numPr
        num_id = num_pr.numId.val if num_pr.numId is not None else None
        ilvl = num_pr.ilvl.val if num_pr.ilvl is not None else 0
        if num_id is None or (self.resolve_xml and num_id == 0):
            return ""

        if self.resolve_xml:
            bullet_char = self._resolve_bullet_char(num_id, ilvl)
            if bullet_char is not None:
                return bullet_char

        style_lower = p.style.name.lower() if p.style else ""
        if "bullet" in style_lower:
            return "• "

        num_fmt_cur = self._get_num_fmt_local(num_id, ilvl) if self.resolve_xml else "decimal"
        if num_id not in self.num_counters:
            self.num_counters[num_id] = [0] * 9
        self.num_counters[num_id][ilvl] += 1
        for i in range(ilvl + 1, 9):
            self.num_counters[num_id][i] = 0

        cnt = self.num_counters[num_id][ilvl]
        label = _format_by_fmt(cnt, num_fmt_cur) if self.resolve_xml else str(cnt)
        if ilvl == 0:
            return f"{label}. "
        elif ilvl == 1:
            if self.resolve_xml:
                parent_fmt = self._get_num_fmt_local(num_id, 0)
                parent_label = _format_by_fmt(self.num_counters[num_id][0], parent_fmt)
            else:
                parent_label = str(self.num_counters[num_id][0])
            return f"{parent_label}.{label}. "
        return f"{label}. "


def get_element_rich_text(element, p_obj=None, numbering_resolver: DocxNumberingResolver | None = None) -> str:
    """Extract paragraph/element text preserving numbering prefixes, <w:br>, and OMML formulas."""
    parts: list[str] = []
    if p_obj is not None and numbering_resolver is not None:
        pref = numbering_resolver.get_paragraph_prefix(p_obj)
        if pref:
            parts.append(pref)

    def recurse(node):
        tag = node.tag.split("}")[-1]
        if tag == "r":
            for child in node:
                child_tag = child.tag.split("}")[-1]
                if child_tag == "t" and child.text:
                    parts.append(child.text)
        elif tag in ("oMath", "oMathPara"):
            latex = parse_omml_to_latex(node)
            if latex:
                parts.append(f" $\\displaystyle {latex}$ ")
        elif tag == "br":
            parts.append("\n")
        elif tag == "p" and node != element:
            if parts and parts[-1] != "\n":
                parts.append("\n")
            for child in node:
                recurse(child)
        else:
            for child in node:
                recurse(child)

    recurse(element)
    return "".join(parts).strip()


def read_table_as_html(
    table,
    numbering_resolver: DocxNumberingResolver | None = None,
    escape_cells: bool = False,
) -> list[str]:
    """Convert a python-docx Table to HTML table lines preserving colspan and rowspan."""
    n_rows = len(table.rows)
    if n_rows == 0:
        return []
    n_cols = max(len(row.cells) for row in table.rows) if table.rows else 0
    if n_cols == 0:
        return []

    grid = [[None for _ in range(n_cols)] for _ in range(n_rows)]
    for r_idx, row in enumerate(table.rows):
        for c_idx, cell in enumerate(row.cells):
            if c_idx < n_cols:
                grid[r_idx][c_idx] = cell

    visited = set()
    html_rows: list[str] = []

    for r_idx in range(n_rows):
        row_cells_html: list[str] = []
        for c_idx in range(n_cols):
            cell = grid[r_idx][c_idx]
            if cell is None:
                continue
            tc_el = cell._tc
            if tc_el in visited:
                continue
            visited.add(tc_el)

            colspan = 1
            while (
                c_idx + colspan < n_cols
                and grid[r_idx][c_idx + colspan] is not None
                and grid[r_idx][c_idx + colspan]._tc == tc_el
            ):
                colspan += 1

            rowspan = 1
            while (
                r_idx + rowspan < n_rows
                and grid[r_idx + rowspan][c_idx] is not None
                and grid[r_idx + rowspan][c_idx]._tc == tc_el
            ):
                rowspan += 1

            for dr in range(rowspan):
                for dc in range(colspan):
                    if (
                        r_idx + dr < n_rows
                        and c_idx + dc < n_cols
                        and grid[r_idx + dr][c_idx + dc] is not None
                    ):
                        visited.add(grid[r_idx + dr][c_idx + dc]._tc)

            cell_paras_text = []
            for p in cell.paragraphs:
                p_txt = get_element_rich_text(p._p, p, numbering_resolver=numbering_resolver)
                if p_txt:
                    cell_paras_text.append(html.escape(p_txt) if escape_cells else p_txt)
            cell_text = "<br>".join(cell_paras_text)

            td_attrs = []
            if colspan > 1:
                td_attrs.append(f'colspan="{colspan}"')
            if rowspan > 1:
                td_attrs.append(f'rowspan="{rowspan}"')
            attrs_str = " " + " ".join(td_attrs) if td_attrs else ""
            row_cells_html.append(
                f'<td{attrs_str} style="border: 1px solid #ccc; padding: 8px; vertical-align: top;">{cell_text}</td>'
            )

        if row_cells_html:
            html_rows.append("  <tr>\n    " + "\n    ".join(row_cells_html) + "\n  </tr>")

    return [
        '<table style="border-collapse: collapse; width: 100%; border: 1px solid #ccc; font-family: sans-serif; font-size: 14px; margin-bottom: 15px;">',
        *html_rows,
        "</table>",
    ]


def extract_docx_rich_html(file_bytes: bytes) -> tuple[str, int]:
    """Parse a DOCX byte payload into rich text + HTML tables (used by Training AI UI)."""
    import docx

    doc = docx.Document(io.BytesIO(file_bytes))
    resolver = DocxNumberingResolver(doc=doc, resolve_xml=True)
    full_text: list[str] = []

    for p in doc.paragraphs:
        p_text = get_element_rich_text(p._p, p, numbering_resolver=resolver)
        if p_text:
            full_text.append(p_text)

    for table in doc.tables:
        html_lines = read_table_as_html(table, numbering_resolver=resolver)
        if html_lines:
            full_text.extend(html_lines)
            full_text.append("")

    return "\n".join(full_text), len(full_text)


def extract_docx_for_ai(file_bytes: bytes, file_name: str) -> tuple[str, list[dict]]:
    """Extract text (headers, paragraphs, nested tables, footers, OMML math) and embedded images from DOCX."""
    import docx

    doc = docx.Document(io.BytesIO(file_bytes))
    resolver = DocxNumberingResolver(doc=doc, resolve_xml=False)
    full_text: list[str] = []
    seen_cells = set()

    def extract_table_lines(table) -> list[str]:
        tbl_lines: list[str] = []
        for row in table.rows:
            row_text: list[str] = []
            for cell in row.cells:
                tc_el = cell._tc
                if tc_el in seen_cells:
                    continue
                seen_cells.add(tc_el)

                cell_parts: list[str] = []
                for p in cell.paragraphs:
                    p_txt = get_element_rich_text(p._p, p, numbering_resolver=resolver)
                    if p_txt:
                        cell_parts.append(p_txt)
                for nested_tbl in cell.tables:
                    nested_lines = extract_table_lines(nested_tbl)
                    if nested_lines:
                        cell_parts.extend(nested_lines)
                if cell_parts:
                    row_text.append(" ".join(cell_parts))
            if row_text:
                tbl_lines.append(" | ".join(row_text))
        return tbl_lines

    def extract_header_footer_lines(hf_obj) -> list[str]:
        hf_lines: list[str] = []
        if hf_obj is None:
            return hf_lines
        for p in hf_obj.paragraphs:
            p_txt = get_element_rich_text(p._p, p, numbering_resolver=resolver)
            if p_txt:
                hf_lines.append(p_txt)
        for tbl in hf_obj.tables:
            hf_lines.extend(extract_table_lines(tbl))
        return hf_lines

    seen_hf_blocks = set()
    footer_blocks: list[str] = []
    for section in doc.sections:
        h_lines = extract_header_footer_lines(section.header)
        if h_lines:
            h_key = ("header", "\n".join(h_lines))
            if h_key not in seen_hf_blocks:
                seen_hf_blocks.add(h_key)
                full_text.extend(h_lines)
        f_lines = extract_header_footer_lines(section.footer)
        if f_lines:
            f_key = ("footer", "\n".join(f_lines))
            if f_key not in seen_hf_blocks:
                seen_hf_blocks.add(f_key)
                footer_blocks.extend(f_lines)

    for para in doc.paragraphs:
        p_txt = get_element_rich_text(para._p, para, numbering_resolver=resolver)
        if p_txt:
            full_text.append(p_txt)

    for table in doc.tables:
        full_text.extend(extract_table_lines(table))

    if footer_blocks:
        full_text.extend(footer_blocks)

    embedded_images: list[dict] = []
    seen_img_parts = set()

    def _collect_part_images(part_obj):
        if part_obj is None or not hasattr(part_obj, "related_parts"):
            return
        for rel_id, rel_part in part_obj.related_parts.items():
            ct = str(getattr(rel_part, "content_type", "") or "").lower().strip()
            norm_ct = _SUPPORTED_IMG_MIMES.get(ct)
            if not norm_ct:
                continue
            part_key = str(getattr(rel_part, "partname", "") or rel_id)
            if part_key in seen_img_parts:
                continue
            blob = getattr(rel_part, "blob", b"")
            if not blob:
                continue
            seen_img_parts.add(part_key)
            img_label = os.path.basename(part_key) or str(rel_id)
            embedded_images.append({
                "file_name": f"{file_name}::{img_label}",
                "mime_type": norm_ct,
                "data": base64.b64encode(blob).decode("utf-8"),
            })

    _collect_part_images(doc.part)
    for section in doc.sections:
        for hf_obj in (section.header, section.footer):
            if hf_obj is not None and hasattr(hf_obj, "part"):
                _collect_part_images(hf_obj.part)

    return "\n".join(full_text), embedded_images
