"""Resume tailoring endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from app.config import get_settings
from app.extractors.base import (
    ExtractionError,
    FileKind,
    NaiveStrategy,
    UnsupportedFileTypeError,
    detect_file_kind,
)
from app.pipelines.common import build_job_profile
from app.pipelines.compare import run_comparison
from app.pipelines.hybrid_pipeline import run_hybrid_pipeline
from app.pipelines.naive_pipeline import run_naive_pipeline
from app.schemas.resume import CompareResponse, TailorResponse
from app.services.llm_client import BaseLLMClient, LLMError, get_llm_client

router = APIRouter()
PipelineMode = Literal["hybrid_link_safe", "naive_broken"]
LLMDep = Annotated[BaseLLMClient, Depends(get_llm_client)]


async def _load(file: UploadFile) -> tuple[bytes, FileKind]:
    """Read the upload (size-limited) and sniff its type."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(data) > limit:
        raise HTTPException(status_code=413, detail="File too large.")
    try:
        return data, detect_file_kind(data, file.filename, file.content_type)
    except UnsupportedFileTypeError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except ExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, UnsupportedFileTypeError):
        return HTTPException(status_code=415, detail=str(exc))
    if isinstance(exc, ExtractionError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


@router.post("/tailor", response_model=TailorResponse)
async def tailor_resume(
    file: Annotated[UploadFile, File(description="Resume (PDF or DOCX)")],
    job_description: Annotated[str, Form(min_length=1)],
    llm: LLMDep,
    pipeline_mode_form: Annotated[PipelineMode | None, Form(alias="pipeline_mode")] = None,
    pipeline_mode_query: Annotated[PipelineMode | None, Query(alias="pipeline_mode")] = None,
    naive_strategy: Annotated[NaiveStrategy, Form()] = "plain_text",
) -> TailorResponse:
    """Parse + tailor a resume. ``pipeline_mode`` may be a form field or a query parameter."""
    mode: PipelineMode = pipeline_mode_form or pipeline_mode_query or "hybrid_link_safe"
    data, kind = await _load(file)
    try:
        profile = await build_job_profile(llm, job_description)  # JD -> Python, Docker, ...
        if mode == "hybrid_link_safe":
            return await run_hybrid_pipeline(data=data, kind=kind, job_profile=profile, llm=llm)
        return await run_naive_pipeline(
            data=data, kind=kind, job_profile=profile, llm=llm, strategy=naive_strategy
        )
    except (ExtractionError, LLMError) as exc:
        raise _http(exc) from exc


@router.post("/compare", response_model=CompareResponse)
async def compare_pipelines(
    file: Annotated[UploadFile, File(description="Resume (PDF or DOCX)")],
    job_description: Annotated[str, Form(min_length=1)],
    llm: LLMDep,
    naive_strategy: Annotated[NaiveStrategy, Form()] = "plain_text",
) -> CompareResponse:
    """Run both pipelines concurrently and return a side-by-side diff."""
    data, kind = await _load(file)
    try:
        profile = await build_job_profile(llm, job_description)  # analysed once, shared
        return await run_comparison(
            data=data,
            kind=kind,
            job_profile=profile,
            llm=llm,
            naive_strategy=naive_strategy,
        )
    except (ExtractionError, LLMError) as exc:
        raise _http(exc) from exc
