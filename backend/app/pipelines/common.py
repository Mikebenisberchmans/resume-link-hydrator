"""Shared pipeline helpers: ground truth, project matching, audit, markdown rendering."""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
import threading
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import ParamSpec, TypeVar

from app.config import get_settings
from app.extractors.base import HybridExtraction
from app.schemas.resume import (
    JobProfile,
    ParsedResume,
    PipelineDiagnostics,
    Project,
    ProjectLink,
)
from app.services.heuristic import heuristic_job_profile, parse_markdown_resume
from app.services.llm_client import BaseLLMClient, LLMError

logger = logging.getLogger("resume_tailor")
P = ParamSpec("P")
T = TypeVar("T")

GLOBAL_OWNER = -1
UNMATCHED = -2
_PYMUPDF_LOCK = threading.Lock()  # MuPDF is not thread-safe; serialise extraction


async def run_blocking(fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Run CPU-bound extraction in a worker thread (serialised for PyMuPDF safety)."""

    def call() -> T:
        with _PYMUPDF_LOCK:
            return fn(*args, **kwargs)

    return await asyncio.to_thread(call)


@dataclass(frozen=True, slots=True)
class TruthProject:
    index: int
    title: str
    key: str
    links: tuple[ProjectLink, ...]


@dataclass(frozen=True, slots=True)
class GroundTruth:
    """Deterministic link ownership derived from the source file (never from an LLM)."""

    uris: tuple[str, ...]
    projects: tuple[TruthProject, ...]
    global_links: tuple[ProjectLink, ...]
    owners: Mapping[str, frozenset[int]]  # uri -> truth project indices (-1 = global)


def normalise_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _dedupe(links: Sequence[ProjectLink]) -> list[ProjectLink]:
    seen: dict[str, ProjectLink] = {}
    for link in links:
        seen.setdefault(link.url, link)
    return list(seen.values())


def build_ground_truth(extraction: HybridExtraction) -> GroundTruth:
    """Derive ``uri -> owning project`` from the link-hydrated Markdown."""
    parsed = parse_markdown_resume(extraction.markdown)
    uris = tuple(extraction.uris)
    projects = tuple(
        TruthProject(i, p.title, normalise_title(p.title), tuple(_dedupe(p.links)))
        for i, p in enumerate(parsed.projects)
    )
    globals_ = _dedupe(parsed.global_links)
    owners: dict[str, set[int]] = defaultdict(set)
    for tp in projects:
        for link in tp.links:
            owners[link.url].add(tp.index)
    for link in globals_:
        owners[link.url].add(GLOBAL_OWNER)
    anchors = {link.uri: link.anchor_text for link in extraction.links if link.anchor_text}
    for uri in uris:
        if uri not in owners:  # un-anchored annotation -> cannot be positioned
            owners[uri].add(GLOBAL_OWNER)
            globals_.append(
                ProjectLink(label=anchors.get(uri) or uri, url=uri, anchor_context=None)
            )
    return GroundTruth(
        uris, projects, tuple(globals_), {k: frozenset(v) for k, v in owners.items()}
    )


def assign_project_ids(resume: ParsedResume) -> ParsedResume:
    """Force deterministic ``proj_1..proj_n`` ids in document order."""
    projects = [
        p.model_copy(update={"project_id": f"proj_{i}"}) for i, p in enumerate(resume.projects, 1)
    ]
    return resume.model_copy(update={"projects": projects})


def match_projects(projects: Sequence[Project], truth: GroundTruth) -> dict[str, int]:
    """Greedy title match: ``project_id -> truth project index`` (exact > contains > fuzzy)."""
    used: set[int] = set()
    mapping: dict[str, int] = {}
    for proj in projects:
        key = normalise_title(proj.title)
        best: int | None = None
        best_score = 0.0
        for tp in truth.projects:
            if tp.index in used:
                continue
            if key == tp.key:
                score = 3.0
            elif key and tp.key and (key in tp.key or tp.key in key):
                score = 2.0
            else:
                score = 1.0 if difflib.SequenceMatcher(None, key, tp.key).ratio() >= 0.75 else 0.0
            if score > best_score:
                best, best_score = tp.index, score
        if best is not None:
            mapping[proj.project_id] = best
            used.add(best)
    return mapping


def audit_links(
    resume: ParsedResume, truth: GroundTruth, key_map: Mapping[str, int], mode: str
) -> PipelineDiagnostics:
    """Compare where each source URI ended up against where it belongs."""
    available = set(key_map.values())
    placements: dict[str, set[int]] = defaultdict(set)
    for proj in resume.projects:
        owner = key_map.get(proj.project_id, UNMATCHED)
        for link in proj.links:
            placements[link.url].add(owner)
    for link in resume.global_links:
        placements[link.url].add(GLOBAL_OWNER)
    dropped: list[str] = []
    misaligned: list[str] = []
    preserved = 0
    for uri in truth.uris:
        expected = {
            o if o == GLOBAL_OWNER or o in available else GLOBAL_OWNER for o in truth.owners[uri]
        }
        got = placements.get(uri)
        if not got:
            dropped.append(uri)
        elif got <= expected:
            preserved += 1
        else:
            misaligned.append(uri)
    hallucinated = sorted(set(placements) - set(truth.uris))
    return PipelineDiagnostics(
        pipeline_mode=mode,
        extracted_uri_count=len(truth.uris),
        preserved_uri_count=preserved,
        dropped_uris=dropped,
        misaligned_uris=misaligned,
        hallucinated_uris=hallucinated,
    )


def render_resume_markdown(resume: ParsedResume) -> str:
    """Render a :class:`ParsedResume` as Markdown with inline links."""

    def link(lnk: ProjectLink) -> str:
        return f"[{lnk.label}]({lnk.url})"

    head = [f"# {resume.full_name}"]
    contact = [x for x in [resume.email, *(link(g) for g in resume.global_links)] if x]
    if contact:
        head.append(" · ".join(contact))
    out = ["\n".join(head)]
    if resume.experience:
        out.append("## Experience")
        for e in resume.experience:
            title = " — ".join(x for x in (e.role, e.company) if x)
            out.append(f"### {title} ({e.duration})" if e.duration else f"### {title}")
            out.extend(f"- {b}" for b in e.bullets)
    if resume.projects:
        out.append("## Projects")
        for p in resume.projects:
            out.append(f"### {p.title}")
            out.extend(f"- {b}" for b in p.bullets)
            if p.links:
                out.append("Links: " + " · ".join(link(x) for x in p.links))
    if resume.skills:
        out += ["## Skills", ", ".join(resume.skills)]
    return "\n".join(out) + "\n"


async def build_job_profile(llm: BaseLLMClient, job_description: str) -> JobProfile:
    """JD layer: raw (possibly huge) text -> compact skills profile.

    The text is capped first; if the LLM fails (all models down) the offline vocabulary
    extractor is used so a flaky model never blocks the whole request.
    """
    jd = job_description.strip()[: get_settings().max_jd_chars]
    try:
        profile = await llm.analyze_job(job_description=jd)
    except LLMError as exc:
        logger.warning("JD analysis via LLM failed (%s); using offline extractor", exc)
        profile = heuristic_job_profile(jd)

    def clean(items: list[str]) -> list[str]:
        return list(dict.fromkeys(i.strip() for i in items if i.strip()))

    must, nice = clean(profile.must_have), clean(profile.nice_to_have)
    keywords = clean([*must, *nice, *profile.keywords])[:25]
    return profile.model_copy(
        update={
            "must_have": must,
            "nice_to_have": nice,
            "keywords": keywords,
            "responsibilities": clean(profile.responsibilities)[:6],
        }
    )
