"""Deterministic dual-stream PDF extraction with spatial link binding (PyMuPDF).

Stage 1  extract text spans (with per-character boxes) **and** URI link annotations;
         order lines into reading order (gutter-based column detection).
Stage 2  bind each annotation rectangle to the characters beneath it (overlap ratio, with a
         nearest-neighbour fallback for offset boxes) and hydrate Markdown with
         ``[anchor](uri)`` *before* any LLM sees the document.

``get_text("rawdict")`` is used instead of ``"dict"``: it has the identical block/line/span
structure plus per-character boxes, which are required to anchor links that cover only part
of a span.
"""

from __future__ import annotations

import itertools
import math
import re
import statistics
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

import pymupdf as fitz

from app.extractors.base import (
    CorruptedFileError,
    ExtractedLink,
    HybridExtraction,
    Segment,
    segments_to_markdown,
)

Rect = tuple[float, float, float, float]

MIN_GUTTER_WIDTH = 10.0
OVERLAP_THRESHOLD = 0.5
NEAREST_TOLERANCE = 6.0
_TEXT_FLAGS = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_MEDIABOX_CLIP
_BULLET_RE = re.compile(r"^\s*(?:[•●▪■◦‣∙]\s*|[-*–·]\s+)")
_BULLET_GLYPHS = set("•●▪■◦‣∙-*–·")


@dataclass(frozen=True, slots=True)
class Char:
    uid: int
    c: str
    bbox: Rect


@dataclass(frozen=True, slots=True)
class Span:
    bbox: Rect
    size: float
    bold: bool
    chars: tuple[Char, ...]


@dataclass(slots=True)
class Line:
    spans: list[Span]
    page: int

    @property
    def bbox(self) -> Rect:
        return _union([s.bbox for s in self.spans])

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def max_size(self) -> float:
        return max(s.size for s in self.spans)

    @property
    def all_bold(self) -> bool:
        return all(s.bold for s in self.spans)


@dataclass(frozen=True, slots=True)
class LinkAnnotation:
    uri: str
    rect: Rect
    page: int


@dataclass(slots=True)
class LinkBinding:
    """Result of binding annotations to characters."""

    char_link: dict[int, int]  # char uid -> index into the annotation list
    anchors: dict[int, str]  # annotation index -> anchor text
    unbound: list[int]  # annotation indices with no text found


# --------------------------------------------------------------------------- geometry
def _union(rects: Sequence[Rect]) -> Rect:
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def _area(r: Rect) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def _overlap_ratio(inner: Rect, outer: Rect) -> float:
    """Intersection area divided by the area of ``inner`` (Intersection-over-Area)."""
    ix = min(inner[2], outer[2]) - max(inner[0], outer[0])
    iy = min(inner[3], outer[3]) - max(inner[1], outer[1])
    area = _area(inner)
    if ix <= 0 or iy <= 0 or area <= 0:
        return 0.0
    return (ix * iy) / area


def _rect_gap(a: Rect, b: Rect) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


# --------------------------------------------------------------------------- stage 1
def _extract_lines(page: Any, page_no: int, uid: Iterator[int]) -> list[Line]:
    raw: dict[str, Any] = page.get_text("rawdict", flags=_TEXT_FLAGS)
    lines: list[Line] = []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for ln in block.get("lines", []):
            spans: list[Span] = []
            for sp in ln.get("spans", []):
                chars = tuple(
                    Char(next(uid), str(ch["c"]), tuple(ch["bbox"]))  # type: ignore[arg-type]
                    for ch in sp.get("chars", [])
                )
                if not any(c.c.strip() for c in chars):
                    continue
                font = str(sp.get("font", "")).lower()
                bold = bool(int(sp.get("flags", 0)) & 16) or "bold" in font
                spans.append(Span(tuple(sp["bbox"]), float(sp["size"]), bold, chars))  # type: ignore[arg-type]
            if spans:
                lines.append(Line(spans, page_no))
    return lines


def _extract_link_annotations(page: Any, page_no: int) -> list[LinkAnnotation]:
    out: list[LinkAnnotation] = []
    for link in page.get_links():
        uri = link.get("uri")
        if not uri:
            continue
        r = link["from"]
        out.append(LinkAnnotation(str(uri).strip(), (r.x0, r.y0, r.x1, r.y1), page_no))
    return out


def _has_run(lines: Sequence[Line], n: int) -> bool:
    """True if ``n`` vertically consecutive lines exist (a real column, not stray dates)."""
    if len(lines) < n:
        return False
    ordered = sorted(lines, key=lambda ln: ln.y0)
    med_h = statistics.median(ln.height for ln in ordered) or 1.0
    run = 1
    for prev, cur in itertools.pairwise(ordered):
        run = run + 1 if cur.y0 - prev.y1 <= med_h else 1
        if run >= n:
            return True
    return False


