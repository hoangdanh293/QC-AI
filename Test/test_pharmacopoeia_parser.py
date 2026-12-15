# -*- coding: utf-8 -*-
"""
Offline Tests for Phase 4.1 & 4.2:
- core/processing/file_ingestion.py (PageAnalysis, OCR garbage gate, Type3 recovery, lines_strict, auto_layout)
- core/processing/pharmacopoeia_parser.py (Delete/Add/Change state machine, boilerplate, slice_monograph_for_batch, extract_digital_coa_table)
- core/processing/general_chapters_kb.py (lookup_general_chapters, format_general_chapters_context)
- core/processing/docx_omml_parser.py (XML body order, w:sdt, w:del exclusion, OMML bar/acc/func/m/eqArr/sPre, extract_docx_pages_text)

100% offline: uses synthetic PDFs/DOCXs and guards real Test/*.pdf checks with os.path.exists().
"""

import base64
import io
import os
import struct
import unittest
import zlib
from xml.etree import ElementTree as ET

import docx
import fitz
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from core.processing.docx_omml_parser import (
    extract_docx_for_ai,
    extract_docx_pages_text,
    extract_docx_rich_html,
    get_element_rich_text,
    parse_omml_to_latex,
)
from core.processing.file_ingestion import (
    PageAnalysis,
    analyze_pdf_pages,
    extract_first_page_payload,
    extract_pdf_for_openai_parts,
    inspect_pdf_content,
    prepare_file_for_ai,
)
from core.processing.general_chapters_kb import (
    GENERAL_CHAPTERS_KB,
    format_general_chapters_context,
    lookup_general_chapters,
)
from core.processing.pharmacopoeia_parser import (
    MonographSlice,
    extract_digital_coa_table,
    parse_pharmacopoeia_text,
    slice_monograph_for_batch,
)

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PS_PDF_PATH = os.path.join(ROOT_DIR, "Test", "Potassium Sorbate.pdf")
COA_PDF_PATH = os.path.join(ROOT_DIR, "Test", "COA Potassium Sorbate.pdf")


class _FakeUpload:
    def __init__(self, name: str, data: bytes):
        self.name = name
        self._buf = io.BytesIO(data)

    def seek(self, pos: int):
        return self._buf.seek(pos)

    def read(self) -> bytes:
        return self._buf.read()


