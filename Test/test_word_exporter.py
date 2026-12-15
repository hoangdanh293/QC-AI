# -*- coding: utf-8 -*-
"""
Offline Tests for core/word_exporter.py (Milestone 1.4: CORE-005, CORE-006).
100% in-memory BytesIO; never modifies Template_Form_KNNL.docx or disk files.
"""

import ast
import copy
import io
import os
import re
import unittest
import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from docxtpl import DocxTemplate, RichText

from core.word_exporter import (
    _SENTINEL_REPLACEMENT,
    add_formatted_text,
    convert_to_bilingual_richtext,
    node_4_generate_word,
    smart_format_hskn_text,
)

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_KNNL = os.path.join(ROOT_DIR, "Template_Form_KNNL.docx")
TEMPLATE_TCNL = os.path.join(ROOT_DIR, "Template_Form_TCNL.docx")
NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class TestWordExporter(unittest.TestCase):
    def test_add_formatted_text_nested_tags_and_unmatched_safety(self):
        rt = RichText()
        sample = "<red><b>Lưu ý:</b> Dùng H<sub>2</sub>SO<sub>4</sub> 1 cm<sup>-1</sup></red>"
        add_formatted_text(rt, sample, italic=True)
        xml = rt.xml

        self.assertNotIn("&lt;red&gt;", xml)
        self.assertNotIn("&lt;/red&gt;", xml)
        self.assertNotIn("&lt;sub&gt;", xml)
        self.assertNotIn("&lt;/sub&gt;", xml)
        self.assertNotIn("&lt;sup&gt;", xml)
        self.assertNotIn("&lt;/sup&gt;", xml)
        self.assertIn("D32F2F", xml)
        self.assertIn("subscript", xml)
        self.assertIn("superscript", xml)
        self.assertIn("Lưu ý:", xml)

        # Unmatched / malformed tags must emit safely without crashing or dropping trailing text
        rt_bad = RichText()
        add_formatted_text(rt_bad, "Đo ở <red>254 nm và <b>bước sóng</b> sau đó", italic=False)
        xml_bad = rt_bad.xml
        self.assertIn("254 nm", xml_bad)
        self.assertIn("bước sóng", xml_bad)
        self.assertIn("sau đó", xml_bad)

    def test_convert_to_bilingual_richtext_tag_aware_split_and_unit_exclusions(self):
        # 1. Outer <red><b> spanning bilingual slash must not leak literal tags
        raw_note = "Lưu ý: Dùng H2O / Note: Use H2O"
        formatted = smart_format_hskn_text(raw_note)
        rt = convert_to_bilingual_richtext(formatted)
        xml = rt.xml
        self.assertNotIn("&lt;red&gt;", xml)
        self.assertNotIn("&lt;/red&gt;", xml)
        self.assertNotIn("&lt;sub&gt;", xml)
        self.assertNotIn("&lt;/sub&gt;", xml)
        self.assertIn("D32F2F", xml)
        self.assertIn("Note: Use H", xml)

        # Direct nested tag spanning '/'
        rt_direct = convert_to_bilingual_richtext(
            "<red><b>Lưu ý:</b> Dùng H<sub>2</sub>O / Note: Use H<sub>2</sub>O</red>"
        )
        xml_direct = rt_direct.xml
        self.assertNotIn("&lt;red&gt;", xml_direct)
        self.assertNotIn("&lt;sub&gt;", xml_direct)
        self.assertIn("Note: Use H", xml_direct)

        # 2. Unit & solvent ratios MUST NOT split on slash
        for ratio in (
            "Tốc độ dòng: 1,5 ml/ phút",
            "Pha động: methanol/ nước (50:50)",
            "Pha động: acetonitrile/ đệm (40:60)",
        ):
            rt_ratio = convert_to_bilingual_richtext(ratio)
            # Single-line input must not have newline or italic English split added
            self.assertNotIn(">\n</w:t>", rt_ratio.xml, f"Unexpected bilingual split for {ratio!r}")
            self.assertNotIn("<w:i/>", rt_ratio.xml, f"Unexpected italic English split for {ratio!r}")

        # 3. Genuine bilingual line with ' / ' MUST split and italicize English half
        rt_bi = convert_to_bilingual_richtext("Hàm lượng nước / Water content")
        self.assertIn(">\n</w:t>", rt_bi.xml)
        self.assertIn("<w:i/>", rt_bi.xml)
        self.assertIn("Water content", rt_bi.xml)

    def test_smart_format_hskn_text_markdown_and_units(self):
        # Markdown ** stripped before NON_BULLET_PREFIXES & PARENT_LIST_HEADERS
        out1 = smart_format_hskn_text("**Pha động:** MeOH\n**Điều kiện sắc ký:**\n- Cột C18")
        lines = out1.split("\n")
        self.assertEqual(lines[0], "<b>Pha động:</b> MeOH")
        self.assertEqual(lines[1], "<b>Điều kiện sắc ký:</b>")
        self.assertEqual(lines[2], "✓  Cột C18")

        # Unit normalizations attached directly to digits
        out2 = smart_format_hskn_text("Sấy ở 60oC, tiêm 10ul, quét 1600cm-1")
        self.assertIn("60°C", out2)
        self.assertIn("10µL", out2)
        self.assertIn("1600cm<sup>-1</sup>", out2)

    def test_template_knnl_render_prunes_empty_tables_preserves_dinh_tinh_b_and_no_mutation(self):
        tpl = DocxTemplate(TEMPLATE_KNNL)
        undeclared = tpl.get_undeclared_template_variables()

        json_data = {}
        for var in undeclared:
            if var.startswith("gr_"):
                json_data[var] = "GR_XOA"
            elif var in ("dinh_tinh_a", "dinh_tinh_c", "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"):
                json_data[var] = "DT_XOA"
            elif var == "dinh_tinh_b":
                json_data[var] = "Phép thử B: Sắc ký lớp mỏng đạt yêu cầu / Test B: TLC complies"
            elif var == "dinh_tinh":
                json_data[var] = "Định tính / Identification"
            elif var == "tinh_chat":
                json_data[var] = "Bột kết tinh trắng / White crystalline powder"
            elif var == "dinh_luong":
                json_data[var] = "99,0% - 101,0%"
            elif var.startswith("hsnl_"):
                json_data[var] = "XOA_HANG"
            else:
                json_data[var] = "XOA_HANG"

        admin_data = {
            "ten_nguyen_lieu": "Test Substance",
            "ten_thuong_mai": "Test Substance",
            "ma_hang": "TS-001",
            "nha_san_xuat": "Test Lab",
            "tieu_chuan": "USP",
            "so_bm": "BM-01",
            "ngay_bh": "01/01/2026",
        }
        snapshot = copy.deepcopy(json_data)

        with open(TEMPLATE_KNNL, "rb") as f:
            tpl_bytes = io.BytesIO(f.read())

        out_io = node_4_generate_word(json_data, tpl_bytes, admin_data, bilingual=True)

        # Caller's json_data MUST NOT be mutated
        self.assertEqual(json_data, snapshot)
        self.assertIsInstance(json_data["dinh_tinh_b"], str)

        out_doc = docx.Document(out_io)
        body = out_doc.element.body

        # 0 empty <w:tbl> in entire document
        tbl_tag = f"{{{NS_W}}}tbl"
        tr_tag = f"{{{NS_W}}}tr"
        tc_tag = f"{{{NS_W}}}tc"
        p_tag = f"{{{NS_W}}}p"
        t_tag = f"{{{NS_W}}}t"

        all_tables = body.findall(f".//{tbl_tag}")
        self.assertGreater(len(all_tables), 0)
        for tbl in all_tables:
            self.assertGreater(len(tbl.findall(tr_tag)), 0, "Empty <w:tbl> with 0 <w:tr> found!")

        # ECMA-376 CT_Tc invariant: every <w:tc> must contain at least one <w:p> or <w:tbl> (and at least <w:p> after prune)
        for tc in body.findall(f".//{tc_tag}"):
            self.assertGreater(len(tc.findall(p_tag)), 0, "<w:tc> without <w:p> violates ECMA-376")

        full_text = "".join(t.text for t in body.findall(f".//{t_tag}") if t.text)
        self.assertIn("Phép thử B: Sắc ký lớp mỏng", full_text)
        self.assertNotIn("GR_XOA", full_text)
        self.assertNotIn("DT_XOA", full_text)
        self.assertNotIn("XOA_HANG", full_text)

    def test_regression_xoa_dong_inside_sole_cell_paragraph_preserves_valid_tc(self):
        """ECMA-376 CT_Tc: removing XOA_DONG paragraph from a cell must keep >= 1 <w:p>."""
        syn_doc = docx.Document()
        tbl = syn_doc.add_table(rows=1, cols=1)
        tbl.cell(0, 0).paragraphs[0].text = "{{ test_xoa }}"
        syn_io = io.BytesIO()
        syn_doc.save(syn_io)

        out_io = node_4_generate_word({"test_xoa": "XOA_DONG"}, syn_io, {}, bilingual=False)
        out_doc = docx.Document(out_io)

        tc_tag = f"{{{NS_W}}}tc"
        p_tag = f"{{{NS_W}}}p"
        for tc in out_doc.element.body.findall(f".//{tc_tag}"):
            self.assertGreater(
                len(tc.findall(p_tag)),
                0,
                "<w:tc> became empty (0 <w:p>) after XOA_DONG paragraph removal",
            )

    def test_regression_nested_table_xoa_hang_does_not_delete_outer_row(self):
        """Step 1 XOA_HANG must not descend into nested <w:tbl> when scanning outer <w:tc> text."""
        syn_doc = docx.Document()
        outer = syn_doc.add_table(rows=1, cols=2)
        outer.cell(0, 0).paragraphs[0].text = "KEEP_OUTER_ROW"
        nested = outer.cell(0, 0).add_table(rows=2, cols=2)
        nested.cell(0, 0).paragraphs[0].text = "{{ n1 }}"
        nested.cell(0, 1).paragraphs[0].text = "val1"
        nested.cell(1, 0).paragraphs[0].text = "KEEP_NESTED"
        nested.cell(1, 1).paragraphs[0].text = "val2"
        outer.cell(0, 1).paragraphs[0].text = "OUTER_VAL"
        syn_io = io.BytesIO()
        syn_doc.save(syn_io)

        out_io = node_4_generate_word({"n1": "XOA_HANG"}, syn_io, {}, bilingual=False)
        out_doc = docx.Document(out_io)

        t_tag = f"{{{NS_W}}}t"
        full_text = "".join(t.text for t in out_doc.element.body.findall(f".//{t_tag}") if t.text)
        self.assertIn("KEEP_OUTER_ROW", full_text)
        self.assertIn("KEEP_NESTED", full_text)
        self.assertIn("OUTER_VAL", full_text)
        self.assertNotIn("XOA_HANG", full_text)

    def test_regression_outer_vmerge_with_nested_table_deletes_continuation_row(self):
        """Step 1 Lần 1.5 vMerge tracking must be scoped per <w:tbl> so nested <w:tr> doesn't reset outer active_parent."""
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        def _set_vmerge(cell, val=None):
            tcPr = cell._tc.get_or_add_tcPr()
            vm = OxmlElement("w:vMerge")
            if val is not None:
                vm.set(qn("w:val"), val)
            tcPr.append(vm)

        syn_doc = docx.Document()
        outer = syn_doc.add_table(rows=3, cols=2)
        outer.cell(0, 0).paragraphs[0].text = "{{ outer_del }}"
        _set_vmerge(outer.cell(0, 0), "restart")
        outer.cell(0, 1).paragraphs[0].text = "OUTER_ROW0_C1"
        nested = outer.cell(0, 1).add_table(rows=1, cols=1)
        nested.cell(0, 0).paragraphs[0].text = "NESTED_INSIDE_ROW0"

        outer.cell(1, 0).paragraphs[0].text = ""
        _set_vmerge(outer.cell(1, 0), None)
        outer.cell(1, 1).paragraphs[0].text = "OUTER_ROW1_SHOULD_DELETE"

        outer.cell(2, 0).paragraphs[0].text = "OUTER_ROW2_KEEP"
        outer.cell(2, 1).paragraphs[0].text = "KEEP_C1"

        syn_io = io.BytesIO()
        syn_doc.save(syn_io)

        out_io = node_4_generate_word({"outer_del": "XOA_HANG"}, syn_io, {}, bilingual=False)
        out_doc = docx.Document(out_io)
        t_tag = f"{{{NS_W}}}t"
        full_text = "".join(t.text for t in out_doc.element.body.findall(f".//{t_tag}") if t.text)
        self.assertIn("OUTER_ROW2_KEEP", full_text)
        self.assertNotIn("OUTER_ROW1_SHOULD_DELETE", full_text)

    def _build_knnl_base_payload(self):
        tpl = DocxTemplate(TEMPLATE_KNNL)
        undeclared = tpl.get_undeclared_template_variables()
        json_data = {}
        for var in undeclared:
            if "_gr_" in var or var.startswith("gr_"):
                json_data[var] = "GR_XOA"
            elif var in ("dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c", "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"):
                json_data[var] = "DT_XOA"
            elif var.startswith("hsnl_"):
                json_data[var] = "XOA_HANG"
            else:
                json_data[var] = "XOA_HANG"
        admin_data = {
            "ten_nguyen_lieu": "Test Material",
            "ten_thuong_mai": "Test Material",
            "ma_hang": "TM-01",
            "nha_san_xuat": "Test Co",
            "tieu_chuan": "USP",
            "so_bm": "BM-01",
            "ngay_bh": "01/01/2026",
        }
        return json_data, admin_data

    def test_template_knnl_xml_typo_fixed_hplc_isolated_and_no_col1_hsnl_gh_dup(self):
        tpl = DocxTemplate(TEMPLATE_KNNL)
        undeclared = tpl.get_undeclared_template_variables()
        self.assertNotIn("tap_chat_hplc_b", undeclared)
        for prefix in ("dl_", "tc1_", "tc2_", "tc3_"):
            self.assertIn(f"{prefix}cot", undeclared)
            self.assertIn(f"{prefix}detector", undeclared)
            self.assertIn(f"{prefix}gr_tg_1", undeclared)

        doc = docx.Document(TEMPLATE_KNNL)
        t0 = doc.tables[0]
        # r6 typo fixed
        r6_c0 = t0.rows[6].cells[0].text
        self.assertIn("Mất khối lượng do làm khô", r6_c0)
        self.assertNotIn("Mất khố lượng", r6_c0)

        # r135..r163: {{ hsnl_gh_N }} only in tc[0], absent from tc[1]
        t_tag = f"{{{NS_W}}}t"
        for idx in range(135, 164):
            tr_el = t0.rows[idx]._tr
            tcs = tr_el.findall(qn("w:tc"))
            self.assertGreaterEqual(len(tcs), 2)
            tc0_txt = "".join(t.text or "" for t in tcs[0].findall(f".//{t_tag}"))
            tc1_txt = "".join(t.text or "" for t in tcs[1].findall(f".//{t_tag}"))
            slot = idx - 134
            self.assertIn(f"hsnl_gh_{slot}", tc0_txt)
            self.assertNotIn(f"hsnl_gh_{slot}", tc1_txt)

    def test_4_independent_hplc_sections_and_legacy_mapper_compat(self):
        # 1. Disjoint dl_*, tc1_*, tc2_*, tc3_* values render independently without overwriting
        json_data, admin_data = self._build_knnl_base_payload()
        json_data.update({
            "gioi_han": "98,0% - 102,0%",
            "dinh_luong": "Định lượng HPLC",
            "dl_cot": "COL-DL-C18",
            "dl_detector": "UV 210 nm",
            "dl_toc_do_dong": "1.0 ml/phút",
            "dl_nhiet_do_cot": "30oC",
            "dl_nhiet_do_buong_tiem": "25oC",
            "dl_the_tich_tiem": "10ul",
            "dl_thoi_gian_chay": "15 phút",
            "dl_hplc_a": "Pha động DL",
            "dl_hplc_b": "Chuẩn bị mẫu DL",
            "dl_bang_gradient": "Chương trình gradient DL:",
            "dl_gr_tg_1": "0",
            "dl_gr_a_1": "80",
            "dl_gr_b_1": "20",
            "tap_chat_1_gh": "<= 0.1%",
            "tc1_cot": "COL-TC1-PHENYL",
            "tc1_detector": "UV 254 nm",
            "tc1_toc_do_dong": "1.1 ml/phút",
            "tc1_nhiet_do_cot": "31oC",
            "tc1_nhiet_do_buong_tiem": "20oC",
            "tc1_the_tich_tiem": "15ul",
            "tc1_thoi_gian_chay": "20 phút",
            "tc1_a": "Pha động TC1",
            "tc1_b": "Chuẩn bị mẫu TC1",
            "tap_chat_2_gh": "<= 0.2%",
            "tc2_cot": "COL-TC2-C8",
            "tc2_detector": "UV 280 nm",
            "tc2_toc_do_dong": "1.2 ml/phút",
            "tc2_nhiet_do_cot": "32oC",
            "tc2_nhiet_do_buong_tiem": "21oC",
            "tc2_the_tich_tiem": "20ul",
            "tc2_thoi_gian_chay": "25 phút",
            "tc2_a": "Pha động TC2",
            "tc2_b": "Chuẩn bị mẫu TC2",
            "tap_chat_3_gh": "<= 0.3%",
            "tc3_cot": "COL-TC3-HILIC",
            "tc3_detector": "PDA 220 nm",
            "tc3_toc_do_dong": "1.3 ml/phút",
            "tc3_nhiet_do_cot": "33oC",
            "tc3_nhiet_do_buong_tiem": "22oC",
            "tc3_the_tich_tiem": "25ul",
            "tc3_thoi_gian_chay": "30 phút",
            "tc3_a": "Pha động TC3",
            "tc3_b": "Chuẩn bị mẫu TC3",
        })
        with open(TEMPLATE_KNNL, "rb") as f:
            tpl_bytes = io.BytesIO(f.read())

        out_io = node_4_generate_word(json_data, tpl_bytes, admin_data, bilingual=False)
        out_doc = docx.Document(out_io)
        t_tag = f"{{{NS_W}}}t"
        full_text = "".join(t.text or "" for t in out_doc.element.body.findall(f".//{t_tag}"))

        for expected in (
            "COL-DL-C18", "COL-TC1-PHENYL", "COL-TC2-C8", "COL-TC3-HILIC",
            "Pha động DL", "Pha động TC1", "Pha động TC2", "Pha động TC3",
            "30°C", "10µL", "31°C", "15µL", "32°C", "20µL", "33°C", "25µL",
        ):
            self.assertIn(expected, full_text)

        # 2. Backward-compat legacy HPLC keys populate missing dl_*/tc1_* while explicit dl_cot wins
        json_legacy, admin_legacy = self._build_knnl_base_payload()
        for k in list(json_legacy.keys()):
            if k.startswith(("dl_", "tc1_", "tc2_", "tc3_")):
                del json_legacy[k]
        json_legacy.update({
            "gioi_han": "98,0% - 102,0%",
            "cot": "LEGACY-C18-SHARED",
            "dl_cot": "EXPLICIT-DL-WINS",
            "detector": "UV 245 nm",
            "toc_do_dong": "1.2 ml/min",
            "nhiet_do_cot": "35oC",
            "nhiet_do_buong_tiem": "20oC",
            "the_tich_tiem": "20ul",
            "thoi_gian_chay": "20 min",
            "dinh_luong_hplc_a": "Legacy DL A",
            "dinh_luong_hplc_b": "Legacy DL B",
            "tap_chat_1_gh": "<= 0.1%",
            "tap_chat_1_a": "Legacy TC1 A",
            "tap_chat_1_b": "Legacy TC1 B",
        })
        with open(TEMPLATE_KNNL, "rb") as f:
            tpl_bytes2 = io.BytesIO(f.read())
        out_leg_io = node_4_generate_word(json_legacy, tpl_bytes2, admin_legacy, bilingual=False)
        out_leg_doc = docx.Document(out_leg_io)
        leg_text = "".join(t.text or "" for t in out_leg_doc.element.body.findall(f".//{t_tag}"))
        self.assertIn("EXPLICIT-DL-WINS", leg_text)
        self.assertIn("LEGACY-C18-SHARED", leg_text)
        self.assertIn("Legacy DL A", leg_text)
        self.assertIn("Legacy TC1 A", leg_text)

    def test_dynamic_cloning_above_29_hsnl_rows_and_safe_noop_behaviors(self):
        # 1. 32 active HSNL rows render rows 30..32 cleanly without dropping
        json_data, admin_data = self._build_knnl_base_payload()
        for idx in range(1, 33):
            json_data[f"hsnl_ct_{idx}"] = f"Chỉ tiêu mở rộng #{idx}"
            json_data[f"hsnl_gh_{idx}"] = f"<= {idx}%"
            json_data[f"hsnl_pp_{idx}"] = f"Phương pháp #{idx}"
            json_data[f"hsnl_yc_{idx}"] = f"Yêu cầu #{idx}"

        with open(TEMPLATE_KNNL, "rb") as f:
            tpl_bytes = io.BytesIO(f.read())
        out_io = node_4_generate_word(json_data, tpl_bytes, admin_data, bilingual=False)
        out_doc = docx.Document(out_io)
        t_tag = f"{{{NS_W}}}t"
        full_text = "".join(t.text or "" for t in out_doc.element.body.findall(f".//{t_tag}"))
        for idx in (1, 29, 30, 31, 32):
            self.assertIn(f"Chỉ tiêu mở rộng #{idx}", full_text)
            self.assertIn(f"Phương pháp #{idx}", full_text)

        # 2. Inactive XOA_HANG slots 30..50 must NOT clone extra rows
        json_inactive, admin_inactive = self._build_knnl_base_payload()
        json_inactive["hsnl_ct_1"] = "Chỉ tiêu 1"
        json_inactive["hsnl_gh_1"] = "Đạt"
        json_inactive["hsnl_pp_1"] = "PP 1"
        json_inactive["hsnl_yc_1"] = "YC 1"
        for idx in range(30, 51):
            json_inactive[f"hsnl_ct_{idx}"] = "XOA_HANG"
            json_inactive[f"hsnl_gh_{idx}"] = "XOA_HANG"
            json_inactive[f"hsnl_pp_{idx}"] = "XOA_HANG"
            json_inactive[f"hsnl_yc_{idx}"] = "XOA_HANG"
        with open(TEMPLATE_KNNL, "rb") as f:
            tpl_bytes2 = io.BytesIO(f.read())
        out_inact = docx.Document(node_4_generate_word(json_inactive, tpl_bytes2, admin_inactive, bilingual=False))
        inact_text = "".join(t.text or "" for t in out_inact.element.body.findall(f".//{t_tag}"))
        self.assertIn("Chỉ tiêu 1", inact_text)
        self.assertNotIn("XOA_HANG", inact_text)

        # 3. Safe no-op on Template_Form_TCNL.docx even if hsnl_*_30..32 keys are present
        tcnl_tpl = DocxTemplate(TEMPLATE_TCNL)
        tcnl_vars = tcnl_tpl.get_undeclared_template_variables()
        tcnl_data = {v: f"VAL_{v}" for v in tcnl_vars}
        tcnl_data["hsnl_ct_32"] = "ShouldNoOpCleanly"
        with open(TEMPLATE_TCNL, "rb") as f:
            tcnl_bytes = io.BytesIO(f.read())
        out_tcnl_io = node_4_generate_word(tcnl_data, tcnl_bytes, {"tieu_chuan": "USP"}, bilingual=False)
        out_tcnl_doc = docx.Document(out_tcnl_io)
        self.assertGreater(len(out_tcnl_doc.paragraphs) + len(out_tcnl_doc.tables), 0)

    def test_theme_font_attrs_stripped_and_header_footer_sizes_preserved(self):
        syn = docx.Document()
        sec = syn.sections[0]
        hdr_p = sec.header.paragraphs[0]
        hdr_r = hdr_p.add_run("{{ so_bm }}")
        hdr_r.font.size = Pt(9)  # w:sz = 18
        rPr = hdr_r._r.get_or_add_rPr()
        rFonts = OxmlElement("w:rFonts")
        rFonts.set(qn("w:asciiTheme"), "minorHAnsi")
        rFonts.set(qn("w:hAnsiTheme"), "minorHAnsi")
        rFonts.set(qn("w:csTheme"), "minorBidi")
        rFonts.set(qn("w:eastAsiaTheme"), "minorEastAsia")
        rPr.append(rFonts)

        ftr_p = sec.footer.paragraphs[0]
        ftr_r = ftr_p.add_run("{{ ngay_bh }}")
        ftr_r.font.size = Pt(8)  # w:sz = 16

        body_p = syn.add_paragraph("{{ body_field }}")
        b_rPr = body_p.runs[0]._r.get_or_add_rPr()
        b_rFonts = OxmlElement("w:rFonts")
        b_rFonts.set(qn("w:asciiTheme"), "majorHAnsi")
        b_rFonts.set(qn("w:hAnsiTheme"), "majorHAnsi")
        b_rPr.append(b_rFonts)

        syn_io = io.BytesIO()
        syn.save(syn_io)

        out_io = node_4_generate_word(
            {"body_field": "Nội dung thử"},
            syn_io,
            {"so_bm": "BM-QC-09", "ngay_bh": "09/12/2026"},
            bilingual=False,
        )
        out_doc = docx.Document(out_io)

        # 0 w:*Theme attributes in body, headers, and footers
        def _collect_theme_attrs(el):
            found = []
            for rf in el.findall(f".//{{{NS_W}}}rFonts"):
                for attr_k in rf.attrib:
                    if attr_k.split("}")[-1].lower().endswith("theme"):
                        found.append(attr_k)
            return found

        self.assertEqual(_collect_theme_attrs(out_doc.element.body), [])
        for s in out_doc.sections:
            self.assertEqual(_collect_theme_attrs(s.header._element), [])
            self.assertEqual(_collect_theme_attrs(s.footer._element), [])

        # Header/Footer sizes preserved (18 & 16, NOT forced to 26) and w:w NOT forced to 75
        out_hdr_r = out_doc.sections[0].header.paragraphs[0].runs[0]
        out_hdr_rpr = out_hdr_r._r.find(qn("w:rPr"))
        self.assertEqual(out_hdr_rpr.find(qn("w:sz")).get(qn("w:val")), "18")
        self.assertIsNone(out_hdr_rpr.find(qn("w:w")))

        out_ftr_r = out_doc.sections[0].footer.paragraphs[0].runs[0]
        out_ftr_rpr = out_ftr_r._r.find(qn("w:rPr"))
        self.assertEqual(out_ftr_rpr.find(qn("w:sz")).get(qn("w:val")), "16")
        self.assertIsNone(out_ftr_rpr.find(qn("w:w")))

    def test_sentinel_loi_he_thong_blocked_and_zero_silent_except_pass(self):
        syn = docx.Document()
        syn.add_paragraph("{{ dinh_luong }}")
        syn_io = io.BytesIO()
        syn.save(syn_io)

        with self.assertLogs("core.word_exporter", level="ERROR") as log_cm:
            out_io = node_4_generate_word(
                {"dinh_luong": "LỖI_HỆ_THỐNG: Timeout 120s"},
                syn_io,
                {},
                bilingual=False,
            )

        out_doc = docx.Document(out_io)
        t_tag = f"{{{NS_W}}}t"
        full_text = "".join(t.text or "" for t in out_doc.element.body.findall(f".//{t_tag}"))
        self.assertNotIn("LỖI_HỆ_THỐNG:", full_text)
        self.assertIn(_SENTINEL_REPLACEMENT, full_text)
        self.assertEqual(getattr(out_io, "export_warnings", None), ["dinh_luong"])
        self.assertTrue(any("LỖI_HỆ_THỐNG:" in ln for ln in log_cm.output))

        # AST check: 0 silent except: pass in core/word_exporter.py
        wx_path = os.path.join(ROOT_DIR, "core", "word_exporter.py")
        with open(wx_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=wx_path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                self.assertIsNotNone(node.type, f"Bare except at core/word_exporter.py:{node.lineno}")
                is_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                self.assertFalse(is_pass, f"Silent except:pass at core/word_exporter.py:{node.lineno}")

    def test_template_knnl_header_footer_all_runs_preserve_original_sz(self):
        """Regression (2.7): ALL <w:r> (including docxtpl-rendered text runs) in Header/Footer must keep original w:sz, never size=26."""
        orig_doc = docx.Document(TEMPLATE_KNNL)
        orig_hf_sz = {}
        for sec_i, sec in enumerate(orig_doc.sections):
            for kind, hf in (("header", sec.header), ("footer", sec.footer)):
                if hf is None:
                    continue
                for p_i, p_el in enumerate(hf._element.findall(f".//{{{NS_W}}}p")):
                    full = "".join(t.text or "" for t in p_el.findall(f".//{{{NS_W}}}t"))
                    if "{{" in full:
                        orig_hf_sz[(sec_i, kind, p_i)] = {
                            sz.get(f"{{{NS_W}}}val")
                            for sz in p_el.findall(f".//{{{NS_W}}}sz")
                            if sz.get(f"{{{NS_W}}}val")
                        }

        json_data, admin_data = self._build_knnl_base_payload()
        admin_data.update({
            "ten_thuong_mai": "POTASSIUM SORBATE HEADER",
            "so_bm": "BM-QC-999",
            "ngay_bh": "09/12/2026",
        })
        with open(TEMPLATE_KNNL, "rb") as f:
            tpl_bytes = io.BytesIO(f.read())

        out_io = node_4_generate_word(json_data, tpl_bytes, admin_data, bilingual=False)
        out_doc = docx.Document(out_io)

        for (sec_i, kind, p_i), expected_sz_set in orig_hf_sz.items():
            hf = out_doc.sections[sec_i].header if kind == "header" else out_doc.sections[sec_i].footer
            p_el = hf._element.findall(f".//{{{NS_W}}}p")[p_i]
            rendered_sz_values = [
                sz.get(f"{{{NS_W}}}val")
                for sz in p_el.findall(f".//{{{NS_W}}}sz")
                if sz.get(f"{{{NS_W}}}val")
            ]
            for sz_val in rendered_sz_values:
                self.assertIn(
                    sz_val,
                    expected_sz_set,
                    f"Header/Footer ({sec_i},{kind},p{p_i}) run mutated w:sz to {sz_val!r} "
                    f"(expected subset of {sorted(expected_sz_set)})",
                )

    def test_header_footer_special_xml_chars_and_control_chars_do_not_crash(self):
        """Regression (3.19): '&', '<', '>' in Header/Footer plain vars and XML control chars must not raise XMLSyntaxError."""
        for bilingual_flag in (False, True):
            tcnl_data = {
                "ten_thuong_mai": "Sodium & Potassium <Grade A>\x00\x0b\x0c",
                "ten_nguyen_lieu": "Potassium Sorbate & Co.",
                "nha_san_xuat": "R&D Pharma <VN> & Partners\x1f",
                "ma_hang": "MH&01<2>",
                "tieu_chuan": "USP & EP",
                "lan_bh": "01 & 02",
                "ngay_soan_thao": "15/12/2026",
                "ngay_hieu_luc": "15/12/2026",
                "han_ra_soat": "15/12/2028",
                "tcnl_ct_1": "Tính chất & Cảm quan",
                "tcnl_yc_1": "Bột trắng < 0.5% & đạt\x0c",
                "tcnl_pp_1": "Quan sát mẫu\x0b dưới ánh sáng.",
            }
            for idx in range(2, 51):
                tcnl_data[f"tcnl_ct_{idx}"] = "XOA_HANG"
                tcnl_data[f"tcnl_yc_{idx}"] = "XOA_HANG"
                tcnl_data[f"tcnl_pp_{idx}"] = "XOA_HANG"

            with open(TEMPLATE_TCNL, "rb") as f:
                tcnl_tpl = io.BytesIO(f.read())
            out_tcnl = node_4_generate_word(tcnl_data, tcnl_tpl, {}, bilingual=bilingual_flag)
            doc_tcnl = docx.Document(out_tcnl)
            hf_text_tcnl = "\n".join(
                "".join(t.text or "" for t in hf._element.findall(f".//{{{NS_W}}}t"))
                for sec in doc_tcnl.sections
                for hf in (sec.header, sec.footer)
                if hf is not None
            )
            self.assertIn("Sodium & Potassium <Grade A>", hf_text_tcnl)
            self.assertIn("R&D Pharma <VN> & Partners", hf_text_tcnl)
            self.assertNotIn("&amp;amp;", hf_text_tcnl)

        knnl_json, knnl_admin = self._build_knnl_base_payload()
        knnl_admin.update({
            "ten_thuong_mai": "Excipients & Salts <USP>\x0c",
            "so_bm": "BM&01",
            "ngay_bh": "15/12/2026",
        })
        with open(TEMPLATE_KNNL, "rb") as f:
            knnl_tpl = io.BytesIO(f.read())
        out_knnl = node_4_generate_word(knnl_json, knnl_tpl, knnl_admin, bilingual=False)
        doc_knnl = docx.Document(out_knnl)
        hf_text_knnl = "\n".join(
            "".join(t.text or "" for t in hf._element.findall(f".//{{{NS_W}}}t"))
            for sec in doc_knnl.sections
            for hf in (sec.header, sec.footer)
            if hf is not None
        )
        self.assertIn("Excipients & Salts <USP>", hf_text_knnl)
        self.assertNotIn("&amp;amp;", hf_text_knnl)


if __name__ == "__main__":
    unittest.main()
