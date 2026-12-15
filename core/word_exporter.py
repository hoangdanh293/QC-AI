import copy
import io
import logging
import re
from xml.sax.saxutils import escape as xml_escape

import docx
from docx.oxml.ns import qn
from docxtpl import DocxTemplate, RichText

logger = logging.getLogger(__name__)

_INLINE_TAG_RE = re.compile(r'<(/?)(red|b|strong|i|em|u|sub|sup)>', re.IGNORECASE)
_INVALID_XML_CHARS_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')
_SENTINEL_BLOCK_TOKEN = "LỖI_HỆ_THỐNG:"


def _strip_invalid_xml_chars(text: str) -> str:
    """Remove XML 1.0 illegal control characters while preserving tab/LF/CR."""
    return _INVALID_XML_CHARS_RE.sub("", str(text))
_SENTINEL_REPLACEMENT = "[Lỗi trích xuất - cần kiểm tra thủ công]"
_INACTIVE_HSNL_MARKERS = {"", "XOA_HANG", "XOA_DONG"}

_UNIT_RATIO_TOKENS = {
    "ml", "µl", "ul", "l", "mg", "g", "kg", "µg", "ug", "ng",
    "cfu", "iu", "ui", "mol", "mmol", "n", "m", "mm", "cm", "nm",
    "min", "phút", "giờ", "s", "h", "dm2", "m3",
    "methanol", "acetonitrile", "nước", "water", "ethanol",
    "buffer", "đệm", "acid", "hexane",
}


def _canonical_tag(tag_name):
    t = tag_name.lower()
    if t == "strong":
        return "b"
    if t == "em":
        return "i"
    return t


def _match_inline_tags(text):
    """Tokenize inline tags and pair valid open/close tags via a stack.

    Returns (tokens, pairs) where:
      - tokens: list of dicts {start, end, is_close, raw_tag, canon, matched}
      - pairs: list of (open_token, close_token) ordered by open_token.start
    Unmatched or malformed tags have matched=False and are emitted literally.
    """
    tokens = []
    for m in _INLINE_TAG_RE.finditer(text):
        tokens.append({
            "start": m.start(),
            "end": m.end(),
            "is_close": bool(m.group(1)),
            "raw_tag": m.group(2).lower(),
            "canon": _canonical_tag(m.group(2)),
            "matched": False,
        })

    open_stack = []
    pairs = []
    for idx, tok in enumerate(tokens):
        if not tok["is_close"]:
            open_stack.append(idx)
        else:
            match_pos = None
            for s_idx in range(len(open_stack) - 1, -1, -1):
                open_tok = tokens[open_stack[s_idx]]
                if open_tok["raw_tag"] == tok["raw_tag"] or open_tok["canon"] == tok["canon"]:
                    match_pos = s_idx
                    break
            if match_pos is not None:
                open_idx = open_stack[match_pos]
                del open_stack[match_pos:]
                tokens[open_idx]["matched"] = True
                tok["matched"] = True
                pairs.append((tokens[open_idx], tok))

    pairs.sort(key=lambda p: p[0]["start"])
    return tokens, pairs


def add_formatted_text(rt, text, italic=False, size=26):
    if not text:
        return
    text = str(text)
    tokens, _ = _match_inline_tags(text)
    if not any(tok["matched"] for tok in tokens):
        kwargs = {"font": "Times New Roman", "italic": italic}
        if size is not None:
            kwargs["size"] = size
        rt.add(text, **kwargs)
        return

    counts = {"red": 0, "b": 0, "i": 0, "u": 0}
    vert_stack = []

    def _emit_chunk(chunk):
        if not chunk:
            return
        kwargs = {
            "font": "Times New Roman",
            "italic": bool(italic or counts["i"] > 0),
        }
        if size is not None:
            kwargs["size"] = size
        if counts["b"] > 0:
            kwargs["bold"] = True
        if counts["u"] > 0:
            kwargs["underline"] = True
        if counts["red"] > 0:
            kwargs["color"] = "#D32F2F"
        if vert_stack:
            if vert_stack[-1] == "sub":
                kwargs["subscript"] = True
            elif vert_stack[-1] == "sup":
                kwargs["superscript"] = True
        rt.add(chunk, **kwargs)

    pos = 0
    for tok in tokens:
        if not tok["matched"]:
            continue
        if tok["start"] > pos:
            _emit_chunk(text[pos:tok["start"]])
        canon = tok["canon"]
        if not tok["is_close"]:
            if canon in counts:
                counts[canon] += 1
            elif canon in ("sub", "sup"):
                vert_stack.append(canon)
        else:
            if canon in counts:
                counts[canon] = max(0, counts[canon] - 1)
            elif canon in ("sub", "sup"):
                for v_idx in range(len(vert_stack) - 1, -1, -1):
                    if vert_stack[v_idx] == canon:
                        vert_stack.pop(v_idx)
                        break
        pos = tok["end"]

    if pos < len(text):
        _emit_chunk(text[pos:])


