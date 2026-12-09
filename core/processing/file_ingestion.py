# -*- coding: utf-8 -*-
"""
Document ingestion utilities:
- PyMuPDF (fitz) PDF text extraction, scanned-PDF detection, and page image rendering
- DOCX rich extraction (nested tables, headers/footers, OMML formulas, embedded images)
- Base64 payload preparation for AI models
"""

import base64
import logging

import fitz

from core.processing.docx_omml_parser import extract_docx_for_ai

logger = logging.getLogger(__name__)


def inspect_pdf_content(pdf_bytes: bytes, text_threshold: int = 40) -> dict:
    """Extract per-page text from PDF bytes using PyMuPDF (fitz) and detect scanned PDFs."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        page_texts = [(page.get_text("text") or "") for page in doc]
        full_text = "\n".join(page_texts).strip()
        return {
            "page_count": len(doc),
            "page_texts": page_texts,
            "text": full_text,
            "is_scanned": len(full_text) < text_threshold,
        }
    finally:
        doc.close()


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
) -> list[dict]:
    """Render PDF pages to PNG base64 payloads using PyMuPDF (fitz) without OCR overhead."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    rendered: list[dict] = []
    try:
        limit = min(max_pages, len(doc)) if max_pages and max_pages > 0 else len(doc)
        for page_idx in range(limit):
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


def prepare_file_for_ai(uploaded_files, extract_pdf_text: bool = False):
    """
    Chuyển đổi file tải lên sang định dạng Base64 cho AI API.
    - PDF: mặc định giữ nguyên application/pdf (hỗ trợ Gemini multimodal/Files API);
      tùy chọn extract_pdf_text=True dùng PyMuPDF (fitz) tách text hoặc render ảnh khi là PDF scan.
    - DOCX: trích xuất văn bản, bảng lồng nhau, header/footer, công thức OMML và ảnh nhúng.
    - Ảnh (.png, .jpg/.jpeg, .webp, .gif): chuẩn hóa MIME (.jpg -> image/jpeg).
    """
    if not uploaded_files:
        return []
    if not isinstance(uploaded_files, list):
        uploaded_files = [uploaded_files]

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
                if extract_pdf_text:
                    pdf_info = inspect_pdf_content(file_bytes)
                    if not pdf_info["is_scanned"]:
                        file_bytes = pdf_info["text"].encode("utf-8")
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
                    docx_text, embedded_images = extract_docx_for_ai(file_bytes, file.name)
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
