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
import re
import struct

logger = logging.getLogger(__name__)

_OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"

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

_SYMBOL_FONT_MAP = {
    ("Symbol", "00B0"): "°",
    ("Symbol", "00B1"): "±",
    ("Symbol", "00B5"): "µ",
    ("Symbol", "00D7"): "×",
    ("Symbol", "00F7"): "÷",
    ("Symbol", "00A3"): "≤",
    ("Symbol", "00B3"): "≥",
    ("Symbol", "00B9"): "≠",
    ("Symbol", "00BB"): "≈",
    ("Symbol", "0061"): "α",
    ("Symbol", "0062"): "β",
    ("Symbol", "0067"): "γ",
    ("Symbol", "0064"): "δ",
    ("Symbol", "006D"): "µ",
    ("Symbol", "0073"): "σ",
    ("Symbol", "0057"): "Ω",
    ("Wingdings", "F0FC"): "✓",
    ("Wingdings", "F0FE"): "✓",
    ("Wingdings", "F0B7"): "•",
    ("Wingdings", "F0A7"): "▪",
    ("Wingdings", "00FC"): "✓",
    ("Wingdings", "00FE"): "✓",
    ("Wingdings", "00B7"): "•",
    ("Wingdings", "00A7"): "▪",
}

_SUPPORTED_IMG_MIMES = {
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/webp": "image/webp",
    "image/gif": "image/gif",
}

_OMML_KNOWN_FUNCS = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "log", "ln", "exp", "lim", "max", "min", "sup", "inf", "det", "arg",
})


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


def _get_omml_attr_val(el, default: str = "") -> str:
    if el is None:
        return default
    for k, v in el.attrib.items():
        if k.endswith("val") or k == "val":
            return v
    return default


