import copy
import io
import re
import docx
from docxtpl import DocxTemplate, RichText
from docx.oxml.ns import qn

_INLINE_TAG_RE = re.compile(r'<(/?)(red|b|strong|i|em|u|sub|sup)>', re.IGNORECASE)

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
                # Discard any unclosed inner tags as literal unmatched text
                open_idx = open_stack[match_pos]
                del open_stack[match_pos:]
                tokens[open_idx]["matched"] = True
                tok["matched"] = True
                pairs.append((tokens[open_idx], tok))

    pairs.sort(key=lambda p: p[0]["start"])
    return tokens, pairs


def add_formatted_text(rt, text, italic=False):
    if not text:
        return
    text = str(text)
    tokens, _ = _match_inline_tags(text)
    if not any(tok["matched"] for tok in tokens):
        rt.add(text, font='Times New Roman', size=26, italic=italic)
        return

    counts = {"red": 0, "b": 0, "i": 0, "u": 0}
    vert_stack = []

    def _emit_chunk(chunk):
        if not chunk:
            return
        kwargs = {
            "font": "Times New Roman",
            "size": 26,
            "italic": bool(italic or counts["i"] > 0),
        }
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
    Bộ phân tích ngữ nghĩa và phân cấp thông minh chuyên biệt cho Hồ Sơ Kiểm Nghiệm (HSKN)
    tuân thủ nghiêm ngặt theo chuẩn tài liệu mẫu của người dùng:
    - In đậm tiêu đề chuyên luận và các mục lớn
    - Định nghĩa dung dịch (Pha động:, Dung dịch A:, Dung dịch thử:, Dung dịch đối chiếu:...) in đậm nhãn, viết liền mạch, KHÔNG gắn dấu ✓
    - Chỉ gắn dấu ✓ ở 5 nhóm danh mục chuẩn: Điều kiện sắc ký, Tính thích hợp hệ thống, Tính toán % tạp, Giới hạn tạp, Giới hạn nhiễm khuẩn
    - Dòng kết quả chốt cuối cùng không gắn ✓
    - Cặp checkbox Đúng ☐ / Không đúng ☐ được căn giữa đều đặn, không lặp
    - Chuẩn hóa chỉ số dưới hóa học, biến số toán học, đơn vị đo lường
    """
    if not text or str(text).strip() in ["XOA_HANG", "XOA_DONG", "GR_XOA", "DT_XOA", ""]:
        return text

    t_raw = str(text).replace("\r\n", "\n").replace("\\n", "\n")
    lines = t_raw.split("\n")

    # 1. Các nhóm CHA bắt buộc bật chế độ Danh sách con có bullet ✓
    PARENT_LIST_HEADERS = [
        r'^(Điều kiện sắc ký|Chromatographic conditions)\s*:?',
        r'^(Tính thích hợp của hệ thống|Tính thích hợp hệ thống|Độ thích hợp hệ thống|Tính phù hợp của hệ thống|Độ phù hợp của hệ thống|System suitability)(\s*[\(\[].*?[\)\]])?\s*:?',
        r'^(Tính toán % tạp|Tính toán hàm lượng phần trăm|Tính toán hàm lượng|Cách tính hàm lượng phần trăm|Cách tính hàm lượng|Cách tính|Calculation)\s*:?',
        r'^(Giới hạn|Yêu cầu giới hạn|Limits|Acceptance criteria)\s*:?',
        r'^(Giới hạn nhiễm khuẩn|Yêu cầu nhiễm khuẩn|Microbial limits)\s*:?',
    ]

    # 2. Các mục KHÔNG BAO GIỜ được đánh bullet ✓ (In đậm tiêu đề, viết liền mạch)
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

        clean_raw = re.sub(r'^[✓\-\*\•\+\s]+', '', raw).strip()
        clean_match = re.sub(r'</?(?:b|strong)>', '', clean_raw.replace('**', ''), flags=re.IGNORECASE).strip()

        # Checkbox Đúng / Không đúng
        if 'Đúng' in raw and 'Không đúng' in raw and '☐' in raw:
            clean_cb = re.sub(r'^[✓\-\*\•\+\s]+', '', raw).strip()
            formatted_lines.append(f'          {clean_cb}')
            continue

        # Lưu ý / Chú ý -> chữ đỏ
        if re.match(r'^(Lưu ý|Chú ý|Ghi chú|Note|Warning)\s*:', clean_match, re.IGNORECASE):
            content = re.sub(r'^(Lưu ý|Chú ý|Ghi chú|Note|Warning)\s*:\s*', '', clean_match, flags=re.IGNORECASE).strip()
            formatted_lines.append(f'<red><b>Lưu ý:</b> {content}</red>')
            continue

        # Kết quả
        if re.match(r'^Kết quả\s*:?', clean_match, re.IGNORECASE):
            formatted_lines.append('<b>Kết quả</b>')
            in_list_mode = False
            continue

        # Tiêu đề chuyên luận / Mục lớn A., B.
        if re.match(r'^(Theo chuyên luận|Theo DĐVN|Theo USP|Theo BP|Theo EP|Theo tiêu chuẩn|A\.\s*Điều kiện|B\.\s*Nội dung)', clean_match, re.IGNORECASE):
            formatted_lines.append(f'<b>{clean_match}</b>')
            in_list_mode = False
            continue

        # Kiểm tra nhóm cha bật chế độ Danh sách con (dùng clean_match đã bỏ **)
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

        # Kiểm tra các mục KHÔNG ĐÁNH BULLET (Pha động, Dung dịch thử...)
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

        # Nếu đang ở trong chế độ Danh sách con -> Gắn ✓
        if in_list_mode:
            clean_item = clean_raw.replace('**', '').replace('<b>', '').replace('</b>', '').strip()
            formatted_lines.append(f'✓  {clean_item}')
            continue

        # Dòng thông thường ngoài danh sách
        formatted_lines.append(clean_raw)

    t = '\n'.join(formatted_lines)

    # 4. Chuẩn hóa chỉ số dưới cho công thức hóa học phổ biến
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

    # 5. Chuẩn hóa biến số và chỉ số toán học / hóa lý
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

    # 6. Chuẩn hóa đơn vị đo lường & ký tự toán học
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=^))cm-1\b', 'cm<sup>-1</sup>', t)
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=^))(?:ug/ml|µg/ml|ug/mL)\b', 'µg/mL', t, flags=re.IGNORECASE)
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=^))(?:ul|µl)\b', 'µL', t)
    t = re.sub(r'(?:(?<=\d)|(?<=\s)|(?<=^))(?:oC|°C)\b', '°C', t)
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

    # Do not confuse bilingual translations like "Hàm lượng nước / Water" with solvent mixtures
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


def convert_to_bilingual_richtext(text):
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

            add_formatted_text(rt, vi, italic=False)
            rt.add("\n", font='Times New Roman', size=26)
            add_formatted_text(rt, en, italic=True)
        else:
            add_formatted_text(rt, line, italic=False)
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


def node_4_generate_word(json_data, template_file, admin_data, bilingual=False):
    # Deep-copy để không mutate dict gốc của caller
    data = copy.deepcopy(json_data)
    data.update(admin_data)

    # Format lại ngắt dòng, áp dụng chuẩn Typography hóa dược và chống lỗi XML
    for k, v in data.items():
        if isinstance(v, str):
            v_formatted = smart_format_hskn_text(v)
            if bilingual:
                data[k] = convert_to_bilingual_richtext(v_formatted)
            else:
                rt = RichText()
                normalized_text = str(v_formatted).replace("\\n", "\n").replace("\uf0fc", "✓")
                lines = normalized_text.split("\n")
                for i, line in enumerate(lines):
                    if i > 0:
                        rt.add("\n")
                    add_formatted_text(rt, line, italic=False)
                data[k] = rt

    # Đổ dữ liệu vào Template
    if hasattr(template_file, 'seek'):
        template_file.seek(0)
    doc = DocxTemplate(template_file)
    doc.render(data)
    
    # Lưu vào buffer RAM
    temp_io = io.BytesIO()
    doc.save(temp_io)
    temp_io.seek(0)
    final_doc = docx.Document(temp_io)
    
    namespaces = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}

    # ----------------------------------------------------
    # BƯỚC 0: Xóa các hàng Gradient chứa marker "GR_XOA"
    # Gradient là bảng LỒNG bên trong ô của hàng tap_chat_hplc.
    # Ta dùng "GR_XOA" (không phải "XOA_HANG") để tránh logic XOA_HANG ở Bước 1
    # vô tình đọc đệ quy (.//w:t) vào bảng lồng và xóa nhầm hàng cha.
    #
    # Cách trích text trực tiếp (không đệ quy vào bảng lồng):
    #   - Với mỗi w:tr, lấy các w:tc là CON TRỰC TIẾP (findall('w:tc'), không dùng .//w:tc)
    #   - Với mỗi w:tc, lấy text từ các phần tử con nhưng BỎ QUA w:tbl (nested table)
    # Bước này phải chạy TRƯỚC Bước 1 để DOM đã sạch khi Bước 1 xây dựng row_cell_texts.
    # ----------------------------------------------------
    try:
        _GR_XOA = "GR_XOA"
        _ns_w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        _tbl_tag = f'{{{_ns_w}}}tbl'
        _t_tag = f'{{{_ns_w}}}t'
        
        for _tr_el in list(final_doc.element.body.findall('.//w:tr', namespaces)):
            # Lấy ô trực tiếp của hàng (không đệ quy để tránh lấy ô từ bảng lồng khác)
            _tc_els = _tr_el.findall('w:tc', namespaces)
            _row_has_gr_xoa = False
            for _tc in _tc_els:
                # Thu thập text từ các phần tử con của w:tc,
                # nhưng BỎ QUA w:tbl (nested table) để không đọc sâu vào bảng khác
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
                # Xóa chữ GR_XOA khỏi các w:t trước khi xóa hàng (phòng hờ)
                for _tc in _tc_els:
                    for _t in _tc.findall(f'.//{_t_tag}'):
                        if _t.text and _GR_XOA in _t.text:
                            _t.text = _t.text.replace(_GR_XOA, "")
                try:
                    _parent = _tr_el.getparent()
                    if _parent is not None:
                        _parent.remove(_tr_el)
                except Exception:
                    pass
        _prune_empty_tables(final_doc.element.body, _ns_w)
    except Exception:
        pass

    # ----------------------------------------------------
    # BƯỚC 0b: Xóa các hàng Định tính chứa marker "DT_XOA"
    # Định tính là bảng LỒNG bên trong ô của hàng định tính chính.
    # Mỗi phương pháp định tính chiếm 2 rows LIÊN TIẾP:
    #   Row A (heading): chứa {{ dinh_tinh_X }} → khi không có → DT_XOA
    #   Row B (checkbox): chứa "Đúng ☐" "Không đúng ☐" — phải xóa CÙNG VỚI row A
    # Khi xóa row A, xác định và xóa luôn row B ngay sau.
    # ----------------------------------------------------
    try:
        _DT_XOA = "DT_XOA"
        _ns_w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        _tbl_tag = f'{{{_ns_w}}}tbl'
        _t_tag = f'{{{_ns_w}}}t'
        _tr_tag = f'{{{_ns_w}}}tr'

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
                    # Xóa text DT_XOA trước khi xóa hàng
                    for _tc in _tc_els:
                        for _t in _tc.findall(f'.//{_t_tag}'):
                            if _t.text and _DT_XOA in _t.text:
                                _t.text = _t.text.replace(_DT_XOA, "")
                    _to_delete.append(_tr_el)
                    # Xóa luôn row NGAY SAU chỉ khi nó THUẦN TÚY là hàng checkbox độc lập
                    # (không chứa nested <w:tbl> trong <w:tc>, không chứa DT_XOA, chỉ có nhãn checkbox)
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
                except Exception:
                    pass
        _prune_empty_tables(final_doc.element.body, _ns_w)
    except Exception:
        pass


    # ----------------------------------------------------
    # BƯỚC 1: Xóa Row (Hàng của bảng) chứa XOA_HANG trong toàn bộ document
    # Hỗ trợ thêm: xóa "orphan header row" — hàng header có text cứng ở cell 0-1
    # nhưng liền kề ngay trên một hàng content bị xóa (ví dụ: header điều kiện HPLC
    # của Tạp chất liên quan khi Tạp chất bị loại bỏ).
    # ----------------------------------------------------
    try:
        _ns_w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        _tbl_tag = f'{{{_ns_w}}}tbl'
        _t_tag = f'{{{_ns_w}}}t'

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
            rows_to_delete = set()   # index của các hàng cần xóa trong bảng hiện tại

            # Lần 1: Đánh dấu hàng cần xóa (cell 0 hoặc 1 có XOA_HANG ở text trực tiếp, bỏ qua nested w:tbl)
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

            # Lần 1.5: Lan truyền trạng thái xóa qua các ô gộp dọc (w:vMerge) trong phạm vi từng bảng
            active_parent = [None, None]
            for ri, tr_el in enumerate(tr_els):
                tc_els = tr_el.findall('w:tc', namespaces)
                for ci in range(min(2, len(tc_els))):
                    tc = tc_els[ci]
                    vMerge = tc.find('w:tcPr/w:vMerge', namespaces)
                    if vMerge is not None:
                        val = vMerge.get('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val')
                        if val == 'restart':
                            active_parent[ci] = ri
                        else:  # continuation cell
                            parent = active_parent[ci]
                            if parent is not None and parent in rows_to_delete:
                                rows_to_delete.add(ri)
                    else:
                        active_parent[ci] = None

            # Lần 2: Phát hiện "orphan header row" trong cùng bảng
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

            # Lần 3: Thực hiện xóa trong bảng hiện tại
            for ri, tr_el in enumerate(tr_els):
                tc_els = tr_el.findall('w:tc', namespaces)
                if ri in rows_to_delete:
                    # Xóa chữ XOA_HANG khỏi các run trực tiếp của hàng trước khi xóa node
                    for tc in tc_els:
                        for t in _direct_tc_t_elements(tc):
                            if t.text and "XOA_HANG" in t.text:
                                t.text = t.text.replace("XOA_HANG", "")
                    try:
                        tbl_el.remove(tr_el)
                    except Exception:
                        pass
                else:
                    # Nếu không xóa hàng, nhưng các ô phía sau (yêu cầu/phương pháp) có XOA_HANG
                    cell_texts = row_cell_texts[ri]
                    for idx, text in enumerate(cell_texts):
                        if idx >= 2 and "XOA_HANG" in text:
                            tc = tc_els[idx]
                            for t in _direct_tc_t_elements(tc):
                                if t.text and "XOA_HANG" in t.text:
                                    t.text = t.text.replace("XOA_HANG", "Theo yêu cầu chuyên luận.")
        _prune_empty_tables(final_doc.element.body, _ns_w)
    except Exception:
        pass

    # ----------------------------------------------------
    # BƯỚC 2: Xóa Paragraph (Đoạn văn lẻ) chứa XOA_DONG hoặc XOA_HANG trong toàn bộ document
    # ----------------------------------------------------
    try:
        _ns_w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        _tc_tag = f'{{{_ns_w}}}tc'
        _p_tag = f'{{{_ns_w}}}p'
        for p_el in list(final_doc.element.body.findall('.//w:p', namespaces)):
            t_els = p_el.findall('.//w:t', namespaces)
            p_text = "".join(t.text for t in t_els if t.text)
            if "XOA_DONG" in p_text or "XOA_HANG" in p_text: 
                # Xóa chữ trước
                for t in t_els:
                    if t.text:
                        if "XOA_DONG" in t.text:
                            t.text = t.text.replace("XOA_DONG", "")
                        if "XOA_HANG" in t.text:
                            t.text = t.text.replace("XOA_HANG", "")
                # Xóa XML node, bảo toàn >= 1 <w:p> trong <w:tc> theo ECMA-376
                try:
                    parent = p_el.getparent()
                    if parent is not None:
                        parent.remove(p_el)
                        if parent.tag == _tc_tag and len(parent.findall(_p_tag)) == 0:
                            parent.append(docx.oxml.OxmlElement('w:p'))
                except Exception:
                    pass
    except Exception:
        pass
            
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
    except Exception:
        pass

    # ----------------------------------------------------
    # BƯỚC 5: Thiết lập phông chữ Times New Roman, giãn chữ (Scale 75%) và chuẩn hóa XML Schema
    # Đảm bảo thứ tự các thẻ con trong w:rPr tuân thủ nghiêm ngặt chuẩn ECMA-376 để Word mở 100% không lỗi
    # ----------------------------------------------------
    RPR_CHILD_ORDER = [
        'rStyle', 'rFonts', 'b', 'bCs', 'i', 'iCs', 'caps', 'smallCaps', 'strike', 'dstrike',
        'outline', 'shadow', 'emboss', 'imprint', 'noProof', 'snapToGrid', 'vanish', 'color',
        'spacing', 'w', 'kern', 'position', 'sz', 'szCs', 'highlight', 'u', 'effect',
        'bdr', 'shd', 'fitText', 'vertAlign', 'rtl', 'cs', 'em', 'lang', 'eastAsianLayout',
        'specVanish', 'oMath'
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
                
                # Thiết lập font Times New Roman
                rFonts = rPr.find(qn('w:rFonts'))
                if rFonts is None:
                    rFonts = docx.oxml.OxmlElement('w:rFonts')
                    rPr.append(rFonts)
                rFonts.set(qn('w:ascii'), 'Times New Roman')
                rFonts.set(qn('w:hAnsi'), 'Times New Roman')
                rFonts.set(qn('w:eastAsia'), 'Times New Roman')
                rFonts.set(qn('w:cs'), 'Times New Roman')
                
                # Thiết lập Scale 75%
                w_el = rPr.find(qn('w:w'))
                if w_el is None:
                    w_el = docx.oxml.OxmlElement('w:w')
                    rPr.append(w_el)
                w_el.set(qn('w:val'), '75')

                # Chuẩn hóa thứ tự các thẻ con theo ECMA-376
                sort_rpr_elements(rPr)
            except Exception:
                pass
        
        # Áp dụng thêm cho Header/Footer (nằm ngoài body)
        for section in final_doc.sections:
            for h_f in [section.header, section.footer]:
                if h_f is not None:
                    hf_runs = h_f._element.findall('.//w:r', namespaces)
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
                            rFonts.set(qn('w:ascii'), 'Times New Roman')
                            rFonts.set(qn('w:hAnsi'), 'Times New Roman')
                            rFonts.set(qn('w:eastAsia'), 'Times New Roman')
                            rFonts.set(qn('w:cs'), 'Times New Roman')
                            w_el = rPr.find(qn('w:w'))
                            if w_el is None:
                                w_el = docx.oxml.OxmlElement('w:w')
                                rPr.append(w_el)
                            w_el.set(qn('w:val'), '75')

                            # Chuẩn hóa thứ tự các thẻ con theo ECMA-376
                            sort_rpr_elements(rPr)
                        except Exception:
                            pass
    except Exception:
        pass

    # ----------------------------------------------------
    # BƯỚC 6: Xóa triệt để các thiết lập khóa / bảo vệ tài liệu (Document Protection)
    # Đảm bảo file Word xuất ra luôn luôn mở ở chế độ Chỉnh sửa tự do (Full Editing Mode), không bị Read-Only
    # ----------------------------------------------------
    try:
        settings_el = final_doc.settings.element
        for prot in settings_el.findall(docx.oxml.ns.qn('w:documentProtection')):
            settings_el.remove(prot)
        for prot in settings_el.findall(docx.oxml.ns.qn('w:writeProtection')):
            settings_el.remove(prot)
        for prot in settings_el.findall(docx.oxml.ns.qn('w:readMode')):
            settings_el.remove(prot)
    except Exception:
        pass

    # Đóng gói file gửi về Frontend
    final_io = io.BytesIO()
    final_doc.save(final_io)
    final_io.seek(0)
    return final_io