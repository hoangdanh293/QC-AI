# -*- coding: utf-8 -*-
"""
Offline Tests for core/word_exporter.py (Milestone 1.4: CORE-005, CORE-006).
100% in-memory BytesIO; never modifies Template_Form_KNNL.docx or disk files.
"""

import copy
import io
import os
import unittest
import docx
from docxtpl import DocxTemplate, RichText

from core.word_exporter import (
    add_formatted_text,
    convert_to_bilingual_richtext,
    node_4_generate_word,
    smart_format_hskn_text,
)

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_KNNL = os.path.join(ROOT_DIR, "Template_Form_KNNL.docx")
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


if __name__ == "__main__":
    unittest.main()