def smart_format_hskn_text(text):
    """
    Bộ phân tích ngữ nghĩa và phân cấp thông minh chuyên biệt cho Hồ Sơ Kiểm Nghiệm (HSKN).
    """
    if not text or str(text).strip() in ["XOA_HANG", "XOA_DONG", "GR_XOA", "DT_XOA", ""]:
        return text

    t_raw = str(text).replace("\r\n", "\n").replace("\\n", "\n")
    lines = t_raw.split("\n")

    PARENT_LIST_HEADERS = [
        r'^(Điều kiện sắc ký|Chromatographic conditions)\s*:?',
        r'^(Tính thích hợp của hệ thống|Tính thích hợp hệ thống|Độ thích hợp hệ thống|Tính phù hợp của hệ thống|Độ phù hợp của hệ thống|System suitability)(\s*[\(\[].*?[\)\]])?\s*:?',
        r'^(Tính toán % tạp|Tính toán hàm lượng phần trăm|Tính toán hàm lượng|Cách tính hàm lượng phần trăm|Cách tính hàm lượng|Cách tính|Calculation)\s*:?',
        r'^(Giới hạn|Yêu cầu giới hạn|Limits|Acceptance criteria)\s*:?',
        r'^(Giới hạn nhiễm khuẩn|Yêu cầu nhiễm khuẩn|Microbial limits)\s*:?',
    ]

    NON_BULLET_PREFIXES = [
        r'^(Thành phần pha động|Pha động|Mobile phase)\s*:',
        r'^(Dung môi pha mẫu|Dung môi|Solvent|Diluent)(\s*[\(\[].*?[\)\]])?\s*:',
        r'^(Dung dịch [A-Z0-9]+)\s*:',
        r'^(Chuẩn bị mẫu|Chuẩn bị dung dịch|Sample preparation)\s*:?',
        r'^(Dung dịch thử)(\s*[\(\[].*?[\)\]])?\s*:',
        r'^(Dung dịch đối chiếu|Dung dịch chuẩn|Dung dịch chuẩn đối chiếu)(\s*[\(\[].*?[\)\]])?\s*:',
        r'^(Mẫu thử|Mẫu chuẩn|Thuốc thử|Chất chỉ thị)\s*:',
        r'^(Phương pháp|Tiến hành|Cách tiến hành|Procedure)\s*:',
        r'^(Định danh tạp chất|Nhận diện tạp chất|Nhận dạng tạp chất|Identification of impurities)\s*:',
        r'^(Thời gian lưu tương đối|Relative retention time)(\s*[\(\[].*?[\)\]])?\s*:',
        r'^(Đánh giá kết quả|Evaluation)\s*:',
        r'^(Yêu cầu kỹ thuật|Yêu cầu)\s*:',
    ]

    formatted_lines = []
    in_list_mode = False

    for line in lines:
        raw = line.strip()
        if not raw:
            formatted_lines.append('')
            continue

        # Strip leading markdown bold ** and list markers before prefix matching
        raw_no_leading_md = re.sub(r'^\*\*+', '', raw).strip()
        clean_raw = re.sub(r'^[✓\-\*\•\+\s]+', '', raw_no_leading_md).strip()
        clean_match = re.sub(r'</?(?:b|strong)>', '', clean_raw.replace('**', ''), flags=re.IGNORECASE).strip()

        if 'Đúng' in raw and 'Không đúng' in raw and '☐' in raw:
            clean_cb = re.sub(r'^[✓\-\*\•\+\s]+', '', raw).strip()
            formatted_lines.append(f'          {clean_cb}')
            continue

        if re.match(r'^(Lưu ý|Chú ý|Ghi chú|Note|Warning)\s*:', clean_match, re.IGNORECASE):
            content = re.sub(r'^(Lưu ý|Chú ý|Ghi chú|Note|Warning)\s*:\s*', '', clean_match, flags=re.IGNORECASE).strip()
            formatted_lines.append(f'<red><b>Lưu ý:</b> {content}</red>')
            continue

        if re.match(r'^Kết quả\s*:?', clean_match, re.IGNORECASE):
            formatted_lines.append('<b>Kết quả</b>')
            in_list_mode = False
            continue

        if re.match(r'^(Theo chuyên luận|Theo DĐVN|Theo USP|Theo BP|Theo EP|Theo tiêu chuẩn|A\.\s*Điều kiện|B\.\s*Nội dung)', clean_match, re.IGNORECASE):
            formatted_lines.append(f'<b>{clean_match}</b>')
            in_list_mode = False
            continue

        is_parent_header = False
        for ph_pat in PARENT_LIST_HEADERS:
            m = re.match(ph_pat, clean_match, re.IGNORECASE)
            if m:
                is_parent_header = True
                in_list_mode = True
                clean_title = clean_match
                if not clean_title.endswith(':'):
                    clean_title += ':'
                formatted_lines.append(f'<b>{clean_title}</b>')
                break
        if is_parent_header:
            continue

        is_non_bullet = False
        for nb_pat in NON_BULLET_PREFIXES:
            m = re.match(nb_pat, clean_match, re.IGNORECASE)
            if m:
                is_non_bullet = True
                in_list_mode = False
                prefix = m.group(0).strip()
                body = clean_match[len(prefix):].strip()
                if body:
                    formatted_lines.append(f'<b>{prefix}</b> {body}')
                else:
                    formatted_lines.append(f'<b>{prefix}</b>')
                break
        if is_non_bullet:
            continue

        if in_list_mode:
            clean_item = clean_raw.replace('**', '').replace('<b>', '').replace('</b>', '').strip()
            formatted_lines.append(f'✓  {clean_item}')
            continue

        # Normal line: convert any **bold** markdown spans cleanly to <b>...</b> and strip stray **
        clean_normal = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', clean_raw).replace('**', '')
        formatted_lines.append(clean_normal)

    t = '\n'.join(formatted_lines)

    chem_subscripts = {
        r'\bC6H6N2O\b': 'C<sub>6</sub>H<sub>6</sub>N<sub>2</sub>O',
        r'\bH2SO4\b': 'H<sub>2</sub>SO<sub>4</sub>',
        r'\bK2Cr2O7\b': 'K<sub>2</sub>Cr<sub>2</sub>O<sub>7</sub>',
        r'\bNa2S2O3\b': 'Na<sub>2</sub>S<sub>2</sub>O<sub>3</sub>',
        r'\bKH2PO4\b': 'KH<sub>2</sub>PO<sub>4</sub>',
        r'\bK2HPO4\b': 'K<sub>2</sub>HPO<sub>4</sub>',
        r'\bH3PO4\b': 'H<sub>3</sub>PO<sub>4</sub>',
        r'\bNa2CO3\b': 'Na<sub>2</sub>CO<sub>3</sub>',
        r'\bNaHCO3\b': 'NaHCO<sub>3</sub>',
        r'\bBaCl2\b': 'BaCl<sub>2</sub>',
        r'\bAgNO3\b': 'AgNO<sub>3</sub>',
        r'\bH2O\b': 'H<sub>2</sub>O',
        r'\bCO2\b': 'CO<sub>2</sub>',
        r'\bNH4OH\b': 'NH<sub>4</sub>OH',
        r'\bCH3COOH\b': 'CH<sub>3</sub>COOH',
        r'\bCH3OH\b': 'CH<sub>3</sub>OH',
        r'\bC2H5OH\b': 'C<sub>2</sub>H<sub>5</sub>OH',
    }
    for pat, rep in chem_subscripts.items():
        t = re.sub(pat, rep, t)

    var_subscripts = {
        r'\bM_b\b': 'M<sub>b</sub>',
        r'\bM_bi\b': 'M<sub>bi</sub>',
        r'\bM_cp\b': 'M<sub>cp</sub>',
        r'\bM_ss\b': 'M<sub>ss</sub>',
        r'\bM_sn\b': 'M<sub>sn</sub>',
        r'\bM_T\b': 'M<sub>T</sub>',
        r'\bM_S\b': 'M<sub>S</sub>',
        r'\bR_s\b': 'R<sub>s</sub>',
        r'\bR_u\b': 'R<sub>u</sub>',
        r'\bR_T\b': 'R<sub>T</sub>',
        r'\bR_S\b': 'R<sub>S</sub>',
        r'\bV_T\b': 'V<sub>T</sub>',
        r'\bV_S\b': 'V<sub>S</sub>',
        r'\bHL_s\b': 'HL<sub>s</sub>',
        r'\bHL_S\b': 'HL<sub>S</sub>',
        r'\bH_ẩm\b': 'H<sub>ẩm</sub>',
        r'\bHẩm\b': 'H<sub>ẩm</sub>',
        r'\bA_245\b': 'A<sub>245</sub>',
        r'\bA_262\b': 'A<sub>262</sub>',
        r'\bA_254\b': 'A<sub>254</sub>',
        r'\bA245\b': 'A<sub>245</sub>',
        r'\bA262\b': 'A<sub>262</sub>',
        r'\bA254\b': 'A<sub>254</sub>',
    }
    for pat, rep in var_subscripts.items():
        t = re.sub(pat, rep, t)

    # Boundary-safe unit normalizations (digits, whitespace, parentheses, or start of line)
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=\()|(?<=^))cm-1\b', 'cm<sup>-1</sup>', t)
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=\()|(?<=^))(?:ug/ml|µg/ml|ug/mL)\b', 'µg/mL', t, flags=re.IGNORECASE)
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=\()|(?<=^))(?:ul|µl)\b', 'µL', t)
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=\()|(?<=^))(?:oC|°C)\b', '°C', t)
    t = re.sub(r'<=\s*', '≤ ', t)
    t = re.sub(r'>=\s*', '≥ ', t)
    t = re.sub(r'~=\s*', '≈ ', t)

    return t