def _find_gutters(lines: Sequence[Line], page_width: float) -> list[float]:
    """x-positions of vertical gutters separating real text columns."""
    n = len(lines)
    if n < 8:
        return []
    x_min = min(ln.x0 for ln in lines)
    nbins = math.ceil(max(ln.x1 for ln in lines) - x_min) + 1
    cover = [0] * nbins
    for ln in lines:
        for k in range(int(ln.x0 - x_min), min(nbins, math.ceil(ln.x1 - x_min))):
            cover[k] += 1
    thresh = max(2, int(0.15 * n))
    gutters: list[float] = []
    start: int | None = None
    for i, cnt in enumerate([*cover, n + 1]):
        if cnt <= thresh:
            start = i if start is None else start
            continue
        if start is not None:
            a, b = x_min + start, x_min + i
            start = None
            if b - a < MIN_GUTTER_WIDTH or a <= x_min or b >= x_min + nbins - 1:
                continue
            left = [ln for ln in lines if ln.x1 <= a + 1]
            right = [ln for ln in lines if ln.x0 >= b - 1]
            wide_enough = all(
                statistics.median(ln.width for ln in side) >= 0.18 * page_width
                for side in (left, right)
                if side
            )
            if left and right and wide_enough and _has_run(left, 3) and _has_run(right, 3):
                gutters.append((a + b) / 2)
    return gutters


def _group_rows(lines: Sequence[Line]) -> list[list[Line]]:
    rows: list[list[Line]] = []
    for ln in sorted(lines, key=lambda x: (x.y0 + x.y1) / 2):
        if rows:
            top = min(x.y0 for x in rows[-1])
            bottom = max(x.y1 for x in rows[-1])
            overlap = min(bottom, ln.y1) - max(top, ln.y0)
            if overlap > 0.5 * min(bottom - top, ln.height):
                rows[-1].append(ln)
                continue
        rows.append([ln])
    return rows


def _merge_rows(lines: Sequence[Line]) -> list[Line]:
    """Merge fragments that share a baseline (e.g. ``GitHub | Live Demo``) into one line."""
    merged: list[Line] = []
    for row in _group_rows(lines):
        spans = sorted((s for ln in row for s in ln.spans), key=lambda s: s.bbox[0])
        merged.append(Line(spans, row[0].page))
    return merged


def order_lines(lines: list[Line], page_width: float) -> list[Line]:
    """Return ``lines`` in reading order, handling multi-column layouts.

    Gutters are found from x-coverage; lines straddling a gutter (titles, summaries) act as
    band separators, and each band is read column-by-column, row-by-row.
    """
    if not lines:
        return []
    gutters = _find_gutters(lines, page_width)
    if not gutters:
        return _merge_rows(lines)

    def straddles(ln: Line) -> bool:
        return any(ln.x0 < g < ln.x1 for g in gutters)

    def column(ln: Line) -> int:
        cx = (ln.x0 + ln.x1) / 2
        return sum(1 for g in gutters if g < cx)

    ordered: list[Line] = []
    band: list[Line] = []

    def flush() -> None:
        cols: dict[int, list[Line]] = defaultdict(list)
        for ln in band:
            cols[column(ln)].append(ln)
        for idx in sorted(cols):
            ordered.extend(_merge_rows(cols[idx]))
        band.clear()

    for ln in sorted(lines, key=lambda x: (x.y0, x.x0)):
        if straddles(ln):
            flush()
            ordered.append(ln)
        else:
            band.append(ln)
    flush()
    return ordered


# --------------------------------------------------------------------------- stage 2
def _nearest_chars(
    chars: Sequence[tuple[Char, int]], rect: Rect, tol: float, taken: dict[int, int]
) -> list[Char]:
    cands = [
        (_rect_gap(c.bbox, rect), c, li) for c, li in chars if c.c.strip() and c.uid not in taken
    ]
    if not cands:
        return []
    best_d, _, best_line = min(cands, key=lambda t: t[0])
    if best_d > tol:
        return []
    same_line = [(d, c) for d, c, li in cands if li == best_line and d <= tol]
    xsel = [c for _, c in same_line if rect[0] - 1 <= (c.bbox[0] + c.bbox[2]) / 2 <= rect[2] + 1]
    return xsel or [c for d, c in same_line if d <= best_d + 0.5]


def bind_links(
    lines: Sequence[Line],
    links: Sequence[LinkAnnotation],
    *,
    overlap_threshold: float = OVERLAP_THRESHOLD,
    nearest_tolerance: float = NEAREST_TOLERANCE,
) -> LinkBinding:
    """Bind annotation rectangles to the characters they cover.

    Primary rule: a character belongs to a link when >= ``overlap_threshold`` of its box lies
    inside the link rectangle. Fallback: the nearest text line within ``nearest_tolerance``
    points (covers slightly offset hot-spots). Annotations with neither are ``unbound``.
    """
    chars = [(c, li) for li, ln in enumerate(lines) for s in ln.spans for c in s.chars]
    binding = LinkBinding({}, {}, [])
    for k, link in enumerate(links):
        hit = [
            c
            for c, _ in chars
            if c.uid not in binding.char_link
            and _overlap_ratio(c.bbox, link.rect) >= overlap_threshold
        ]
        if not any(c.c.strip() for c in hit):
            hit = _nearest_chars(chars, link.rect, nearest_tolerance, binding.char_link)
        if not any(c.c.strip() for c in hit):
            binding.unbound.append(k)
            continue
        for c in hit:
            binding.char_link[c.uid] = k
        binding.anchors[k] = "".join(c.c for c in hit).strip()
    return binding


