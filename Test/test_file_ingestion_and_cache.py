# -*- coding: utf-8 -*-
"""
Offline Tests for File Ingestion (prepare_file_for_ai) and Cache Utils (core/cache_utils.py)
(Milestone 1.7: CORE-012, CORE-019).
100% offline using BytesIO and TemporaryDirectory().
"""

import base64
import io
import os
import struct
import sys
import tempfile
import unittest
import zlib
from unittest.mock import patch

import docx
import fitz

from core.cache_utils import clean_print_cache, get_safe_cache_path
from core.doc_processor import prepare_file_for_ai
from core.processing.file_ingestion import (
    extract_pdf_pages_text,
    inspect_pdf_content,
    render_pdf_pages_to_images,
)


class _FakeUpload:
    def __init__(self, name: str, data: bytes):
        self.name = name
        self._buf = io.BytesIO(data)

    def seek(self, pos: int):
        return self._buf.seek(pos)

    def read(self) -> bytes:
        return self._buf.read()


def _make_minimal_png_bytes() -> bytes:
    """Create a valid 1x1 RGB PNG in memory without Pillow."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data))
            + tag
            + data
            + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack("!IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


class TestPrepareFileForAI(unittest.TestCase):
    def test_corrupt_docx_raises_value_error_and_never_falls_back_to_text_plain(self):
        corrupt = _FakeUpload("corrupt_sop.docx", b"PK\x03\x04this_is_not_a_valid_docx_archive")
        with self.assertRaises(ValueError) as ctx:
            prepare_file_for_ai([corrupt])
        self.assertIn("corrupt_sop.docx", str(ctx.exception))

    def test_docx_recursive_tables_headers_footers_and_embedded_images(self):
        doc = docx.Document()
        doc.sections[0].header.paragraphs[0].text = "HEADER-SOP-001"
        doc.sections[0].footer.paragraphs[0].text = "FOOTER-PAGE-REF"
        doc.add_paragraph("Body paragraph content")

        outer_tbl = doc.add_table(rows=1, cols=2)
        outer_tbl.cell(0, 0).text = "Outer Cell"
        nested_tbl = outer_tbl.cell(0, 1).add_table(rows=1, cols=1)
        nested_tbl.cell(0, 0).text = "Nested Cell Value"

        png_bytes = _make_minimal_png_bytes()
        doc.add_picture(io.BytesIO(png_bytes))

        buf = io.BytesIO()
        doc.save(buf)

        items = prepare_file_for_ai([_FakeUpload("sample.docx", buf.getvalue())])
        self.assertGreaterEqual(len(items), 2)

        text_item = items[0]
        self.assertEqual(text_item["file_name"], "sample.docx")
        self.assertEqual(text_item["mime_type"], "text/plain")
        extracted_text = base64.b64decode(text_item["data"]).decode("utf-8")
        self.assertIn("HEADER-SOP-001", extracted_text)
        self.assertIn("Body paragraph content", extracted_text)
        self.assertIn("Outer Cell", extracted_text)
        self.assertIn("Nested Cell Value", extracted_text)
        self.assertIn("FOOTER-PAGE-REF", extracted_text)

        img_items = [it for it in items[1:] if it["mime_type"] == "image/png"]
        self.assertEqual(len(img_items), 1)
        self.assertTrue(img_items[0]["file_name"].startswith("sample.docx::"))
        self.assertEqual(base64.b64decode(img_items[0]["data"]), png_bytes)

    def test_jpg_normalized_to_image_jpeg(self):
        items = prepare_file_for_ai([_FakeUpload("scan_page.JPG", b"\xff\xd8\xff\xe0dummy")])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["mime_type"], "image/jpeg")

    def test_pymupdf_text_extraction_scanned_pdf_detection_and_page_rendering(self):
        # 1. Text PDF (>= 40 chars)
        text_doc = fitz.open()
        p1 = text_doc.new_page()
        p1.insert_text((72, 72), "USP Monograph Potassium Sorbate Assay 98.0% - 102.0% Loss on drying NMT 1.0%")
        text_pdf_bytes = text_doc.tobytes()
        text_doc.close()

        info_text = inspect_pdf_content(text_pdf_bytes)
        self.assertFalse(info_text["is_scanned"])
        self.assertEqual(info_text["page_count"], 1)
        self.assertIn("Potassium Sorbate", info_text["text"])

        pages = extract_pdf_pages_text(text_pdf_bytes, file_name="usp.pdf")
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["file"], "usp.pdf")
        self.assertIn("Assay", pages[0]["text"])

        # Default prepare_file_for_ai keeps application/pdf for Gemini multimodal
        raw_items = prepare_file_for_ai([_FakeUpload("usp.pdf", text_pdf_bytes)])
        self.assertEqual(len(raw_items), 1)
        self.assertEqual(raw_items[0]["mime_type"], "application/pdf")

        # extract_pdf_text=True uses PyMuPDF to return text/plain for text PDF
        txt_items = prepare_file_for_ai([_FakeUpload("usp.pdf", text_pdf_bytes)], extract_pdf_text=True)
        self.assertEqual(len(txt_items), 1)
        self.assertEqual(txt_items[0]["mime_type"], "text/plain")
        self.assertIn("Potassium Sorbate", base64.b64decode(txt_items[0]["data"]).decode("utf-8"))

        # 2. Scanned PDF (< 40 chars text) -> detected as scanned and rendered to PNG without easyocr
        scan_doc = fitz.open()
        for _ in range(2):
            scan_doc.new_page()
        scan_pdf_bytes = scan_doc.tobytes()
        scan_doc.close()

        info_scan = inspect_pdf_content(scan_pdf_bytes)
        self.assertTrue(info_scan["is_scanned"])
        self.assertEqual(info_scan["page_count"], 2)

        rendered = render_pdf_pages_to_images(scan_pdf_bytes, max_pages=6, dpi=100, file_name="scan.pdf")
        self.assertEqual(len(rendered), 2)
        self.assertEqual(rendered[0]["mime_type"], "image/png")
        self.assertTrue(base64.b64decode(rendered[0]["data"]).startswith(b"\x89PNG"))

        with patch.dict(sys.modules, {"easyocr": None}):
            scan_items = prepare_file_for_ai([_FakeUpload("scan.pdf", scan_pdf_bytes)], extract_pdf_text=True)
        self.assertEqual(len(scan_items), 2)
        self.assertTrue(all(it["mime_type"] == "image/png" for it in scan_items))
        self.assertEqual(scan_items[0]["file_name"], "scan.pdf::page_1.png")


class TestCacheUtils(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache_dir = os.path.abspath(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_get_safe_cache_path_sanitizes_traversal_win_chars_and_reserved_names(self):
        # Empty / bare traversal rejected
        with self.assertRaises(ValueError):
            get_safe_cache_path(self.cache_dir, "")
        with self.assertRaises(ValueError):
            get_safe_cache_path(self.cache_dir, "..")
        with self.assertRaises(ValueError):
            get_safe_cache_path(self.cache_dir, ".")

        # Directory traversal stripped and contained inside cache_dir
        p_trav = get_safe_cache_path(self.cache_dir, "../../secret/report.docx")
        self.assertEqual(os.path.dirname(p_trav), self.cache_dir)
        self.assertEqual(os.path.basename(p_trav), "report.docx")

        # Windows forbidden & control chars replaced
        p_chars = get_safe_cache_path(self.cache_dir, 'a:b*?"<c>|\x01.docx')
        self.assertEqual(os.path.dirname(p_chars), self.cache_dir)
        name_chars = os.path.basename(p_chars)
        for bad in '<>:"/\\|?*\x01':
            self.assertNotIn(bad, name_chars)

        # Reserved Windows names prefixed
        for res_name in ("CON.docx", "NUL.pdf", "COM1.txt", "LPT9.docx"):
            p_res = get_safe_cache_path(self.cache_dir, res_name)
            self.assertTrue(os.path.basename(p_res).startswith("_"), f"Expected _ prefix for {res_name}")

    def test_get_safe_cache_path_appends_counter_on_locked_target(self):
        locked_target = os.path.join(self.cache_dir, "print_doc.docx")
        with open(locked_target, "wb") as f:
            f.write(b"locked")

        real_open = open

        def fake_open(path, mode="r", *args, **kwargs):
            if os.path.abspath(path) == os.path.abspath(locked_target) and mode == "r+b":
                raise PermissionError("File locked by Word")
            return real_open(path, mode, *args, **kwargs)

        with patch("builtins.open", side_effect=fake_open):
            alt = get_safe_cache_path(self.cache_dir, "print_doc.docx")

        self.assertEqual(os.path.basename(alt), "print_doc (1).docx")

    def test_clean_print_cache_enforces_count_and_100mb_byte_cap_and_skips_locked(self):
        # 1. File count + byte cap eviction (oldest first)
        for idx in range(5):
            fp = os.path.join(self.cache_dir, f"f_{idx}.docx")
            with open(fp, "wb") as f:
                f.write(b"x" * 10)
            os.utime(fp, (1_700_000_000 + idx * 10, 1_700_000_000 + idx * 10))

        summary = clean_print_cache(max_files=10, max_bytes=25, cache_dir=self.cache_dir)
        self.assertEqual(summary["removed"], 3)
        self.assertEqual(summary["remaining_files"], 2)
        self.assertEqual(summary["remaining_bytes"], 20)
        self.assertEqual(sorted(os.listdir(self.cache_dir)), ["f_3.docx", "f_4.docx"])

        # 2. Default max_bytes is 100 MB (check signature default)
        import inspect
        sig = inspect.signature(clean_print_cache)
        self.assertEqual(sig.parameters["max_bytes"].default, 100 * 1024 * 1024)

        # 3. Locked file skipped gracefully
        real_remove = os.remove

        def fake_remove(p):
            if os.path.basename(p) == "f_3.docx":
                raise PermissionError("Locked")
            return real_remove(p)

        with patch("core.cache_utils.os.remove", side_effect=fake_remove):
            summary2 = clean_print_cache(max_files=0, max_bytes=0, cache_dir=self.cache_dir)
        self.assertEqual(summary2["removed"], 1)
        self.assertEqual(summary2["remaining_files"], 1)
        self.assertTrue(os.path.exists(os.path.join(self.cache_dir, "f_3.docx")))


if __name__ == "__main__":
    unittest.main()