def _is_unit_or_ratio_slash(line, split_start, split_end):
    """Return True if the whitespace-padded slash at [split_start:split_end] is a unit or solvent ratio."""
    before_plain = _INLINE_TAG_RE.sub('', line[:split_start]).strip()
    after_plain = _INLINE_TAG_RE.sub('', line[split_end:]).strip()
    m_prev = re.search(r'([A-Za-zÀ-ỹµμ0-9_]+)$', before_plain)
    m_next = re.match(r'^([A-Za-zÀ-ỹµμ0-9_]+)', after_plain)
    if not m_prev or not m_next:
        return False
    prev_raw = m_prev.group(1)
    next_raw = m_next.group(1)
    prev_low = prev_raw.lower()
    next_low = next_raw.lower()

    if prev_low not in _UNIT_RATIO_TOKENS or next_low not in _UNIT_RATIO_TOKENS:
        return False

    if prev_low in {"nước", "phút", "giờ"} and next_raw[:1].isupper():
        return False
    if prev_low == "nước" and next_low == "water":
        return False
    return True


def _find_bilingual_split(line, tokens):
    """Find the first valid bilingual ' / ' separator outside tags and unit/ratio expressions."""
    for m in re.finditer(r'\s+/\s+', line):
        s, e = m.start(), m.end()
        inside_tag = any(tok["start"] < e and tok["end"] > s for tok in tokens)
        if inside_tag:
            continue
        if _is_unit_or_ratio_slash(line, s, e):
            continue
        return s, e
    return None


def convert_to_bilingual_richtext(text, size=26):
    rt = RichText()
    normalized_text = str(text).replace("\\n", "\n").replace("\uf0fc", "✓")
    lines = normalized_text.split("\n")
    for i, line in enumerate(lines):
        if i > 0:
            rt.add("\n")

        tokens, pairs = _match_inline_tags(line)
        split_pos = _find_bilingual_split(line, tokens)
        if split_pos is not None:
            s, e = split_pos
            raw_vi = line[:s].strip()
            raw_en = line[e:].strip()

            spanning_tags = [
                open_tok["raw_tag"]
                for open_tok, close_tok in pairs
                if open_tok["end"] <= s and close_tok["start"] >= e
            ]
            vi = raw_vi + "".join(f"</{t}>" for t in reversed(spanning_tags))
            en = "".join(f"<{t}>" for t in spanning_tags) + raw_en

            add_formatted_text(rt, vi, italic=False, size=size)
            nl_kwargs = {"font": "Times New Roman"}
            if size is not None:
                nl_kwargs["size"] = size
            rt.add("\n", **nl_kwargs)
            add_formatted_text(rt, en, italic=True, size=size)
        else:
            add_formatted_text(rt, line, italic=False, size=size)
    return rt