def _line_segments(
    line: Line, binding: LinkBinding, links: Sequence[LinkAnnotation]
) -> list[Segment]:
    segs: list[Segment] = []
    prev_end: Char | None = None
    prev_x1 = 0.0
    for sp in line.spans:
        first = sp.chars[0]
        if (
            prev_end is not None
            and not prev_end.c.isspace()
            and not first.c.isspace()
            and sp.bbox[0] - prev_x1 > 0.2 * sp.size
        ):
            segs.append(Segment(" "))
        for ch in sp.chars:
            k = binding.char_link.get(ch.uid)
            text = ch.c.replace("\u00a0", " ")
            segs.append(Segment(text, links[k].uri if k is not None else None, sp.bold))
        prev_end, prev_x1 = sp.chars[-1], sp.bbox[2]
    return segs


def _body_size(pages: Sequence[Sequence[Line]]) -> float:
    weighted = sorted(
        (s.size, sum(1 for c in s.chars if c.c.strip()))
        for p in pages
        for ln in p
        for s in ln.spans
    )
    total = sum(w for _, w in weighted)
    acc = 0
    for size, w in weighted:
        acc += w
        if acc >= total / 2:
            return size
    return 10.0


def _strip_bullet(segs: list[Segment]) -> tuple[list[Segment], bool]:
    if not segs or segs[0].uri is not None:
        return segs, False
    first = segs[0]
    if first.text.strip() in _BULLET_GLYPHS:
        return segs[1:], True
    m = _BULLET_RE.match(first.text)
    if m:
        return [Segment(first.text[m.end() :], None, first.bold), *segs[1:]], True
    return segs, False


def _render_page(
    lines: Sequence[Line], binding: LinkBinding, links: Sequence[LinkAnnotation], body: float
) -> list[str]:
    """Hydrate one page into Markdown lines with inline ``[anchor](uri)`` links."""
    out: list[str] = []
    prev: Line | None = None
    prev_bullet = False
    for ln in lines:
        segs = _line_segments(ln, binding, links)
        segs, is_bullet = _strip_bullet(segs)
        text = segments_to_markdown(segs)
        if not text:
            continue
        ratio = ln.max_size / body if body else 1.0
        bold = all(s.bold for s in segs if s.text.strip())
        prefix = ""
        if ratio >= 1.5 and not is_bullet:
            prefix = "# "
        elif (ratio >= 1.2 or (bold and text.isupper() and len(text) <= 40)) and not is_bullet:
            prefix = "## "
        continuation = (
            prev is not None
            and prev_bullet
            and not is_bullet
            and not prefix
            and not bold
            and ln.x0 > prev.x0 + 3
            and ln.y0 - prev.y1 <= prev.height
        )
        if continuation and out:
            out[-1] += " " + text
        else:
            if prefix and out:
                out.append("")
            if is_bullet:
                text = "- " + text
            elif prefix:
                text = prefix + text
            elif bold:
                text = f"**{text}**"
            out.append(text)
        prev, prev_bullet = ln, is_bullet or (continuation and prev_bullet)
    return out


# --------------------------------------------------------------------------- entry point
def _open_pdf(data: bytes) -> Any:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise CorruptedFileError("The PDF could not be opened (corrupted file).") from exc
    if getattr(doc, "needs_pass", False):
        doc.close()
        raise CorruptedFileError("The PDF is password-protected.")
    return doc


def extract_pdf_hybrid(data: bytes) -> HybridExtraction:
    """Run stages 1-2 on a PDF and return link-hydrated Markdown plus all raw URI links."""
    doc = _open_pdf(data)
    try:
        uid = itertools.count()
        pages: list[tuple[list[Line], list[LinkAnnotation]]] = []
        try:
            for page_no, page in enumerate(doc, start=1):
                lines = _extract_lines(page, page_no, uid)
                pages.append(
                    (
                        order_lines(lines, float(page.rect.width)),
                        _extract_link_annotations(page, page_no),
                    )
                )
        except Exception as exc:
            raise CorruptedFileError("The PDF is corrupted and could not be read.") from exc
    finally:
        doc.close()

    body = _body_size([p[0] for p in pages])
    md_lines: list[str] = []
    links_out: list[ExtractedLink] = []
    unbound: list[str] = []
    for lines, annots in pages:
        binding = bind_links(lines, annots)
        md_lines.extend(_render_page(lines, binding, annots, body))
        for k, annot in enumerate(annots):
            links_out.append(ExtractedLink(annot.uri, binding.anchors.get(k, ""), annot.page))
            if k in binding.unbound:
                unbound.append(annot.uri)
    return HybridExtraction("\n".join(md_lines).strip(), links_out, list(dict.fromkeys(unbound)))
