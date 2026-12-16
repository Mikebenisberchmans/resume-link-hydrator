"""Pipeline A — ``hybrid_link_safe``: link-preserving parse + JD tailoring."""

from __future__ import annotations

from collections.abc import Mapping

from app.extractors import extract_hybrid
from app.extractors.base import ExtractionError, FileKind
from app.pipelines.common import (
    GroundTruth,
    assign_project_ids,
    audit_links,
    build_ground_truth,
    render_resume_markdown,
    run_blocking,
)
from app.pipelines.common import match_projects as _match
from app.schemas.resume import JobProfile, ParsedResume, ProjectLink, TailorResponse
from app.services.llm_client import BaseLLMClient

PIPELINE_MODE = "hybrid_link_safe"


def snapshot_links(resume: ParsedResume, truth: GroundTruth) -> dict[str, list[ProjectLink]]:
    """Stage 3: ``{project_id: links}`` snapshot, keeping only URIs that exist in the source."""
    valid = set(truth.uris)
    return {
        p.project_id: [lnk.model_copy(deep=True) for lnk in p.links if lnk.url in valid]
        for p in resume.projects
    }


def align_to_original(original: ParsedResume, tailored: ParsedResume) -> ParsedResume:
    """Make sure tailoring did not rename, reorder, drop or invent projects."""
    by_id = {p.project_id: p for p in tailored.projects}
    known = {p.project_id for p in original.projects}
    same_len = len(original.projects) == len(tailored.projects)
    projects = []
    for i, orig in enumerate(original.projects):
        cand = by_id.get(orig.project_id)
        if cand is None and same_len and tailored.projects[i].project_id not in known:
            cand = tailored.projects[i].model_copy(update={"project_id": orig.project_id})
        projects.append(cand or orig)
    return tailored.model_copy(update={"projects": projects})


def reconcile_links(
    tailored: ParsedResume,
    snapshot: Mapping[str, list[ProjectLink]],
    truth: GroundTruth,
    key_map: Mapping[str, int],
) -> ParsedResume:
    """Stage 4: deterministically re-attach links by ``project_id``.

    Whatever the tailoring model returned in ``links`` is discarded. Each project receives its
    snapshotted links (validated against the source) and any source link the snapshot missed.
    Links whose parent project cannot be matched fall back to ``global_links`` — nothing is lost.
    """
    by_truth = {tp.index: tp for tp in truth.projects}
    projects = []
    for proj in tailored.projects:
        idx = key_map.get(proj.project_id)
        expected = {lnk.url: lnk for lnk in by_truth[idx].links} if idx is not None else {}
        links: list[ProjectLink] = []
        seen: set[str] = set()
        for lnk in snapshot.get(proj.project_id, []):
            if lnk.url in expected and lnk.url not in seen:
                links.append(lnk.model_copy(deep=True))
                seen.add(lnk.url)
        for url, lnk in expected.items():
            if url not in seen:
                links.append(lnk.model_copy(deep=True))
        projects.append(proj.model_copy(update={"links": links}))
    globals_ = {lnk.url: lnk for lnk in truth.global_links}
    matched = set(key_map.values())
    for tp in truth.projects:
        if tp.index not in matched:
            for lnk in tp.links:
                globals_.setdefault(lnk.url, lnk)
    return tailored.model_copy(
        update={
            "projects": projects,
            "global_links": [lnk.model_copy(deep=True) for lnk in globals_.values()],
        }
    )


async def run_hybrid_pipeline(
    *, data: bytes, kind: FileKind, job_profile: JobProfile, llm: BaseLLMClient
) -> TailorResponse:
    """Run all four stages and return the tailored resume with an audit."""
    # Stages 1-2: dual-stream extraction + spatial binding -> link-hydrated Markdown.
    extraction = await run_blocking(extract_hybrid, data, kind)
    if not extraction.markdown.strip():
        raise ExtractionError("No extractable text found (scanned/image-only document?).")
    truth = build_ground_truth(extraction)
    # Stage 3: schema-constrained extraction, id assignment, snapshot, JD tailoring.
    parsed = assign_project_ids(await llm.extract_resume(resume_markdown=extraction.markdown))
    key_map = _match(parsed.projects, truth)
    snapshot = snapshot_links(parsed, truth)
    tailored = await llm.tailor_resume(resume=parsed, job_profile=job_profile)
    tailored = align_to_original(parsed, tailored)
    # Stage 4: deterministic reconciliation + audit.
    final = reconcile_links(tailored, snapshot, truth, key_map)
    diagnostics = audit_links(final, truth, key_map, PIPELINE_MODE)
    return TailorResponse(
        tailored_resume=final,
        tailored_markdown=render_resume_markdown(final),
        diagnostics=diagnostics,
        job_profile=job_profile,
    )