def _extract_omml_plain_text(elem) -> str:
    if elem is None:
        return ""
    t_elems = elem.findall(f".//{{{_OMML_NS}}}t")
    return "".join(t.text for t in t_elems if t.text).strip()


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
    elif tag == "sPre":
        sub_elem = elem.find(f"{{{_OMML_NS}}}sub")
        sup_elem = elem.find(f"{{{_OMML_NS}}}sup")
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        sub_str = parse_omml_to_latex(sub_elem) if sub_elem is not None else ""
        sup_str = parse_omml_to_latex(sup_elem) if sup_elem is not None else ""
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        pre = "{}"
        if sub_str:
            pre += f"_{{{sub_str}}}"
        if sup_str:
            pre += f"^{{{sup_str}}}"
        return f"{pre}{{{e_str}}}"
    elif tag == "bar":
        bar_pr = elem.find(f"{{{_OMML_NS}}}barPr")
        pos = "top"
        if bar_pr is not None:
            pos_el = bar_pr.find(f"{{{_OMML_NS}}}pos")
            pos_val = _get_omml_attr_val(pos_el, "top").lower()
            if pos_val:
                pos = pos_val
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        if pos == "bot":
            return f"\\underline{{{e_str}}}"
        return f"\\overline{{{e_str}}}"
    elif tag == "acc":
        acc_pr = elem.find(f"{{{_OMML_NS}}}accPr")
        acc_chr = "^"
        if acc_pr is not None:
            chr_el = acc_pr.find(f"{{{_OMML_NS}}}chr")
            val = _get_omml_attr_val(chr_el, "^")
            if val:
                acc_chr = val
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        acc_map = {
            "^": "\\hat",
            "\u0302": "\\hat",
            "~": "\\tilde",
            "\u0303": "\\tilde",
            "\u02d9": "\\dot",
            "\u0307": "\\dot",
            "\u00a8": "\\ddot",
            "\u0308": "\\ddot",
            "\u2192": "\\vec",
            "\u20d7": "\\vec",
            "\u00af": "\\bar",
            "\u0304": "\\bar",
        }
        cmd = acc_map.get(acc_chr, "\\hat")
        return f"{cmd}{{{e_str}}}"
    elif tag == "func":
        fname_elem = elem.find(f"{{{_OMML_NS}}}fName")
        e_elem = elem.find(f"{{{_OMML_NS}}}e")
        raw_fname = _extract_omml_plain_text(fname_elem)
        e_str = parse_omml_to_latex(e_elem) if e_elem is not None else ""
        if raw_fname.lower() in _OMML_KNOWN_FUNCS:
            return f"\\{raw_fname.lower()}{{{e_str}}}"
        fname_latex = parse_omml_to_latex(fname_elem) if fname_elem is not None else ""
        if raw_fname and all(c.isalnum() or c in "._-" for c in raw_fname):
            return f"\\operatorname{{{raw_fname}}}{{{e_str}}}"
        return f"{fname_latex}{{{e_str}}}"
    elif tag == "m":
        rows_latex: list[str] = []
        for mr in elem.findall(f"{{{_OMML_NS}}}mr"):
            cells = [parse_omml_to_latex(e_el) for e_el in mr.findall(f"{{{_OMML_NS}}}e")]
            rows_latex.append(" & ".join(cells))
        return "\\begin{matrix} " + " \\\\ ".join(rows_latex) + " \\end{matrix}"
    elif tag == "eqArr":
        eqs = [parse_omml_to_latex(e_el) for e_el in elem.findall(f"{{{_OMML_NS}}}e")]
        return "\\begin{aligned} " + " \\\\ ".join(eqs) + " \\end{aligned}"
    elif tag == "d":
        d_pr = elem.find(f"{{{_OMML_NS}}}dPr")
        beg = "("
        end = ")"
        if d_pr is not None:
            beg_el = d_pr.find(f"{{{_OMML_NS}}}begChr")
            if beg_el is not None:
                beg = _get_omml_attr_val(beg_el, beg)
            end_el = d_pr.find(f"{{{_OMML_NS}}}endChr")
            if end_el is not None:
                end = _get_omml_attr_val(end_el, end)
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
                val = _get_omml_attr_val(chr_el, "")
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
    if n <= 0:
        return str(n)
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
    if count <= 0:
        return str(count)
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
        self._num_overrides: dict[int, dict[int, dict]] = {}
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
                start_el = lvl.find(f"{{{_W_NS}}}start")
                fmt = fmt_el.get(f"{{{_W_NS}}}val", "") if fmt_el is not None else ""
                txt = txt_el.get(f"{{{_W_NS}}}val", "") if txt_el is not None else ""
                try:
                    start_val = int(start_el.get(f"{{{_W_NS}}}val", "1")) if start_el is not None else 1
                except ValueError:
                    start_val = 1
                self._abs_num_cache[abs_id][ilvl_val] = {
                    "numFmt": fmt,
                    "lvlText": txt,
                    "start": start_val,
                }
        self._abs_num_cache["__numid_map__"] = {}
        for num_el in root.findall(f"{{{_W_NS}}}num"):
            num_id_val = num_el.get(f"{{{_W_NS}}}numId")
            abs_ref = num_el.find(f"{{{_W_NS}}}abstractNumId")
            if num_id_val and abs_ref is not None:
                abs_ref_val = abs_ref.get(f"{{{_W_NS}}}val")
                if abs_ref_val is not None:
                    nid = int(num_id_val)
                    self._abs_num_cache["__numid_map__"][nid] = int(abs_ref_val)
                    for ov_el in num_el.findall(f"{{{_W_NS}}}lvlOverride"):
                        ov_ilvl = int(ov_el.get(f"{{{_W_NS}}}ilvl", 0))
                        ov_data: dict = {}
                        so_el = ov_el.find(f"{{{_W_NS}}}startOverride")
                        if so_el is not None:
                            try:
                                ov_data["start"] = int(so_el.get(f"{{{_W_NS}}}val", "1"))
                            except ValueError:
                                pass
                        lvl_ov = ov_el.find(f"{{{_W_NS}}}lvl")
                        if lvl_ov is not None:
                            fmt_el = lvl_ov.find(f"{{{_W_NS}}}numFmt")
                            txt_el = lvl_ov.find(f"{{{_W_NS}}}lvlText")
                            start_el = lvl_ov.find(f"{{{_W_NS}}}start")
                            if fmt_el is not None:
                                ov_data["numFmt"] = fmt_el.get(f"{{{_W_NS}}}val", "")
                            if txt_el is not None:
                                ov_data["lvlText"] = txt_el.get(f"{{{_W_NS}}}val", "")
                            if start_el is not None and "start" not in ov_data:
                                try:
                                    ov_data["start"] = int(start_el.get(f"{{{_W_NS}}}val", "1"))
                                except ValueError:
                                    pass
                        if ov_data:
                            self._num_overrides.setdefault(nid, {})[ov_ilvl] = ov_data

    def _get_lvl_info(self, nid: int, ilv: int) -> dict:
        self._build_abs_num_cache()
        nmap = self._abs_num_cache.get("__numid_map__", {})
        aid = nmap.get(nid)
        base = dict(self._abs_num_cache.get(aid, {}).get(ilv, {})) if aid is not None else {}
        ov = self._num_overrides.get(nid, {}).get(ilv)
        if ov:
            base.update(ov)
        return base

    def _resolve_bullet_char(self, num_id: int, ilvl: int) -> str | None:
        lvl_data = self._get_lvl_info(num_id, ilvl)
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
        return self._get_lvl_info(nid, ilv).get("numFmt", "decimal") or "decimal"

    def _get_lvl_start(self, nid: int, ilv: int) -> int:
        try:
            return int(self._get_lvl_info(nid, ilv).get("start", 1))
        except (TypeError, ValueError):
            return 1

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

        if num_id not in self.num_counters:
            if self.resolve_xml:
                self.num_counters[num_id] = [self._get_lvl_start(num_id, i) - 1 for i in range(9)]
            else:
                self.num_counters[num_id] = [0] * 9

        self.num_counters[num_id][ilvl] += 1
        for i in range(ilvl + 1, 9):
            self.num_counters[num_id][i] = (
                self._get_lvl_start(num_id, i) - 1 if self.resolve_xml else 0
            )

        if self.resolve_xml:
            lvl_info = self._get_lvl_info(num_id, ilvl)
            lvl_text = lvl_info.get("lvlText", "")
            if lvl_text and re.search(r"%[1-9]", lvl_text):
                def _sub_placeholder(m: re.Match) -> str:
                    lvl_idx = int(m.group(1)) - 1
                    val = self.num_counters[num_id][lvl_idx] if 0 <= lvl_idx < 9 else 1
                    if val <= 0:
                        val = max(1, self._get_lvl_start(num_id, lvl_idx))
                    fmt_k = self._get_num_fmt_local(num_id, lvl_idx)
                    return _format_by_fmt(val, fmt_k)

                formatted = re.sub(r"%([1-9])", _sub_placeholder, lvl_text).strip()
                if formatted:
                    return formatted + " "

        num_fmt_cur = self._get_num_fmt_local(num_id, ilvl) if self.resolve_xml else "decimal"
        cnt = self.num_counters[num_id][ilvl]
        label = _format_by_fmt(cnt, num_fmt_cur) if self.resolve_xml else str(cnt)
        if ilvl == 0:
            return f"{label}. "
        elif ilvl == 1:
            if self.resolve_xml:
                parent_fmt = self._get_num_fmt_local(num_id, 0)
                parent_cnt = max(1, self.num_counters[num_id][0])
                parent_label = _format_by_fmt(parent_cnt, parent_fmt)
            else:
                parent_label = str(self.num_counters[num_id][0])
            return f"{parent_label}.{label}. "
        return f"{label}. "


