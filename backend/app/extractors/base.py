"""Shared extractor types, errors and Markdown link helpers."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Literal

FileKind = Literal["pdf", "docx"]
NaiveStrategy = Literal["plain_text", "flat_url_list", "raster"]

#: Heading the naive pipeline puts above its disconnected URL list.
FLAT_URL_MARKER = "Links found in document:"


class ExtractionError(Exception):
    """Base class for extraction failures (mapped to HTTP 422)."""


class UnsupportedFileTypeError(ExtractionError):
    """The upload is not a PDF or DOCX (mapped to HTTP 415)."""


class CorruptedFileError(ExtractionError):
    """The upload claims to be a PDF/DOCX but cannot be parsed."""


@dataclass(frozen=True, slots=True)
class ExtractedLink:
    """A URI embedded in the source file plus the text it is anchored on."""

    uri: str
    anchor_text: str
    page: int | None = None


@dataclass(slots=True)
class HybridExtraction:
    """Output of the dual-stream extractor: link-hydrated Markdown + raw links."""

    markdown: str
    links: list[ExtractedLink]
    unbound_uris: list[str] = field(default_factory=list)

    @property
    def uris(self) -> list[str]:
        """Distinct URIs in first-seen order."""
        return list(dict.fromkeys(link.uri for link in self.links))


@dataclass(slots=True)
class NaiveExtraction:
    """Flattened input of the naive pipeline (no URI <-> anchor binding)."""

    strategy: NaiveStrategy
    text: str
    images: tuple[bytes, ...] = ()
    raw_urls: tuple[str, ...] = ()
    #: What a VLM could read from the pixels (mock backend only; contains no URIs).
    vision_fallback_text: str = ""


@dataclass(frozen=True, slots=True)
class Segment:
    """A run of text with an optional hyperlink target."""

    text: str
    uri: str | None = None
    bold: bool = False


def format_markdown_link(label: str, uri: str) -> str:
    """Render ``[label](uri)``; URIs with spaces/parentheses use ``<...>`` destinations."""
    label = label.replace("[", "\\[").replace("]", "\\]")
    dest = f"<{uri}>" if re.search(r"[\s()<>]", uri) else uri
    return f"[{label}]({dest})"


def segments_to_markdown(segments: list[Segment]) -> str:
    """Merge adjacent same-URI segments and emit inline Markdown links."""
    merged: list[Segment] = []
    for seg in segments:
        if merged and merged[-1].uri == seg.uri:
            merged[-1] = Segment(merged[-1].text + seg.text, seg.uri, merged[-1].bold and seg.bold)
        else:
            merged.append(seg)
    out: list[str] = []
    for seg in merged:
        core = seg.text.strip()
        if seg.uri is None or not core:
            out.append(seg.text)
            continue
        lead = seg.text[: len(seg.text) - len(seg.text.lstrip())]
        trail = seg.text[len(seg.text.rstrip()) :]
        out.append(f"{lead}{format_markdown_link(core, seg.uri)}{trail}")
    return "".join(out).strip()


def detect_file_kind(data: bytes, filename: str | None, content_type: str | None) -> FileKind:
    """Sniff magic bytes; raise Unsupported/Corrupted errors appropriately."""
    name = (filename or "").lower()
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile as exc:
            raise CorruptedFileError("The uploaded archive is corrupted.") from exc
        if "word/document.xml" in names:
            return "docx"
        raise UnsupportedFileTypeError("Only PDF and DOCX files are supported.")
    if name.endswith((".pdf", ".docx")) or (content_type or "") == "application/pdf":
        raise CorruptedFileError("The file looks corrupted (content does not match its type).")
    raise UnsupportedFileTypeError("Only PDF and DOCX files are supported.")