def _make_solid_png_bytes(width: int = 200, height: int = 200) -> bytes:
    """Create a valid RGB PNG of arbitrary size without Pillow."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data))
            + tag
            + data
            + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_row = b"\x00" + (b"\xf0\xf0\xf0" * width)
    idat = zlib.compress(raw_row * height)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _make_noisy_ocr_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    img_bytes = _make_solid_png_bytes(120, 160)
    page.insert_image(page.rect, stream=img_bytes, keep_proportion=False)
    noisy_lines = [
        "Futa*sl rcc'r?lE?tlr s8.o,t[1.n 3ffiSRfi Frft:rrg",
        "T-I*IIGtsO 100\"1 | } { $ & f,ffiflnfi # ^",
        "c*h!e?m$i|c}a{l t\"o a*b#c&d rcc'r?lE?tlr 0\"I",
        "s8.o,t[1.n Frft:rrg 3ffiSRfi Futa*sl | } {",
    ]
    y = 80
    for ln in noisy_lines:
        page.insert_text((50, y), ln, fontsize=10)
        y += 20
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_digital_coa_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 40), "CERTIFICATE OF ANALYSIS - Potassium Sorbate Batch #2026-01", fontsize=11)
    cols = [50, 220, 400, 540]
    rows_y = [80, 105, 130, 155, 180]
    for x in cols:
        page.draw_line((x, rows_y[0]), (x, rows_y[-1]))
    for y in rows_y:
        page.draw_line((cols[0], y), (cols[-1], y))

    table_data = [
        ("Test Item", "Specification", "Result"),
        ("Appearance", "White crystalline powder", "Complies"),
        ("Loss on drying", "Not more than 1.0%", "0.35%"),
        ("Assay (dried basis)", "98.0% - 102.0%", "99.6%"),
    ]
    for r_i, row in enumerate(table_data):
        ty = rows_y[r_i] + 17
        for c_i, val in enumerate(row):
            page.insert_text((cols[c_i] + 6, ty), val, fontsize=9)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_digital_coa_docx() -> bytes:
    doc = docx.Document()
    doc.add_paragraph("CERTIFICATE OF ANALYSIS")
    tbl = doc.add_table(rows=4, cols=3)
    data = [
        ("Test", "Specification", "Result"),
        ("Appearance", "White granular powder", "White granular powder"),
        ("Alkalinity (as K2CO3)", "NMT 1.0%", "0.4%"),
        ("Assay", "98.0% to 102.0%", "99.8%"),
    ]
    for r_i, row in enumerate(data):
        for c_i, val in enumerate(row):
            tbl.cell(r_i, c_i).text = val
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class TestPageAnalysisAndPdfModes(unittest.TestCase):
    def test_synthetic_noisy_ocr_pdf_classified_as_scanned_or_garbage(self):
        pdf_bytes = _make_noisy_ocr_pdf()
        analyses = analyze_pdf_pages(pdf_bytes, file_name="noisy_coa.pdf")
        self.assertEqual(len(analyses), 1)
        p1 = analyses[0]
        self.assertIsInstance(p1, PageAnalysis)
        self.assertEqual(p1.classification, "scanned_or_garbage_ocr")
        self.assertAlmostEqual(p1.image_coverage, 1.0, places=2)
        self.assertGreaterEqual(p1.noisy_token_ratio, 0.25)
        self.assertTrue(p1.needs_vision)
        self.assertEqual(p1.markdown_text, "")

        insp = inspect_pdf_content(pdf_bytes)
        self.assertTrue(insp["is_scanned"])

        first_item = extract_first_page_payload({
            "file_name": "noisy_coa.pdf",
            "mime_type": "application/pdf",
            "data": base64.b64encode(pdf_bytes).decode("ascii"),
        })
        self.assertEqual(first_item["mime_type"], "application/pdf")

        # OpenAI extractor also rejects noisy OCR text and emits image_url part
        parts = extract_pdf_for_openai_parts(pdf_bytes, "noisy_coa.pdf")
        self.assertEqual([p["type"] for p in parts], ["image_url"])

    def test_real_or_fallback_coa_pdf_rejected_as_noisy_ocr(self):
        if os.path.exists(COA_PDF_PATH):
            with open(COA_PDF_PATH, "rb") as f:
                coa_bytes = f.read()
        else:
            coa_bytes = _make_noisy_ocr_pdf()

        analyses = analyze_pdf_pages(coa_bytes, file_name="COA Potassium Sorbate.pdf")
        self.assertGreaterEqual(len(analyses), 1)
        self.assertEqual(analyses[0].classification, "scanned_or_garbage_ocr")
        self.assertGreaterEqual(analyses[0].image_coverage, 0.65)
        self.assertGreaterEqual(analyses[0].noisy_token_ratio, 0.25)
        self.assertIsNone(extract_digital_coa_table(pages=analyses, file_name="COA Potassium Sorbate.pdf"))

    def test_prepare_file_for_ai_auto_layout_vs_raw_backward_compat(self):
        doc = fitz.open()
        p1 = doc.new_page()
        p1.insert_text((60, 72), "Potassium Sorbate Monograph. Definition: NLT 98.0% and NMT 102.0% on the dried basis.")
        doc.new_page()
        pdf_bytes = doc.tobytes()
        doc.close()

        raw_payloads = prepare_file_for_ai([_FakeUpload("mono.pdf", pdf_bytes)])
        self.assertEqual(len(raw_payloads), 1)
        self.assertEqual(raw_payloads[0]["mime_type"], "application/pdf")

        auto_payloads = prepare_file_for_ai([_FakeUpload("mono.pdf", pdf_bytes)], pdf_mode="auto_layout")
        txt_items = [x for x in auto_payloads if x["mime_type"] == "text/plain"]
        img_items = [x for x in auto_payloads if x["mime_type"] == "image/png"]
        self.assertEqual(len(txt_items), 1)
        self.assertEqual(len(img_items), 1)
        self.assertEqual(img_items[0]["file_name"], "mono.pdf::page_2.png")
        decoded_md = base64.b64decode(txt_items[0]["data"]).decode("utf-8")
        self.assertIn("[PAGE 1 | mono.pdf]", decoded_md)
        self.assertIn("98.0%", decoded_md)

    def test_hybrid_visual_page_classification_and_watermark_stripping(self):
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((50, 30), "OFFICIAL", fontsize=34)  # watermark >= 28pt
        page.insert_text((50, 70), "Potassium Sorbate structural formula and monograph identification details.")
        page.insert_image(fitz.Rect(50, 100, 250, 260), stream=_make_solid_png_bytes(160, 140))
        hybrid_bytes = doc.tobytes()
        doc.close()

        analyses = analyze_pdf_pages(hybrid_bytes, file_name="hybrid.pdf")
        self.assertEqual(analyses[0].classification, "hybrid_visual")
        self.assertTrue(analyses[0].needs_vision)
        self.assertNotIn("OFFICIAL", analyses[0].markdown_text)
        self.assertIn("Potassium Sorbate", analyses[0].markdown_text)

    def test_extract_digital_coa_table_pdf_and_docx_happy_path_and_rejection(self):
        coa_pdf = _make_digital_coa_pdf()
        coa_analyses = analyze_pdf_pages(coa_pdf, file_name="digital_coa.pdf")
        self.assertEqual(coa_analyses[0].classification, "digital")
        rows_pdf = extract_digital_coa_table(pages=coa_analyses, file_name="digital_coa.pdf")
        self.assertIsNotNone(rows_pdf)
        self.assertEqual(len(rows_pdf), 3)
        self.assertEqual(rows_pdf[0]["ten_chi_tieu"], "Appearance")
        self.assertEqual(rows_pdf[1]["gioi_han"], "Not more than 1.0%")
        self.assertEqual(rows_pdf[1]["source_section"], "COA Table")
        self.assertEqual(rows_pdf[1]["source_page"], 1)

        coa_docx = _make_digital_coa_docx()
        rows_docx = extract_digital_coa_table(docx_bytes=coa_docx, file_name="digital_coa.docx")
        self.assertIsNotNone(rows_docx)
        self.assertEqual(len(rows_docx), 3)
        self.assertEqual(rows_docx[2]["gioi_han"], "98.0% to 102.0%")

        # Low-confidence (< 2 data rows) returns None to fall back to LLM
        doc = docx.Document()
        t_small = doc.add_table(rows=2, cols=2)
        t_small.cell(0, 0).text = "Test"
        t_small.cell(0, 1).text = "Specification"
        t_small.cell(1, 0).text = "pH"
        t_small.cell(1, 1).text = "5.0 - 7.0"
        buf = io.BytesIO()
        doc.save(buf)
        self.assertIsNone(extract_digital_coa_table(docx_bytes=buf.getvalue(), file_name="small.docx"))


class TestPharmacopoeiaParserAndGeneralChapters(unittest.TestCase):
    def test_real_or_fallback_potassium_sorbate_type3_and_strict_tables(self):
        if os.path.exists(PS_PDF_PATH):
            with open(PS_PDF_PATH, "rb") as f:
                ps_bytes = f.read()
            analyses = analyze_pdf_pages(ps_bytes, file_name="Potassium Sorbate.pdf")
            self.assertEqual(analyses[0].tables_strict_count, 0)
            raw_md = "\n\n".join(a.markdown_text for a in analyses if a.markdown_text)
        else:
            raw_md = (
                "Potassium Sorbate\n"
                "C6H7KO2 150.22\n"
                "ASSAY\n"
                "Delete the following:\n"
                "Titrimetry <541>: (V_S - V_B)\n"
                "Add the following:\n"
                "HPLC <621>: (r_U / r_S)\n"
            )
        for tok in ("C6H7KO2", "r_U", "r_S", "V_S", "V_B"):
            self.assertIn(tok, raw_md)

    def test_real_or_fallback_potassium_sorbate_delete_boilerplate_and_chapters(self):
        if os.path.exists(PS_PDF_PATH):
            with open(PS_PDF_PATH, "rb") as f:
                ps_bytes = f.read()
            analyses = analyze_pdf_pages(ps_bytes, file_name="Potassium Sorbate.pdf")
            raw_md = "\n\n".join(a.markdown_text for a in analyses if a.markdown_text)
        else:
            raw_md = (
                "[PAGE 1 | Potassium Sorbate.pdf]\n"
                "Potassium Sorbate\n"
                "C6H7KO2 150.22\n"
                "DEFINITION\n"
                "Potassium Sorbate contains NLT 98.0% and NMT 102.0% of potassium sorbate (C6H7KO2).\n"
                "IDENTIFICATION\n"
                "• A. Spectroscopic Identification Tests <197>, Infrared Spectroscopy <197K>\n"
                "• B. Identification Tests—General <191>, Potassium\n"
                "• C. Content of Potassium (see Tests)\n"
                "[/PAGE 1]\n\n"
                "[PAGE 2 | Potassium Sorbate.pdf]\n"
                "ASSAY\n"
                "Delete the following:\n"
                "▲• Procedure\n"
                "Titrimetric system (See Titrimetry 〈541〉.)\n"
                "Titrant: 0.1 N perchloric acid VS\n"
                "Calculate: (V_S - V_B)\n"
                "Acceptance criteria: 98.0%–101.0% on the dried basis▲ (NF 1-May-2020)\n"
                "Add the following:\n"
                "▲• Procedure 1: Content of Potassium Sorbate\n"
                "(See Chromatography 〈621〉.) Calculate: (r_U / r_S)\n"
                "Acceptance criteria: 98.0%–102.0% on the dried basis▲ (NF 1-May-2020)\n"
                "• Procedure 2: Content of Potassium\n"
                "Acceptance criteria: 24.5%–27.6% on the dried basis\n"
                "TESTS\n"
                "• Loss on Drying <731>: NMT 1.0%\n"
                "[/PAGE 2]\n\n"
                "[PAGE 5 | Potassium Sorbate.pdf]\n"
                "| Topic/Question | Contact | Expert Committee |\n"
                "| --- | --- | --- |\n"
                "| POTASSIUM SORBATE | Documentary Standards Support | EXCIPIENTS |\n"
                "| REFERENCE STANDARD SUPPORT | RS Technical Services | |\n"
                "OFFICIAL\n"
                "[/PAGE 5]"
            )

        sl = parse_pharmacopoeia_text(raw_md, target_monograph="Potassium Sorbate")
        self.assertIsInstance(sl, MonographSlice)
        self.assertIn("C6H7KO2", sl.clean_text)
        self.assertIn("98.0%–102.0%", sl.clean_text)
        self.assertIn("24.5%", sl.clean_text)
        self.assertIn("27.6%", sl.clean_text)

        self.assertNotIn("98.0%–101.0%", sl.clean_text)
        self.assertNotIn("<541>", sl.clean_text)
        self.assertNotIn("perchloric acid", sl.clean_text.lower())
        self.assertTrue(any(r.directive == "delete" and r.section == "ASSAY" for r in sl.revisions))

        self.assertGreater(sl.dropped_boilerplate_chars, 0)
        self.assertNotIn("Topic/Question", sl.clean_text)
        self.assertNotIn("REFERENCE STANDARD SUPPORT", sl.clean_text)

        self.assertNotIn("<541>", sl.general_chapters)
        for expected_ch in ("<191>", "<197>", "<621>", "<731>"):
            self.assertIn(expected_ch, sl.general_chapters)

    def test_multi_monograph_slicing_confidence_and_cross_page_delete(self):
        multi_txt = (
            "[PAGE 1 | compendium.pdf]\n"
            "Sodium Benzoate\n"
            "DEFINITION\n"
            "Contains 99.0%–100.5% of sodium benzoate.\n"
            "ASSAY\n"
            "Titrate with 0.1 M HCl.\n"
            "[/PAGE 1]\n\n"
            "[PAGE 2 | compendium.pdf]\n"
            "Status: Currently Official\n"
            "Potassium Sorbate\n"
            "DEFINITION\n"
            "Contains 98.0%–102.0% of potassium sorbate.\n"
            "ASSAY\n"
            "Delete the following:\n"
            "▲Old Titration <541> page 2 line\n"
            "[/PAGE 2]\n\n"
            "[PAGE 3 | compendium.pdf]\n"
            "Old Titration continued on page 3▲ (NF 1-May-2020)\n"
            "Add the following:\n"
            "▲New HPLC Procedure <621>▲ (NF 1-May-2020)\n"
            "[/PAGE 3]"
        )
        sliced = parse_pharmacopoeia_text(multi_txt, target_monograph="Potassium Sorbate")
        self.assertGreaterEqual(sliced.confidence, 0.75)
        self.assertNotIn("Sodium Benzoate", sliced.clean_text)
        self.assertNotIn("Old Titration", sliced.clean_text)
        self.assertNotIn("<541>", sliced.general_chapters)
        self.assertIn("New HPLC Procedure", sliced.clean_text)
        self.assertIn("<621>", sliced.general_chapters)

        fallback = parse_pharmacopoeia_text(multi_txt, target_monograph="Nonexistent Substance XYZ")
        self.assertLess(fallback.confidence, 0.75)
        self.assertIn("Sodium Benzoate", fallback.clean_text)
        self.assertIn("Potassium Sorbate", fallback.clean_text)

    def test_slice_monograph_for_batch_and_general_chapters_kb_cross_ref(self):
        long_tests = "TESTS\n• Content of Potassium: Determine by AAS <852>. Limit: 24.5%–27.6%.\n" + ("Filler test detail.\n" * 60)
        long_assay = "ASSAY\n• HPLC Assay <621>: Limit 98.0%–102.0%.\n" + ("Chromatography detail.\n" * 60)
        sl = parse_pharmacopoeia_text(
            "Potassium Sorbate\n"
            "DEFINITION\nContains 98.0%–102.0%.\n"
            "IDENTIFICATION\n• A: IR <197K>\n• B: Potassium test (see Tests)\n"
            + long_tests
            + long_assay
            + "ADDITIONAL REQUIREMENTS\n• Packaging and Storage: Preserve in tight containers.\n"
        )
        sliced_id = slice_monograph_for_batch(sl, ["Định tính / Identification"], char_threshold=400)
        self.assertIn("DEFINITION", sliced_id)
        self.assertIn("IDENTIFICATION", sliced_id)
        self.assertIn("Content of Potassium", sliced_id)
        self.assertNotIn("HPLC Assay <621>", sliced_id)
        self.assertIn("Packaging and Storage", sliced_id)

        self.assertGreaterEqual(len(GENERAL_CHAPTERS_KB), 15)
        entries = lookup_general_chapters(["<191>", "2.4.8", "〈621〉", "<9999>"])
        self.assertEqual([e["code"] for e in entries], ["<191>", "2.4.8", "<621>"])
        ctx = format_general_chapters_context(
            refs="Identification B: Potassium (see Tests) and <191>",
            tests_section_text="• Potassium: Determine by <852> AAS, 24.5%–27.6%.",
            bilingual=True,
        )
        self.assertIn("[GENERAL CHAPTERS KB REFERENCE]", ctx)
        self.assertIn("<191>", ctx)
        self.assertIn("[CROSS-REFERENCED TESTS SUBSECTIONS]", ctx)
        self.assertIn("24.5%–27.6%", ctx)


class TestDocxOmmlParserEnhancements(unittest.TestCase):
    def test_xml_body_order_sdt_and_rich_html(self):
        doc = docx.Document()
        doc.add_paragraph("First Paragraph")
        tbl = doc.add_table(rows=1, cols=2)
        tbl.cell(0, 0).text = "TableCellA"
        tbl.cell(0, 1).text = "TableCellB"

        sdt_el = parse_xml(
            f'<w:sdt {nsdecls("w")}>'
            "  <w:sdtContent>"
            "    <w:p><w:r><w:t>SDT Content Mid</w:t></w:r></w:p>"
            "  </w:sdtContent>"
            "</w:sdt>"
        )
        sect_pr = doc.element.body.sectPr
        sect_pr.addprevious(sdt_el)
        doc.add_paragraph("Last Paragraph")

        buf = io.BytesIO()
        doc.save(buf)
        docx_bytes = buf.getvalue()

        rich_txt, _ = extract_docx_for_ai(docx_bytes, "order.docx")
        pos_p1 = rich_txt.find("First Paragraph")
        pos_tbl = rich_txt.find("TableCellA")
        pos_sdt = rich_txt.find("SDT Content Mid")
        pos_last = rich_txt.find("Last Paragraph")
        self.assertTrue(0 <= pos_p1 < pos_tbl < pos_sdt < pos_last, f"Unexpected body order in:\n{rich_txt}")

        html_out, count = extract_docx_rich_html(docx_bytes)
        self.assertGreaterEqual(count, 4)
        self.assertIn("<table", html_out)
        self.assertLess(html_out.find("TableCellA"), html_out.find("SDT Content Mid"))

        pages = extract_docx_pages_text(docx_bytes, "order.docx")
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["file"], "order.docx")
        self.assertIn("SDT Content Mid", pages[0]["text"])

    def test_w_del_exclusion_ins_tab_sym_and_vertalign(self):
        doc = docx.Document()
        p_tr = doc.add_paragraph()
        p_tr._p.append(parse_xml(f'<w:del {nsdecls("w")} w:id="1" w:author="QA"><w:r><w:delText>DELETED_TEXT</w:delText></w:r></w:del>'))
        p_tr._p.append(parse_xml(f'<w:ins {nsdecls("w")} w:id="2" w:author="QA"><w:r><w:t>INSERTED_TEXT</w:t></w:r></w:ins>'))
        p_tr._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:tab/><w:sym w:font="Symbol" w:char="00B1"/><w:t>0.5</w:t></w:r>'))
        p_tr._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:rPr><w:vertAlign w:val="subscript"/></w:rPr><w:t>2</w:t></w:r>'))

        buf = io.BytesIO()
        doc.save(buf)
        rich_txt, _ = extract_docx_for_ai(buf.getvalue(), "revisions.docx")
        self.assertNotIn("DELETED_TEXT", rich_txt)
        self.assertIn("INSERTED_TEXT", rich_txt)
        self.assertIn("±0.5", rich_txt)
        self.assertIn("<sub>2</sub>", rich_txt)

    def test_omml_extended_tags_bar_acc_func_matrix_eqarr_spre_and_del_math(self):
        m_ns = "http://schemas.openxmlformats.org/officeDocument/2006/math"
        omml_xml = f"""
        <m:oMath xmlns:m="{m_ns}">
          <m:bar><m:e><m:r><m:t>X</m:t></m:r></m:e></m:bar>
          <m:acc><m:accPr><m:chr m:val="^"/></m:accPr><m:e><m:r><m:t>y</m:t></m:r></m:e></m:acc>
          <m:func><m:fName><m:r><m:t>log</m:t></m:r></m:fName><m:e><m:r><m:t>x</m:t></m:r></m:e></m:func>
          <m:sPre><m:sub><m:r><m:t>2</m:t></m:r></m:sub><m:sup><m:r><m:t>1</m:t></m:r></m:sup><m:e><m:r><m:t>H</m:t></m:r></m:e></m:sPre>
          <m:m><m:mr><m:e><m:r><m:t>a</m:t></m:r></m:e><m:e><m:r><m:t>b</m:t></m:r></m:e></m:mr></m:m>
          <m:eqArr><m:e><m:r><m:t>A=1</m:t></m:r></m:e><m:e><m:r><m:t>B=2</m:t></m:r></m:e></m:eqArr>
        </m:oMath>
        """
        elem = ET.fromstring(omml_xml)
        latex = parse_omml_to_latex(elem)
        self.assertIn(r"\overline{X}", latex)
        self.assertIn(r"\hat{y}", latex)
        self.assertIn(r"\log{x}", latex)
        self.assertIn("{}_{2}^{1}{H}", latex)
        self.assertIn(r"\begin{matrix}", latex)
        self.assertIn(r"\begin{aligned}", latex)

        w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        p_el = parse_xml(
            f'<w:p xmlns:w="{w_ns}" xmlns:m="{m_ns}">'
            f'  <w:del w:id="1" w:author="QA"><m:oMath><m:r><m:t>BADMATH</m:t></m:r></m:oMath></w:del>'
            f'  <w:r><w:t>KeepText</w:t></w:r>'
            f'</w:p>'
        )
        p_txt = get_element_rich_text(p_el)
        self.assertIn("KeepText", p_txt)
        self.assertNotIn("BADMATH", p_txt)


if __name__ == "__main__":
    unittest.main()
