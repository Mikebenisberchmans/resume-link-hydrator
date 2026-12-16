"""Document extractors (hybrid link-safe and naive)."""

from __future__ import annotations

from app.extractors.base import FileKind, HybridExtraction, NaiveExtraction, NaiveStrategy
from app.extractors.docx_hybrid import extract_docx_hybrid
from app.extractors.naive_extractor import extract_naive
from app.extractors.pdf_hybrid import extract_pdf_hybrid


def extract_hybrid(data: bytes, kind: FileKind) -> HybridExtraction:
    """Dispatch to the PDF or DOCX dual-stream extractor."""
    return extract_pdf_hybrid(data) if kind == "pdf" else extract_docx_hybrid(data)


__all__ = ["FileKind", "NaiveExtraction", "NaiveStrategy", "extract_hybrid", "extract_naive"]
