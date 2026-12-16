"""Pipeline B — ``naive_broken``: flattened text/pixels -> single-pass LLM parse + tailor."""

from __future__ import annotations

from app.extractors import extract_hybrid, extract_naive
from app.extractors.base import ExtractionError, FileKind, NaiveStrategy
from app.pipelines.common import (
    assign_project_ids,
    audit_links,
    build_ground_truth,
    match_projects,
    render_resume_markdown,
    run_blocking,
)
from app.schemas.resume import JobProfile, TailorResponse
from app.services.llm_client import BaseLLMClient

PIPELINE_MODE = "naive_broken"


async def run_naive_pipeline(
    *,
    data: bytes,
    kind: FileKind,
    job_profile: JobProfile,
    llm: BaseLLMClient,
    strategy: NaiveStrategy = "plain_text",
) -> TailorResponse:
    """Run the deliberately flawed pipeline.

    The LLM only ever sees the flattened document. The link-aware extractor is used solely as an
    *audit oracle* to report which source URIs were dropped or attached to the wrong project.
    """
    naive = await run_blocking(extract_naive, data, kind, strategy)
    oracle = await run_blocking(extract_hybrid, data, kind)
    truth = build_ground_truth(oracle)
    if not (naive.text.strip() or naive.images or naive.vision_fallback_text.strip()):
        raise ExtractionError("No extractable text found (scanned/image-only document?).")
    parsed = await llm.parse_and_tailor(
        resume_text=naive.text,
        images=naive.images,
        job_profile=job_profile,
        vision_fallback_text=naive.vision_fallback_text,
    )
    parsed = assign_project_ids(parsed)
    key_map = match_projects(parsed.projects, truth)
    diagnostics = audit_links(parsed, truth, key_map, PIPELINE_MODE)
    return TailorResponse(
        tailored_resume=parsed,
        tailored_markdown=render_resume_markdown(parsed),
        diagnostics=diagnostics,
        job_profile=job_profile,
    )