def _resolve_sym_char(sym_el) -> str:
    font = ""
    char_code = ""
    for k, v in sym_el.attrib.items():
        if k.endswith("font") or k == "font":
            font = str(v).strip()
        elif k.endswith("char") or k == "char":
            char_code = str(v).strip().upper()
    if (font, char_code) in _SYMBOL_FONT_MAP:
        return _SYMBOL_FONT_MAP[(font, char_code)]
    if char_code:
        try:
            cp = int(char_code, 16)
            if 0x20 <= cp <= 0x2FFF or 0xE000 <= cp <= 0xF8FF:
                if cp in (0xF0FC, 0xF0FE):
                    return "✓"
                if cp == 0xF0B7:
                    return "•"
                if cp == 0xF0A7:
                    return "▪"
                if cp < 0xE000:
                    return chr(cp)
        except ValueError:
            pass
    return ""


def get_element_rich_text(element, p_obj=None, numbering_resolver: DocxNumberingResolver | None = None) -> str:
    """Extract paragraph/element text preserving numbering prefixes, <w:br>, <w:tab>, <w:sym>, vertAlign, textboxes, and OMML formulas (skipping <w:del>)."""
    parts: list[str] = []
    if p_obj is not None and numbering_resolver is not None:
        pref = numbering_resolver.get_paragraph_prefix(p_obj)
        if pref:
            parts.append(pref)

    def _get_run_vert_align(r_node) -> str:
        r_pr = r_node.find(f"{{{_W_NS}}}rPr")
        if r_pr is None:
            return ""
        va = r_pr.find(f"{{{_W_NS}}}vertAlign")
        if va is None:
            return ""
        return (va.get(f"{{{_W_NS}}}val") or va.get("val") or "").lower()

    def recurse(node):
        tag = node.tag.split("}")[-1]
        if tag in ("del", "delText", "moveFrom", "instrText"):
            return
        if tag == "Fallback" and node.tag.startswith(f"{{{_MC_NS}}}"):
            # Skip mc:Fallback when sibling mc:Choice exists so textboxes aren't duplicated
            parent = node.getparent() if hasattr(node, "getparent") else None
            if parent is not None and parent.find(f"{{{_MC_NS}}}Choice") is not None:
                return
        if tag == "r":
            vert_align = _get_run_vert_align(node)
            run_buf: list[str] = []
            for child in node:
                child_tag = child.tag.split("}")[-1]
                if child_tag in ("del", "delText", "instrText"):
                    continue
                elif child_tag == "t" and child.text:
                    run_buf.append(child.text)
                elif child_tag == "tab":
                    run_buf.append("\t")
                elif child_tag == "br":
                    run_buf.append("\n")
                elif child_tag == "sym":
                    sym_ch = _resolve_sym_char(child)
                    if sym_ch:
                        run_buf.append(sym_ch)
                elif child_tag in ("drawing", "pict"):
                    if child.find(f".//{{{_W_NS}}}txbxContent") is not None:
                        if run_buf:
                            _emit_run_buf(run_buf, vert_align)
                            run_buf.clear()
                        recurse(child)
            if run_buf:
                _emit_run_buf(run_buf, vert_align)
        elif tag == "txbxContent":
            if parts and not parts[-1].endswith("\n"):
                parts.append("\n")
            for child in node:
                recurse(child)
        elif tag in ("oMath", "oMathPara"):
            latex = parse_omml_to_latex(node)
            if latex:
                parts.append(f" $\\displaystyle {latex}$ ")
        elif tag == "br":
            parts.append("\n")
        elif tag == "tab":
            parts.append("\t")
        elif tag == "sym":
            sym_ch = _resolve_sym_char(node)
            if sym_ch:
                parts.append(sym_ch)
        elif tag == "p" and node != element:
            if parts and not parts[-1].endswith("\n"):
                parts.append("\n")
            for child in node:
                recurse(child)
        else:
            for child in node:
                recurse(child)

    def _emit_run_buf(buf: list[str], vert_align: str) -> None:
        txt = "".join(buf)
        if not txt:
            return
        if vert_align == "subscript" and txt.strip():
            parts.append(f"<sub>{txt}</sub>")
        elif vert_align == "superscript" and txt.strip():
            parts.append(f"<sup>{txt}</sup>")
        else:
            parts.append(txt)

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


