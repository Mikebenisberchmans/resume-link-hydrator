"""Run both pipelines concurrently and summarise the difference."""

from __future__ import annotations

import asyncio

from app.extractors.base import FileKind, NaiveStrategy
from app.pipelines.hybrid_pipeline import run_hybrid_pipeline
from app.pipelines.naive_pipeline import run_naive_pipeline
from app.schemas.resume import (
    CompareResponse,
    DiffSummary,
    JobProfile,
    RecoveredLink,
    TailorResponse,
)
from app.services.llm_client import BaseLLMClient


def build_diff_summary(hybrid: TailorResponse, naive: TailorResponse) -> DiffSummary:
    """Highlight URIs the hybrid pipeline kept correctly but the naive one lost or misplaced."""
    hd, nd = hybrid.diagnostics, naive.diagnostics
    naive_bad = set(nd.dropped_uris) | set(nd.misaligned_uris)
    hybrid_bad = set(hd.dropped_uris) | set(hd.misaligned_uris)
    recovered = [u for u in [*nd.dropped_uris, *nd.misaligned_uris] if u not in hybrid_bad]
    recovered = list(dict.fromkeys(recovered))
    where: dict[str, RecoveredLink] = {}
    for proj in hybrid.tailored_resume.projects:
        for link in proj.links:
            where.setdefault(
                link.url, RecoveredLink(url=link.url, label=link.label, project_title=proj.title)
            )
    for link in hybrid.tailored_resume.global_links:
        where.setdefault(
            link.url, RecoveredLink(url=link.url, label=link.label, project_title=None)
        )
    total = hd.extracted_uri_count

    def rate(n: int) -> float:
        return round(n / total, 4) if total else 1.0

    return DiffSummary(
        total_uris=total,
        hybrid_preserved=hd.preserved_uri_count,
        naive_preserved=nd.preserved_uri_count,
        hybrid_preservation_rate=rate(hd.preserved_uri_count),
        naive_preservation_rate=rate(nd.preserved_uri_count),
        recovered_uris=recovered,
        recovered_links=[where[u] for u in recovered if u in where],
        summary=(
            f"hybrid_link_safe kept {hd.preserved_uri_count}/{total} links under their correct "
            f"parent; naive_broken kept {nd.preserved_uri_count}/{total} "
            f"({len(nd.dropped_uris)} dropped, {len(nd.misaligned_uris)} misaligned). "
            f"{len(recovered)} link(s) recovered by the hybrid pipeline "
            f"({len(naive_bad)} affected in naive)."
        ),
    )


async def run_comparison(
    *,
    data: bytes,
    kind: FileKind,
    job_profile: JobProfile,
    llm: BaseLLMClient,
    naive_strategy: NaiveStrategy = "plain_text",
) -> CompareResponse:
    """Run both pipelines with ``asyncio.gather`` and diff them."""
    hybrid, naive = await asyncio.gather(
        run_hybrid_pipeline(data=data, kind=kind, job_profile=job_profile, llm=llm),
        run_naive_pipeline(
            data=data, kind=kind, job_profile=job_profile, llm=llm, strategy=naive_strategy
        ),
    )
    return CompareResponse(
        hybrid_result=hybrid, naive_result=naive, diff_summary=build_diff_summary(hybrid, naive)
    )
