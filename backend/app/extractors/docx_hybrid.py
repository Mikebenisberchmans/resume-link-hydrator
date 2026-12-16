"""DOCX extraction: resolve ``<w:hyperlink r:id>`` against the owning part's relationships."""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.extractors.base import (
    CorruptedFileError,
    ExtractedLink,
    HybridExtraction,
    Segment,
    segments_to_markdown,
)

_CONTAINERS = {
    qn(t) for t in ("w:ins", "w:smartTag", "w:sdt", "w:sdtContent", "w:customXml", "w:moveTo")
}
_HYPERLINK_FIELD_RE = re.compile(r'HYPERLINK\s+(?!\\l)"([^"]+)"')


@dataclass(slots=True)
class _Field:
    instr: str = ""
    in_result: bool = False
    uri: str | None = None


@dataclass(slots=True)
class _ParaWalker:
    rels: Any
    segments: list[Segment] = field(default_factory=list)
    stack: list[_Field] = field(default_factory=list)

    def walk(self, element: Any, uri: str | None = None) -> None:
        for child in element:
            tag = child.tag
            if tag == qn("w:hyperlink"):
                rid = child.get(qn("r:id"))
                target = None
                if rid is not None and rid in self.rels and self.rels[rid].is_external:
                    target = str(self.rels[rid].target_ref)
                self.walk(child, target or uri)
            elif tag == qn("w:fldSimple"):
                m = _HYPERLINK_FIELD_RE.search(child.get(qn("w:instr")) or "")
                self.walk(child, m.group(1) if m else uri)
            elif tag == qn("w:r"):
                self._run(child, uri)
            elif tag in _CONTAINERS:
                self.walk(child, uri)

    def _run(self, run: Any, uri: str | None) -> None:
        text: list[str] = []
        for node in run:
            if node.tag == qn("w:fldChar"):
                kind = node.get(qn("w:fldCharType"))
                if kind == "begin":
                    self.stack.append(_Field())
                elif kind == "separate" and self.stack:
                    fld = self.stack[-1]
                    fld.in_result = True
                    m = _HYPERLINK_FIELD_RE.search(fld.instr)
                    fld.uri = m.group(1) if m else None
                elif kind == "end" and self.stack:
                    self.stack.pop()
            elif node.tag == qn("w:instrText") and self.stack and not self.stack[-1].in_result:
                self.stack[-1].instr += node.text or ""
            elif node.tag == qn("w:t"):
                text.append(node.text or "")
            elif node.tag in (qn("w:tab"), qn("w:br"), qn("w:cr")):
                text.append(" ")
            elif node.tag == qn("w:noBreakHyphen"):
                text.append("-")
        if not text:
            return
        field_uri = next((f.uri for f in reversed(self.stack) if f.in_result and f.uri), None)
        rpr = run.find(qn("w:rPr"))
        bold_el = rpr.find(qn("w:b")) if rpr is not None else None
        bold = bold_el is not None and bold_el.get(qn("w:val")) not in ("0", "false")
        self.segments.append(Segment("".join(text).replace("\u00a0", " "), uri or field_uri, bold))


def _paragraph_markdown(p: Paragraph) -> tuple[str, list[ExtractedLink]]:
    walker = _ParaWalker(p.part.rels)
    walker.walk(p._p)
    segs = walker.segments
    text = segments_to_markdown(segs)
    links = [
        ExtractedLink(s.uri, s.text.strip(), None)
        for s in segs
        if s.uri is not None and s.text.strip()
    ]
    if not text:
        return "", links
    style = (p.style.name if p.style is not None and p.style.name else "") or ""
    heading = re.match(r"Heading\s*(\d)", style)
    ppr = p._p.pPr
    if style == "Title":
        return f"# {text}", links
    if heading:
        return f"{'#' * min(int(heading.group(1)) + 1, 6)} {text}", links
    if style.startswith("List") or (ppr is not None and ppr.numPr is not None):
        return f"- {text}", links
    if all(s.bold for s in segs if s.text.strip()):
        return f"**{text}**", links
    return text, links


def _iter_paragraphs(element: Any, parent: Any) -> Iterator[Paragraph]:
    for child in element.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, parent)
        elif child.tag == qn("w:tbl"):
            table = Table(child, parent)
            seen: set[int] = set()
            for row in table.rows:
                for cell in row.cells:
                    if id(cell._tc) in seen:
                        continue
                    seen.add(id(cell._tc))
                    yield from _iter_paragraphs(cell._tc, cell)


def extract_docx_hybrid(data: bytes) -> HybridExtraction:
    """Extract Markdown with inline ``[anchor](uri)`` links from a DOCX file."""
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise CorruptedFileError("The DOCX could not be opened (corrupted file).") from exc
    lines: list[str] = []
    links: list[ExtractedLink] = []

    def consume(paragraphs: Iterator[Paragraph]) -> None:
        for p in paragraphs:
            md, found = _paragraph_markdown(p)
            links.extend(found)
            if md:
                lines.append(md)

    try:
        for section in doc.sections:
            if not section.header.is_linked_to_previous:
                consume(_iter_paragraphs(section.header._element, section.header))
        consume(_iter_paragraphs(doc.element.body, doc))
    except Exception as exc:
        raise CorruptedFileError("The DOCX is corrupted and could not be read.") from exc
    return HybridExtraction("\n".join(lines).strip(), links, [])
