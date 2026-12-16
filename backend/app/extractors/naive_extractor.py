"""Simulates the flawed startup pipeline: text/pixels only, annotation layer discarded."""

from __future__ import annotations

import io

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT

from app.extractors.base import (
    FLAT_URL_MARKER,
    CorruptedFileError,
    ExtractionError,
    FileKind,
    NaiveExtraction,
    NaiveStrategy,
)
from app.extractors.pdf_hybrid import _open_pdf


def _pdf(data: bytes, strategy: NaiveStrategy) -> NaiveExtraction:
    doc = _open_pdf(data)
    try:
        # ``get_text("text")`` returns bare words: "GitHub", "Live Demo" with zero URIs.
        text = "\n".join(str(page.get_text("text")) for page in doc)
        urls = tuple(
            dict.fromkeys(
                str(link["uri"]).strip()
                for page in doc
                for link in page.get_links()
                if link.get("uri")
            )
        )
        if strategy == "raster":
            images = tuple(page.get_pixmap(dpi=150).tobytes("png") for page in doc)
            return NaiveExtraction("raster", "", images, (), vision_fallback_text=text)
    except Exception as exc:
        raise CorruptedFileError("The PDF is corrupted and could not be read.") from exc
    finally:
        doc.close()
    if strategy == "flat_url_list":
        text = f"{text.rstrip()}\n\n{FLAT_URL_MARKER}\n" + "\n".join(urls)
        return NaiveExtraction("flat_url_list", text, (), urls)
    return NaiveExtraction("plain_text", text)


def _docx(data: bytes, strategy: NaiveStrategy) -> NaiveExtraction:
    if strategy == "raster":
        raise ExtractionError("The 'raster' strategy only supports PDF uploads.")
    try:
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            parts.extend(c.text for row in table.rows for c in row.cells)
        urls = tuple(
            dict.fromkeys(
                str(r.target_ref) for r in doc.part.rels.values() if r.reltype == RT.HYPERLINK
            )
        )
    except Exception as exc:
        raise CorruptedFileError("The DOCX is corrupted and could not be read.") from exc
    text = "\n".join(parts)
    if strategy == "flat_url_list":
        return NaiveExtraction(
            "flat_url_list", f"{text}\n\n{FLAT_URL_MARKER}\n" + "\n".join(urls), (), urls
        )
    return NaiveExtraction("plain_text", text)


def extract_naive(data: bytes, kind: FileKind, strategy: NaiveStrategy) -> NaiveExtraction:
    """Flatten a document the way a typical (broken) resume parser does."""
    return _pdf(data, strategy) if kind == "pdf" else _docx(data, strategy)
