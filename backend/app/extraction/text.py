"""Page text from a PDF's own text layer. Scans yield nothing until OCR (milestone 4)."""

from pathlib import Path

from pypdf import PdfReader


def page_texts(path: Path) -> list[str]:
    return [page.extract_text() or "" for page in PdfReader(path).pages]