def _prune_empty_tables(root_el, ns_w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'):
    """Remove <w:tbl> elements with 0 <w:tr> rows, preserving ECMA-376 <w:p> inside parent <w:tc>."""
    tbl_tag = f'{{{ns_w}}}tbl'
    tr_tag = f'{{{ns_w}}}tr'
    tc_tag = f'{{{ns_w}}}tc'
    p_tag = f'{{{ns_w}}}p'

    for tbl in reversed(list(root_el.findall(f'.//{tbl_tag}'))):
        if len(tbl.findall(tr_tag)) == 0:
            parent = tbl.getparent()
            if parent is not None:
                if parent.tag == tc_tag and len(parent.findall(p_tag)) == 0:
                    parent.append(docx.oxml.OxmlElement('w:p'))
                parent.remove(tbl)


def _apply_hplc_compat_mapping(data: dict) -> None:
    """
    Populate disjoint dl_* / tc1_* / tc2_* / tc3_* HPLC keys from legacy shared keys
    when missing, while letting explicit section-specific values take precedence.
    Also mirrors back to legacy keys if a template uses legacy variable names.
    """
    cond_keys = (
        "cot", "detector", "toc_do_dong", "nhiet_do_cot",
        "nhiet_do_buong_tiem", "the_tich_tiem", "thoi_gian_chay",
    )

    # Định lượng HPLC (dl_*)
    for ck in cond_keys:
        if f"dl_{ck}" not in data and ck in data:
            data[f"dl_{ck}"] = data[ck]
    if "dl_hplc_a" not in data and "dinh_luong_hplc_a" in data:
        data["dl_hplc_a"] = data["dinh_luong_hplc_a"]
    if "dl_hplc_b" not in data and "dinh_luong_hplc_b" in data:
        data["dl_hplc_b"] = data["dinh_luong_hplc_b"]
    if "dl_bang_gradient" not in data and "bang_gradient" in data:
        data["dl_bang_gradient"] = data["bang_gradient"]
    for i in range(1, 16):
        for gk in ("gr_tg", "gr_a", "gr_b"):
            leg = f"{gk}_{i}"
            new_k = f"dl_{leg}"
            if new_k not in data and leg in data:
                data[new_k] = data[leg]

    # Tạp chất HPLC 1..3 (tc1_*, tc2_*, tc3_*)
    for n in (1, 2, 3):
        pfx = f"tc{n}_"
        for ck in cond_keys:
            new_k = f"{pfx}{ck}"
            if new_k not in data:
                if f"{ck}_{n}" in data:
                    data[new_k] = data[f"{ck}_{n}"]
                elif ck in data:
                    data[new_k] = data[ck]

        if f"{pfx}a" not in data and f"tap_chat_{n}_a" in data:
            data[f"{pfx}a"] = data[f"tap_chat_{n}_a"]
        if f"{pfx}b" not in data and f"tap_chat_{n}_b" in data:
            data[f"{pfx}b"] = data[f"tap_chat_{n}_b"]
        if f"tap_chat_{n}_gh" not in data and f"{pfx}gh" in data:
            data[f"tap_chat_{n}_gh"] = data[f"{pfx}gh"]
        if f"{pfx}gh" not in data and f"tap_chat_{n}_gh" in data:
            data[f"{pfx}gh"] = data[f"tap_chat_{n}_gh"]

        if f"{pfx}bang_gradient" not in data and "bang_gradient" in data:
            data[f"{pfx}bang_gradient"] = data["bang_gradient"]
        for i in range(1, 16):
            for gk in ("gr_tg", "gr_a", "gr_b"):
                leg = f"{gk}_{i}"
                new_k = f"{pfx}{leg}"
                if new_k not in data and leg in data:
                    data[new_k] = data[leg]

    # Reverse mirror so older templates still render if caller passes new dl_* / tc1_* keys
    for ck in cond_keys:
        if ck not in data and f"dl_{ck}" in data:
            data[ck] = data[f"dl_{ck}"]
    if "dinh_luong_hplc_a" not in data and "dl_hplc_a" in data:
        data["dinh_luong_hplc_a"] = data["dl_hplc_a"]
    if "dinh_luong_hplc_b" not in data and "dl_hplc_b" in data:
        data["dinh_luong_hplc_b"] = data["dl_hplc_b"]
    if "bang_gradient" not in data and "dl_bang_gradient" in data:
        data["bang_gradient"] = data["dl_bang_gradient"]
    for i in range(1, 16):
        for gk in ("gr_tg", "gr_a", "gr_b"):
            leg = f"{gk}_{i}"
            if leg not in data and f"dl_{leg}" in data:
                data[leg] = data[f"dl_{leg}"]
    for n in (1, 2, 3):
        if f"tap_chat_{n}_a" not in data and f"tc{n}_a" in data:
            data[f"tap_chat_{n}_a"] = data[f"tc{n}_a"]
        if f"tap_chat_{n}_b" not in data and f"tc{n}_b" in data:
            data[f"tap_chat_{n}_b"] = data[f"tc{n}_b"]


def _sanitize_sentinel_leaks(data: dict) -> list[str]:
    """Block 'LỖI_HỆ_THỐNG:' sentinel strings from entering the rendered Word document."""
    blocked_fields: list[str] = []
    for k, v in list(data.items()):
        if isinstance(v, str) and _SENTINEL_BLOCK_TOKEN in v:
            logger.error("Blocked sentinel '%s' in Word export field '%s': %s", _SENTINEL_BLOCK_TOKEN, k, v)
            blocked_fields.append(k)
            data[k] = _SENTINEL_REPLACEMENT
    return blocked_fields


def _compute_max_active_hsnl_index(data: dict) -> int:
    max_idx = 0
    for key, val in data.items():
        m = re.fullmatch(r"hsnl_(?:ct|yc|pp|gh)_(\d+)", str(key))
        if not m:
            continue
        idx = int(m.group(1))
        s_val = str(val or "").strip()
        if s_val and s_val.upper() not in _INACTIVE_HSNL_MARKERS:
            if idx > max_idx:
                max_idx = idx
    return max_idx


def _rewrite_hsnl_placeholders_in_tr(tr_el, target_idx: int, ns_w: str) -> None:
    """Rewrite all hsnl_(ct|gh|pp|yc)_29 placeholders inside a cloned <w:tr> to _<target_idx>."""
    p_tag = f"{{{ns_w}}}p"
    r_tag = f"{{{ns_w}}}r"
    t_tag = f"{{{ns_w}}}t"
    pat = re.compile(r"hsnl_(ct|gh|pp|yc)_29\b")

    for p_el in tr_el.findall(f".//{p_tag}"):
        changed_run = False
        for r_el in p_el.findall(r_tag):
            for t_el in r_el.findall(t_tag):
                if t_el.text and pat.search(t_el.text):
                    t_el.text = pat.sub(rf"hsnl_\1_{target_idx}", t_el.text)
                    changed_run = True
        if not changed_run:
            full = "".join(t.text or "" for t in p_el.findall(f".//{t_tag}"))
            if pat.search(full):
                runs = p_el.findall(r_tag)
                if runs:
                    t0 = runs[0].find(t_tag)
                    if t0 is not None:
                        t0.text = pat.sub(rf"hsnl_\1_{target_idx}", full)
                    for rr in runs[1:]:
                        for tt in rr.findall(t_tag):
                            tt.text = ""


def _clone_hsnl_rows_above_29(doc: DocxTemplate, data: dict) -> None:
    """
    If any active HSNL slot has index > 29, dynamically locate the row containing
    hsnl_*_29 placeholders and clone it for slots 30..max_idx before rendering.
    No-ops safely on templates without hsnl_*_29 (e.g. Template_Form_TCNL.docx).
    """
    max_idx = _compute_max_active_hsnl_index(data)
    if max_idx <= 29:
        return

    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    tr_tag = f"{{{ns_w}}}tr"
    t_tag = f"{{{ns_w}}}t"
    pat_29 = re.compile(r"\{\{\s*hsnl_(?:ct|gh|pp|yc)_29\s*\}\}")

    body = doc.docx.element.body
    row_29 = None
    for tr_el in body.findall(f".//{tr_tag}"):
        tr_text = "".join(t.text or "" for t in tr_el.findall(f".//{t_tag}"))
        if pat_29.search(tr_text):
            row_29 = tr_el
            break

    if row_29 is None:
        return

    parent_tbl = row_29.getparent()
    if parent_tbl is None:
        return

    insert_pos = list(parent_tbl).index(row_29) + 1
    for n in range(30, max_idx + 1):
        cloned_tr = copy.deepcopy(row_29)
        _rewrite_hsnl_placeholders_in_tr(cloned_tr, n, ns_w)
        parent_tbl.insert(insert_pos, cloned_tr)
        insert_pos += 1
        for field in ("ct", "gh", "pp", "yc"):
            data.setdefault(f"hsnl_{field}_{n}", "")


_JINJA_VAR_RE = re.compile(r"\{\{\s*(?:r\s+)?([A-Za-z_][A-Za-z0-9_]*)\b[^}]*\}\}")


def _iter_hf_elements(doc_obj):
    """Yield unique (section_idx, hf_kind, hf_el) for active headers/footers in all sections."""
    seen_ids = set()
    for sec_idx, section in enumerate(doc_obj.sections):
        candidates = (
            ("header", section.header),
            ("footer", section.footer),
            ("first_page_header", section.first_page_header),
            ("first_page_footer", section.first_page_footer),
            ("even_page_header", section.even_page_header),
            ("even_page_footer", section.even_page_footer),
        )
        for hf_kind, hf_obj in candidates:
            if hf_obj is None or getattr(hf_obj, "is_linked_to_previous", False):
                continue
            hf_el = hf_obj._element
            if hf_el is None or id(hf_el) in seen_ids:
                continue
            seen_ids.add(id(hf_el))
            yield sec_idx, hf_kind, hf_el


def _iter_hf_paragraphs(doc_obj, ns_w: str):
    """Yield (section_idx, hf_kind, p_idx, p_el) for all paragraphs in headers/footers."""
    p_tag = f"{{{ns_w}}}p"
    for sec_idx, hf_kind, hf_el in _iter_hf_elements(doc_obj):
        for p_idx, p_el in enumerate(hf_el.findall(f".//{p_tag}")):
            yield sec_idx, hf_kind, p_idx, p_el


def _collect_hf_placeholder_vars(doc_obj, ns_w: str) -> set:
    """Return set of Jinja2 variable names appearing inside Header/Footer paragraphs."""
    t_tag = f"{{{ns_w}}}t"
    hf_vars = set()
    for _, _, _, p_el in _iter_hf_paragraphs(doc_obj, ns_w):
        full_txt = "".join(t.text or "" for t in p_el.findall(f".//{t_tag}"))
        if "{{" in full_txt:
            hf_vars.update(_JINJA_VAR_RE.findall(full_txt))
    return hf_vars


def _extract_r_style(r_el, ns_w: str):
    rpr_tag = f"{{{ns_w}}}rPr"
    sz_tag = f"{{{ns_w}}}sz"
    szcs_tag = f"{{{ns_w}}}szCs"
    w_tag = f"{{{ns_w}}}w"
    val_attr = f"{{{ns_w}}}val"

    rpr = r_el.find(rpr_tag)
    orig_sz = None
    orig_szcs = None
    orig_w = None
    if rpr is not None:
        sz_el = rpr.find(sz_tag)
        if sz_el is not None:
            orig_sz = sz_el.get(val_attr)
        szcs_el = rpr.find(szcs_tag)
        if szcs_el is not None:
            orig_szcs = szcs_el.get(val_attr)
        w_el = rpr.find(w_tag)
        if w_el is not None:
            orig_w = w_el.get(val_attr)
    return orig_sz, orig_szcs, orig_w


def _apply_r_style(r_el, style_tuple, ns_w: str) -> None:
    orig_sz, orig_szcs, orig_w = style_tuple
    rpr_tag = f"{{{ns_w}}}rPr"
    sz_tag = f"{{{ns_w}}}sz"
    szcs_tag = f"{{{ns_w}}}szCs"
    w_tag = f"{{{ns_w}}}w"
    val_attr = f"{{{ns_w}}}val"

    rpr = r_el.find(rpr_tag)
    if rpr is None:
        if orig_sz is None and orig_szcs is None and orig_w is None:
            return
        rpr = docx.oxml.OxmlElement("w:rPr")
        r_el.insert(0, rpr)

    sz_el = rpr.find(sz_tag)
    if orig_sz is not None:
        if sz_el is None:
            sz_el = docx.oxml.OxmlElement("w:sz")
            rpr.append(sz_el)
        sz_el.set(val_attr, orig_sz)
    elif sz_el is not None:
        rpr.remove(sz_el)

    szcs_el = rpr.find(szcs_tag)
    if orig_szcs is not None:
        if szcs_el is None:
            szcs_el = docx.oxml.OxmlElement("w:szCs")
            rpr.append(szcs_el)
        szcs_el.set(val_attr, orig_szcs)
    elif orig_sz is None and szcs_el is not None:
        rpr.remove(szcs_el)

    w_el = rpr.find(w_tag)
    if orig_w is not None:
        if w_el is None:
            w_el = docx.oxml.OxmlElement("w:w")
            rpr.append(w_el)
        w_el.set(val_attr, orig_w)
    elif w_el is not None:
        rpr.remove(w_el)


def _snapshot_hf_placeholder_styles(doc_obj, ns_w: str) -> dict:
    """Capture original (w:sz, w:szCs, w:w) of header/footer paragraphs containing Jinja2 tags."""
    r_tag = f"{{{ns_w}}}r"
    t_tag = f"{{{ns_w}}}t"

    snapshots = {}
    for sec_idx, hf_kind, p_idx, p_el in _iter_hf_paragraphs(doc_obj, ns_w):
        full_txt = "".join(t.text or "" for t in p_el.findall(f".//{t_tag}"))
        if "{{" not in full_txt:
            continue
        all_runs = p_el.findall(f".//{r_tag}")
        target_r = None
        for r_el in all_runs:
            rt_txt = "".join(t.text or "" for t in r_el.findall(f".//{t_tag}"))
            if "{{" in rt_txt or "}}" in rt_txt:
                target_r = r_el
                break
        if target_r is None and all_runs:
            target_r = all_runs[0]
        if target_r is None:
            continue
        default_style = _extract_r_style(target_r, ns_w)
        orig_sz_set = {
            _extract_r_style(r_el, ns_w)[0]
            for r_el in all_runs
            if _extract_r_style(r_el, ns_w)[0] is not None
        }
        snapshots[(sec_idx, hf_kind, p_idx)] = (default_style, orig_sz_set)
    return snapshots


def _restore_hf_placeholder_styles(doc_obj, snapshots: dict, ns_w: str) -> None:
    """Restore pre-render (w:sz, w:szCs, w:w) on header/footer runs (including nested <w:r>)."""
    if not snapshots:
        return
    r_tag = f"{{{ns_w}}}r"

    for sec_idx, hf_kind, p_idx, p_el in _iter_hf_paragraphs(doc_obj, ns_w):
        key = (sec_idx, hf_kind, p_idx)
        if key not in snapshots:
            continue
        default_style, orig_sz_set = snapshots[key]
        for r_el in p_el.findall(f".//{r_tag}"):
            parent_r = None
            cur = r_el.getparent()
            while cur is not None and cur is not p_el:
                if cur.tag == r_tag:
                    parent_r = cur
                    break
                cur = cur.getparent()

            if parent_r is not None:
                # Nested <w:r> injected inside <w:t> by docxtpl RichText: inherit outer run style
                parent_style = _extract_r_style(parent_r, ns_w)
                target_style = parent_style if any(parent_style) else default_style
                _apply_r_style(r_el, target_style, ns_w)
            else:
                cur_sz = _extract_r_style(r_el, ns_w)[0]
                if len(orig_sz_set) > 1 and cur_sz in orig_sz_set:
                    continue
                _apply_r_style(r_el, default_style, ns_w)


def _strip_theme_font_attrs(rFonts) -> None:
    """Remove w:asciiTheme, w:hAnsiTheme, w:csTheme, w:eastAsiaTheme (and case variants)."""
    for attr_key in list(rFonts.attrib.keys()):
        if attr_key.split("}")[-1].lower().endswith("theme"):
            del rFonts.attrib[attr_key]


def node_4_generate_word(json_data, template_file, admin_data, bilingual=False):
    # Deep-copy để không mutate dict gốc của caller
    data = copy.deepcopy(json_data)
    data.update(admin_data)

    # Map tương thích ngược HPLC (dl_*, tc1_*, tc2_*, tc3_* <-> biến cũ)
    _apply_hplc_compat_mapping(data)

    # Chặn sentinel LỖI_HỆ_THỐNG: không để lọt vào file Word
    blocked_fields = _sanitize_sentinel_leaks(data)

    # Chuẩn bị template trước để snapshot Header/Footer & nhân bản dòng HSNL > 29 nếu cần
    if hasattr(template_file, 'seek'):
        template_file.seek(0)
    doc = DocxTemplate(template_file)
    doc.init_docx()

    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    hf_snapshots = _snapshot_hf_placeholder_styles(doc.docx, ns_w)
    hf_vars = _collect_hf_placeholder_vars(doc.docx, ns_w)
    _clone_hsnl_rows_above_29(doc, data)

    # Format lại ngắt dòng, áp dụng chuẩn Typography hóa dược và chống lỗi XML
    for k, v in data.items():
        if isinstance(v, str):
            clean_v = _strip_invalid_xml_chars(v)
            v_formatted = smart_format_hskn_text(clean_v)
            normalized_text = _strip_invalid_xml_chars(
                str(v_formatted).replace("\\n", "\n").replace("\uf0fc", "✓")
            )
            if k in hf_vars:
                _, pairs = _match_inline_tags(normalized_text)
                has_inline = bool(pairs)
                has_bilingual_split = False
                if bilingual:
                    for line in normalized_text.split("\n"):
                        line_tokens, _ = _match_inline_tags(line)
                        if _find_bilingual_split(line, line_tokens) is not None:
                            has_bilingual_split = True
                            break
                if not has_inline and not has_bilingual_split:
                    data[k] = xml_escape(normalized_text)
                    continue
            if bilingual:
                data[k] = convert_to_bilingual_richtext(v_formatted)
            else:
                rt = RichText()
                lines = normalized_text.split("\n")
                for i, line in enumerate(lines):
                    if i > 0:
                        rt.add("\n")
                    add_formatted_text(rt, line, italic=False)
                data[k] = rt

    doc.render(data)

    temp_io = io.BytesIO()
    doc.save(temp_io)
    temp_io.seek(0)
    final_doc = docx.Document(temp_io)

    # Khôi phục cỡ chữ & co giãn gốc của các biến nằm trong Header/Footer
    _restore_hf_placeholder_styles(final_doc, hf_snapshots, ns_w)

    namespaces = {'w': ns_w}

    # ----------------------------------------------------
    # BƯỚC 0: Xóa các hàng Gradient chứa marker "GR_XOA"
    # ----------------------------------------------------
    try:
        _GR_XOA = "GR_XOA"
        _tbl_tag = f'{{{ns_w}}}tbl'
        _t_tag = f'{{{ns_w}}}t'

        for _tr_el in list(final_doc.element.body.findall('.//w:tr', namespaces)):
            _tc_els = _tr_el.findall('w:tc', namespaces)
            _row_has_gr_xoa = False
            for _tc in _tc_els:
                _cell_texts = []
                for _child in _tc:
                    if _child.tag != _tbl_tag:
                        for _t in _child.iter(_t_tag):
                            if _t.text:
                                _cell_texts.append(_t.text)
                if _GR_XOA in "".join(_cell_texts):
                    _row_has_gr_xoa = True
                    break

            if _row_has_gr_xoa:
                for _tc in _tc_els:
                    for _t in _tc.findall(f'.//{_t_tag}'):
                        if _t.text and _GR_XOA in _t.text:
                            _t.text = _t.text.replace(_GR_XOA, "")
                try:
                    _parent = _tr_el.getparent()
                    if _parent is not None:
                        _parent.remove(_tr_el)
                except Exception as exc:
                    logger.warning("Could not remove GR_XOA row: %s", exc)
        _prune_empty_tables(final_doc.element.body, ns_w)
    except Exception as exc:
        logger.warning("Step 0 GR_XOA pruning failed: %s", exc)

    # ----------------------------------------------------
    # BƯỚC 0b: Xóa các hàng Định tính chứa marker "DT_XOA"
    # ----------------------------------------------------
    try:
        _DT_XOA = "DT_XOA"
        _tbl_tag = f'{{{ns_w}}}tbl'
        _t_tag = f'{{{ns_w}}}t'
        _tr_tag = f'{{{ns_w}}}tr'

        for _tbl_el in list(final_doc.element.body.findall('.//w:tbl', namespaces)):
            _tbl_rows = list(_tbl_el.findall(_tr_tag))
            _to_delete = []
            for _ri, _tr_el in enumerate(_tbl_rows):
                _tc_els = _tr_el.findall('w:tc', namespaces)
                _has_dt_xoa = False
                for _tc in _tc_els:
                    _cell_texts = []
                    for _child in _tc:
                        if _child.tag != _tbl_tag:
                            for _t in _child.iter(_t_tag):
                                if _t.text:
                                    _cell_texts.append(_t.text)
                    if _DT_XOA in "".join(_cell_texts):
                        _has_dt_xoa = True
                        break

                if _has_dt_xoa:
                    for _tc in _tc_els:
                        for _t in _tc.findall(f'.//{_t_tag}'):
                            if _t.text and _DT_XOA in _t.text:
                                _t.text = _t.text.replace(_DT_XOA, "")
                    _to_delete.append(_tr_el)
                    if _ri + 1 < len(_tbl_rows):
                        _next_tr = _tbl_rows[_ri + 1]
                        _next_tcs = _next_tr.findall('w:tc', namespaces)
                        _next_has_nested_tbl = any(
                            _child.tag == _tbl_tag
                            for _tc in _next_tcs
                            for _child in _tc
                        )
                        _next_direct_texts = []
                        for _tc in _next_tcs:
                            for _child in _tc:
                                if _child.tag != _tbl_tag:
                                    for _t in _child.iter(_t_tag):
                                        if _t.text:
                                            _next_direct_texts.append(_t.text)
                        _next_texts = "".join(_next_direct_texts)
                        _has_checkbox_token = (
                            "Đúng" in _next_texts
                            or "đúng" in _next_texts.lower()
                            or "Không đúng" in _next_texts
                        )
                        _residual = re.sub(r'(?i)không\s*đúng|đúng', '', _next_texts)
                        _residual = re.sub(r'[\s☐☑□✓\W_]+', '', _residual)
                        _is_checkbox_row = (
                            not _next_has_nested_tbl
                            and _DT_XOA not in _next_texts
                            and _has_checkbox_token
                            and _residual == ""
                        )
                        if _is_checkbox_row and _next_tr not in _to_delete:
                            _to_delete.append(_next_tr)

            for _tr_del in _to_delete:
                try:
                    _tbl_el.remove(_tr_del)
                except Exception as exc:
                    logger.warning("Could not remove DT_XOA row: %s", exc)
        _prune_empty_tables(final_doc.element.body, ns_w)
    except Exception as exc:
        logger.warning("Step 0b DT_XOA pruning failed: %s", exc)

    # ----------------------------------------------------
    # BƯỚC 1: Xóa Row (Hàng của bảng) chứa XOA_HANG trong toàn bộ document
    # ----------------------------------------------------
    try:
        _tbl_tag = f'{{{ns_w}}}tbl'
        _t_tag = f'{{{ns_w}}}t'

        def _direct_tc_t_elements(tc_el):
            out = []
            for _child in tc_el:
                if _child.tag != _tbl_tag:
                    out.extend(_child.iter(_t_tag))
            return out

        for tbl_el in reversed(list(final_doc.element.body.findall('.//w:tbl', namespaces))):
            tr_els = tbl_el.findall('w:tr', namespaces)
            if not tr_els:
                continue
            rows_to_delete = set()

            row_cell_texts = []
            for ri, tr_el in enumerate(tr_els):
                tc_els = tr_el.findall('w:tc', namespaces)
                cell_texts = []
                for tc in tc_els:
                    t_els = _direct_tc_t_elements(tc)
                    cell_texts.append("".join(t.text for t in t_els if t.text))
                row_cell_texts.append(cell_texts)

                should_delete = any(
                    "XOA_HANG" in text
                    for idx, text in enumerate(cell_texts)
                    if idx <= 1
                )
                if should_delete:
                    rows_to_delete.add(ri)

            active_parent = [None, None]
            for ri, tr_el in enumerate(tr_els):
                tc_els = tr_el.findall('w:tc', namespaces)
                for ci in range(min(2, len(tc_els))):
                    tc = tc_els[ci]
                    vMerge = tc.find('w:tcPr/w:vMerge', namespaces)
                    if vMerge is not None:
                        val = vMerge.get(f'{{{ns_w}}}val')
                        if val == 'restart':
                            active_parent[ci] = ri
                        else:
                            parent = active_parent[ci]
                            if parent is not None and parent in rows_to_delete:
                                rows_to_delete.add(ri)
                    else:
                        active_parent[ci] = None

            for ri in list(rows_to_delete):
                if ri > 0:
                    prev_cells = row_cell_texts[ri - 1]
                    has_xoa_in_later_cells = any(
                        "XOA_HANG" in text
                        for idx, text in enumerate(prev_cells)
                        if idx >= 2
                    )
                    has_hplc_markers = any(
                        any(marker in text for marker in ["Cột:", "Detector:", "Đầu dò:", "Tốc độ dòng:", "Thể tích tiêm:"])
                        for idx, text in enumerate(prev_cells)
                        if idx >= 2
                    )
                    no_xoa_in_first_cells = all(
                        "XOA_HANG" not in text
                        for idx, text in enumerate(prev_cells)
                        if idx <= 1
                    )
                    if (has_xoa_in_later_cells or has_hplc_markers) and no_xoa_in_first_cells:
                        rows_to_delete.add(ri - 1)

            for ri, tr_el in enumerate(tr_els):
                tc_els = tr_el.findall('w:tc', namespaces)
                if ri in rows_to_delete:
                    for tc in tc_els:
                        for t in _direct_tc_t_elements(tc):
                            if t.text and "XOA_HANG" in t.text:
                                t.text = t.text.replace("XOA_HANG", "")
                    try:
                        tbl_el.remove(tr_el)
                    except Exception as exc:
                        logger.warning("Could not remove XOA_HANG row: %s", exc)
                else:
                    cell_texts = row_cell_texts[ri]
                    for idx, text in enumerate(cell_texts):
                        if idx >= 2 and "XOA_HANG" in text:
                            tc = tc_els[idx]
                            for t in _direct_tc_t_elements(tc):
                                if t.text and "XOA_HANG" in t.text:
                                    t.text = t.text.replace("XOA_HANG", "Theo yêu cầu chuyên luận.")
        _prune_empty_tables(final_doc.element.body, ns_w)
    except Exception as exc:
        logger.warning("Step 1 XOA_HANG pruning failed: %s", exc)

    # ----------------------------------------------------
    # BƯỚC 2: Xóa Paragraph (Đoạn văn lẻ) chứa XOA_DONG hoặc XOA_HANG trong toàn bộ document
    # ----------------------------------------------------
    try:
        _tc_tag = f'{{{ns_w}}}tc'
        _p_tag = f'{{{ns_w}}}p'
        for p_el in list(final_doc.element.body.findall('.//w:p', namespaces)):
            t_els = p_el.findall('.//w:t', namespaces)
            p_text = "".join(t.text for t in t_els if t.text)
            if "XOA_DONG" in p_text or "XOA_HANG" in p_text:
                for t in t_els:
                    if t.text:
                        if "XOA_DONG" in t.text:
                            t.text = t.text.replace("XOA_DONG", "")
                        if "XOA_HANG" in t.text:
                            t.text = t.text.replace("XOA_HANG", "")
                try:
                    parent = p_el.getparent()
                    if parent is not None:
                        parent.remove(p_el)
                        if parent.tag == _tc_tag and len(parent.findall(_p_tag)) == 0:
                            parent.append(docx.oxml.OxmlElement('w:p'))
                except Exception as exc:
                    logger.warning("Could not remove XOA_DONG paragraph: %s", exc)
    except Exception as exc:
        logger.warning("Step 2 XOA_DONG pruning failed: %s", exc)

    # ----------------------------------------------------
    # BƯỚC 3: Dồn dòng về bên trái (Left Align) cho các bảng
    # ----------------------------------------------------
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    def align_left(tbl):
        for row in tbl.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                for nested_tbl in cell.tables:
                    align_left(nested_tbl)

    for table in final_doc.tables:
        align_left(table)

    # ----------------------------------------------------
    # BƯỚC 4: Dồn dòng về bên trái cho phần Phương pháp kiểm nghiệm (TCNL)
    # ----------------------------------------------------
    try:
        start_align_left = False
        for p in final_doc.paragraphs:
            p_text = p.text.strip()
            if "phương pháp kiểm nghiệm" in p_text.lower():
                start_align_left = True
                continue
            if start_align_left:
                if p.alignment not in [WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT]:
                    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    except Exception as exc:
        logger.debug("Step 4 paragraph left-align skipped: %s", exc)

    # ----------------------------------------------------
    # BƯỚC 5: Thiết lập phông chữ Times New Roman, bỏ w:*Theme, giãn chữ (Scale 75% cho body)
    # và chuẩn hóa XML Schema (giữ nguyên kích cỡ & độ rộng Header/Footer)
    # ----------------------------------------------------
    RPR_CHILD_ORDER = [
        'rStyle', 'rFonts', 'b', 'bCs', 'i', 'iCs', 'caps', 'smallCaps', 'strike', 'dstrike',
        'outline', 'shadow', 'emboss', 'imprint', 'noProof', 'snapToGrid', 'vanish', 'color',
        'spacing', 'w', 'kern', 'position', 'sz', 'szCs', 'highlight', 'u', 'effect',
        'bdr', 'shd', 'fitText', 'vertAlign', 'rtl', 'cs', 'em', 'lang', 'eastAsianLayout',
        'specVanish', 'oMath',
    ]
    _order_map = {tag: i for i, tag in enumerate(RPR_CHILD_ORDER)}

    def sort_rpr_elements(rPr):
        children = list(rPr)

        def get_order_key(child):
            local_tag = child.tag.split('}')[-1]
            return _order_map.get(local_tag, 999)

        children.sort(key=get_order_key)
        for c in list(rPr):
            rPr.remove(c)
        for c in children:
            rPr.append(c)

    try:
        body = final_doc.element.body
        all_runs = body.findall('.//w:r', namespaces)

        for r_el in all_runs:
            try:
                rPr = r_el.find(qn('w:rPr'))
                if rPr is None:
                    rPr = docx.oxml.OxmlElement('w:rPr')
                    r_el.insert(0, rPr)

                rFonts = rPr.find(qn('w:rFonts'))
                if rFonts is None:
                    rFonts = docx.oxml.OxmlElement('w:rFonts')
                    rPr.append(rFonts)
                _strip_theme_font_attrs(rFonts)
                rFonts.set(qn('w:ascii'), 'Times New Roman')
                rFonts.set(qn('w:hAnsi'), 'Times New Roman')
                rFonts.set(qn('w:eastAsia'), 'Times New Roman')
                rFonts.set(qn('w:cs'), 'Times New Roman')

                w_el = rPr.find(qn('w:w'))
                if w_el is None:
                    w_el = docx.oxml.OxmlElement('w:w')
                    rPr.append(w_el)
                w_el.set(qn('w:val'), '75')

                sort_rpr_elements(rPr)
            except Exception as exc:
                logger.debug("Body run formatting failed: %s", exc)

        # Strip any remaining w:*Theme attributes on w:rFonts anywhere in body (e.g. pPr/rPr, ctrlPr/rPr)
        for rf_el in body.findall('.//w:rFonts', namespaces):
            _strip_theme_font_attrs(rf_el)

        # Header/Footer: áp dụng Times New Roman + xóa w:*Theme, KHÔNG ép w:sz=26 hay w:w=75
        for _, _, hf_el in _iter_hf_elements(final_doc):
            for rf_el in hf_el.findall('.//w:rFonts', namespaces):
                _strip_theme_font_attrs(rf_el)
            hf_runs = hf_el.findall('.//w:r', namespaces)
            for r_el in hf_runs:
                try:
                    rPr = r_el.find(qn('w:rPr'))
                    if rPr is None:
                        rPr = docx.oxml.OxmlElement('w:rPr')
                        r_el.insert(0, rPr)
                    rFonts = rPr.find(qn('w:rFonts'))
                    if rFonts is None:
                        rFonts = docx.oxml.OxmlElement('w:rFonts')
                        rPr.append(rFonts)
                    _strip_theme_font_attrs(rFonts)
                    rFonts.set(qn('w:ascii'), 'Times New Roman')
                    rFonts.set(qn('w:hAnsi'), 'Times New Roman')
                    rFonts.set(qn('w:eastAsia'), 'Times New Roman')
                    rFonts.set(qn('w:cs'), 'Times New Roman')

                    sort_rpr_elements(rPr)
                except Exception as exc:
                    logger.debug("Header/Footer run formatting failed: %s", exc)
    except Exception as exc:
        logger.warning("Step 5 font normalization failed: %s", exc)

    # ----------------------------------------------------
    # BƯỚC 6: Xóa các thiết lập khóa / bảo vệ tài liệu (Document Protection)
    # ----------------------------------------------------
    try:
        settings_el = final_doc.settings.element
        for prot in settings_el.findall(qn('w:documentProtection')):
            settings_el.remove(prot)
        for prot in settings_el.findall(qn('w:writeProtection')):
            settings_el.remove(prot)
        for prot in settings_el.findall(qn('w:readMode')):
            settings_el.remove(prot)
    except Exception as exc:
        logger.debug("Step 6 protection cleanup failed: %s", exc)

    final_io = io.BytesIO()
    final_doc.save(final_io)
    final_io.seek(0)
    if blocked_fields:
        final_io.export_warnings = blocked_fields
    return final_io