def _iter_block_items(container_elem, doc):
    """Yield ('p', Paragraph) or ('tbl', Table) in exact XML document order, unwrapping w:sdt."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in container_elem:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            yield ("p", Paragraph(child, doc))
        elif tag == "tbl":
            yield ("tbl", Table(child, doc))
        elif tag == "sdt":
            sdt_content = child.find(f"{{{_W_NS}}}sdtContent")
            if sdt_content is not None:
                yield from _iter_block_items(sdt_content, doc)


def _parse_image_dimensions(blob: bytes) -> tuple[int, int] | None:
    """Parse (width, height) from PNG, JPEG, GIF, BMP, or WebP bytes without Pillow."""
    if not blob or len(blob) < 16:
        return None
    try:
        # PNG
        if blob[:8] == b"\x89PNG\r\n\x1a\n" and len(blob) >= 24:
            w, h = struct.unpack("!II", blob[16:24])
            return (w, h)
        # GIF
        if blob[:6] in (b"GIF87a", b"GIF89a") and len(blob) >= 10:
            w, h = struct.unpack("<HH", blob[6:10])
            return (w, h)
        # BMP
        if blob[:2] == b"BM" and len(blob) >= 26:
            w, h = struct.unpack("<ii", blob[18:26])
            return (abs(w), abs(h))
        # JPEG
        if blob[:2] == b"\xff\xd8":
            i = 2
            n = len(blob)
            while i + 4 < n:
                if blob[i] != 0xFF:
                    i += 1
                    continue
                marker = blob[i + 1]
                while marker == 0xFF and i + 2 < n:
                    i += 1
                    marker = blob[i + 1]
                if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
                    i += 2
                    continue
                if i + 4 > n:
                    break
                seg_len = struct.unpack("!H", blob[i + 2 : i + 4])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    if i + 9 <= n:
                        h, w = struct.unpack("!HH", blob[i + 5 : i + 9])
                        return (w, h)
                    break
                if seg_len < 2:
                    break
                i += 2 + seg_len
        # WebP
        if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP" and len(blob) >= 30:
            chunk = blob[12:16]
            if chunk == b"VP8X":
                w = 1 + int.from_bytes(blob[24:27], "little")
                h = 1 + int.from_bytes(blob[27:30], "little")
                return (w, h)
            elif chunk == b"VP8 " and len(blob) >= 30:
                w = struct.unpack("<H", blob[26:28])[0] & 0x3FFF
                h = struct.unpack("<H", blob[28:30])[0] & 0x3FFF
                return (w, h)
            elif chunk == b"VP8L" and len(blob) >= 25:
                bits = struct.unpack("<I", blob[21:25])[0]
                w = (bits & 0x3FFF) + 1
                h = ((bits >> 14) & 0x3FFF) + 1
                return (w, h)
    except Exception:
        return None
    return None


def extract_docx_rich_html(file_bytes: bytes) -> tuple[str, int]:
    """Parse a DOCX byte payload into rich text + HTML tables in exact document order."""
    import docx

    doc = docx.Document(io.BytesIO(file_bytes))
    resolver = DocxNumberingResolver(doc=doc, resolve_xml=True)
    full_text: list[str] = []

    for kind, obj in _iter_block_items(doc.element.body, doc):
        if kind == "p":
            p_text = get_element_rich_text(obj._p, obj, numbering_resolver=resolver)
            if p_text:
                full_text.append(p_text)
        elif kind == "tbl":
            html_lines = read_table_as_html(obj, numbering_resolver=resolver)
            if html_lines:
                full_text.extend(html_lines)
                full_text.append("")

    return "\n".join(full_text), len(full_text)


def extract_docx_for_ai(
    file_bytes: bytes,
    file_name: str,
    min_image_dim: int = 0,
) -> tuple[str, list[dict]]:
    """Extract text (headers, body in XML order, nested tables, footers, OMML math) and embedded images from DOCX."""
    import docx

    doc = docx.Document(io.BytesIO(file_bytes))
    resolver = DocxNumberingResolver(doc=doc, resolve_xml=True)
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
                for kind, obj in _iter_block_items(tc_el, doc):
                    if kind == "p":
                        p_txt = get_element_rich_text(obj._p, obj, numbering_resolver=resolver)
                        if p_txt:
                            cell_parts.append(p_txt)
                    elif kind == "tbl":
                        nested_lines = extract_table_lines(obj)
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
        for kind, obj in _iter_block_items(hf_obj._element, doc):
            if kind == "p":
                p_txt = get_element_rich_text(obj._p, obj, numbering_resolver=resolver)
                if p_txt:
                    hf_lines.append(p_txt)
            elif kind == "tbl":
                hf_lines.extend(extract_table_lines(obj))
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

    for kind, obj in _iter_block_items(doc.element.body, doc):
        if kind == "p":
            p_txt = get_element_rich_text(obj._p, obj, numbering_resolver=resolver)
            if p_txt:
                full_text.append(p_txt)
        elif kind == "tbl":
            full_text.extend(extract_table_lines(obj))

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
            if min_image_dim and min_image_dim > 0:
                dims = _parse_image_dimensions(blob)
                if dims is not None:
                    w, h = dims
                    if (w < min_image_dim and h < min_image_dim) or (w * h < (min_image_dim * min_image_dim) // 2):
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


def extract_docx_pages_text(file_bytes: bytes, file_name: str = "document.docx") -> list[dict]:
    """Extract DOCX rich text as a single-page record compatible with extract_pdf_pages_text()."""
    if not file_bytes:
        return []
    text, _ = extract_docx_for_ai(file_bytes, file_name)
    if not text.strip():
        return []
    return [{"file": file_name, "page": 1, "text": text}]
