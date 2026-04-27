"""
Smart Quiz — File Extraction Utilities

Supported formats:
  .pdf   → PyPDF2
  .png / .jpg / .jpeg → pytesseract (OCR)
  .txt   → raw UTF-8 decode
"""

import io
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Maximum characters we send to the AI to stay within token limits
MAX_EXTRACTED_CHARS = 4000


def extract_text_from_file(uploaded_file, filename: str) -> str:
    """
    Dispatch to the correct extractor based on file extension.

    Args:
        uploaded_file: Django InMemoryUploadedFile / TemporaryUploadedFile
        filename:      lower-cased original filename (used for routing)

    Returns:
        Extracted text string (may be empty on failure).
    """
    filename = filename.lower()

    if filename.endswith(".pdf"):
        text = _extract_pdf(uploaded_file)
    elif filename.endswith((".png", ".jpg", ".jpeg")):
        text = _extract_image(uploaded_file)
    elif filename.endswith(".txt"):
        text = _extract_text(uploaded_file)
    else:
        logger.warning("Unsupported file type for extraction: %s", filename)
        text = ""

    # Trim to avoid overloading the AI model's context window
    return text.strip()[:MAX_EXTRACTED_CHARS]


# ─── Private extractors ───────────────────────────────────────────────────────

def _extract_pdf(uploaded_file) -> str:
    """Extract all text from a PDF using PyPDF2."""
    try:
        import PyPDF2  # type: ignore
    except ImportError:
        logger.error("PyPDF2 is not installed. Run: pip install PyPDF2")
        return ""

    text_parts: list[str] = []
    try:
        file_bytes = uploaded_file.read()
        reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))

        for page_num, page in enumerate(reader.pages):
            try:
                page_text = page.extract_text() or ""
                text_parts.append(page_text)
            except Exception as e:
                logger.warning("Could not extract page %d from PDF: %s", page_num, e)
                continue

        extracted = "\n".join(text_parts)
        logger.debug("PDF extraction: %d chars from %d pages.", len(extracted), len(reader.pages))
        return extracted

    except Exception as e:
        logger.error("PDF extraction failed: %s", e)
        return ""


def _extract_image(uploaded_file) -> str:
    """Extract text from an image using pytesseract OCR."""
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except ImportError:
        logger.error(
            "pytesseract / Pillow not installed. "
            "Run: pip install pytesseract Pillow  "
            "and install Tesseract-OCR on your OS."
        )
        return ""

    try:
        file_bytes = uploaded_file.read()
        image = Image.open(io.BytesIO(file_bytes))
        extracted = pytesseract.image_to_string(image)
        logger.debug("Image OCR extraction: %d chars.", len(extracted))
        return extracted

    except Exception as e:
        logger.error("Image OCR extraction failed: %s", e)
        return ""


def _extract_text(uploaded_file) -> str:
    """Read a plain-text file, trying UTF-8 then latin-1 as fallback."""
    try:
        raw = uploaded_file.read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1", errors="replace")
        logger.debug("Text extraction: %d chars.", len(text))
        return text

    except Exception as e:
        logger.error("Text file extraction failed: %s", e)
        return ""