"""Strict Pydantic v2 models shared by both pipelines and the API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectLink(_Strict):
    """A hyperlink with its visible anchor text."""

    label: str
    url: str
    anchor_context: str | None = None


class Project(_Strict):
    """A resume project; ``project_id`` is the stable key used for link reconciliation."""

    project_id: str
    title: str
    bullets: list[str]
    links: list[ProjectLink]


class Experience(_Strict):
    """A work-experience entry."""

    company: str
    role: str
    duration: str
    bullets: list[str]


class ParsedResume(_Strict):
    """Structured resume (also the LLM structured-output schema)."""

    full_name: str
    email: str | None
    global_links: list[ProjectLink]
    experience: list[Experience]
    projects: list[Project]
    skills: list[str]


class PipelineDiagnostics(_Strict):
    """Link-preservation audit against the URIs embedded in the source file."""

    pipeline_mode: str
    extracted_uri_count: int
    preserved_uri_count: int
    dropped_uris: list[str]
    misaligned_uris: list[str]
    hallucinated_uris: list[str] = Field(default_factory=list)


class JobProfile(_Strict):
    """Condensed job description: canonical skill names instead of raw prose."""

    role_title: str | None
    must_have: list[str]
    nice_to_have: list[str]
    responsibilities: list[str]
    keywords: list[str]


class TailorResponse(_Strict):
    """Result of one pipeline run."""

    tailored_resume: ParsedResume
    tailored_markdown: str
    diagnostics: PipelineDiagnostics
    job_profile: JobProfile


class RecoveredLink(_Strict):
    """A link the hybrid pipeline kept correctly but the naive one lost/misplaced."""

    url: str
    label: str
    project_title: str | None


class DiffSummary(_Strict):
    """Side-by-side link-preservation comparison."""

    total_uris: int
    hybrid_preserved: int
    naive_preserved: int
    hybrid_preservation_rate: float
    naive_preservation_rate: float
    recovered_uris: list[str]
    recovered_links: list[RecoveredLink]
    summary: str


class CompareResponse(_Strict):
    """Response of ``/compare``."""

    hybrid_result: TailorResponse
    naive_result: TailorResponse
    diff_summary: DiffSummary
