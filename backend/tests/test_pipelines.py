"""End-to-end tests: hybrid_link_safe preserves every URI; naive_broken loses/misplaces them."""

from __future__ import annotations

import io
from collections.abc import Iterator

import pymupdf as fitz
import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi.testclient import TestClient

import os

os.environ["LLM_PROVIDER"] = "mock"

from app.extractors.pdf_hybrid import extract_pdf_hybrid
from app.main import app
from app.schemas.resume import ParsedResume
from app.services.llm_client import BaseLLMClient, MockLLMClient, get_llm_client

ALPHA_GH = "https://github.com/janedoe/alpha-pipeline"
ALPHA_DEMO = "https://alpha-demo.example.com"
BETA_GH = "https://github.com/janedoe/beta-search"
BETA_DEMO = "https://beta.example.com/demo_(v2)?x=1"  # parentheses exercise <...> destinations
MAIL = "mailto:jane.doe@example.com"
LINKEDIN = "https://www.linkedin.com/in/janedoe"
ALL_URIS = [MAIL, LINKEDIN, ALPHA_GH, ALPHA_DEMO, BETA_GH, BETA_DEMO]
JD = "Seeking a Python backend engineer with FastAPI, Docker and API design experience."


# ------------------------------------------------------------------ fixtures
def _put(
    page: fitz.Page, x: float, y: float, text: str, size: float = 10, bold: bool = False
) -> fitz.Rect:
    font = "hebo" if bold else "helv"
    page.insert_text((x, y), text, fontsize=size, fontname=font)
    width = fitz.get_text_length(text, fontname=font, fontsize=size)
    return fitz.Rect(x, y - size * 0.85, x + width, y + size * 0.2)


def _row(page: fitz.Page, y: float, pieces: list[tuple[str, str | None]], dy: float = 0.0) -> None:
    """Draw pieces left-to-right as *separate* text objects; attach URI annotations."""
    x = 50.0
    for text, uri in pieces:
        rect = _put(page, x, y, text, 10)
        if uri:
            moved = fitz.Rect(rect.x0, rect.y0 + dy, rect.x1, rect.y1 + dy)
            page.insert_link({"kind": fitz.LINK_URI, "from": moved, "uri": uri})
        x = rect.x1 + 5


def build_resume_pdf(link_dy: float = 0.0) -> bytes:
    """2 projects, both with 'GitHub' and 'Live Demo' anchors (identical anchor text)."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    _put(page, 50, 60, "Jane Doe", 18, bold=True)
    _row(page, 80, [("jane.doe@example.com", MAIL), ("|", None), ("LinkedIn", LINKEDIN)], link_dy)
    _put(page, 50, 120, "EXPERIENCE", 13, bold=True)
    _put(page, 50, 140, "Acme Corp | Software Engineer | 2020-2023", 11, bold=True)
    _put(page, 50, 156, "• Built REST APIs serving 2M requests per day.")
    _put(page, 50, 200, "PROJECTS", 13, bold=True)
    _put(page, 50, 220, "Project Alpha", 11, bold=True)
    _put(page, 50, 236, "• Streaming data pipeline in Python with FastAPI and Docker.")
    _row(page, 252, [("GitHub", ALPHA_GH), ("|", None), ("Live Demo", ALPHA_DEMO)], link_dy)
    _put(page, 50, 280, "Project Beta", 11, bold=True)
    _put(page, 50, 296, "• Semantic search service with vector indexes.")
    _row(page, 312, [("GitHub", BETA_GH), ("|", None), ("Live Demo", BETA_DEMO)], link_dy)
    _put(page, 50, 350, "SKILLS", 13, bold=True)
    _put(page, 50, 366, "Python, FastAPI, PyMuPDF, Docker")
    data = doc.tobytes()
    doc.close()
    return bytes(data)


def build_two_column_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    _put(page, 50, 50, "Alex Roe", 18, bold=True)
    _put(
        page,
        50,
        70,
        "Full-width summary line that deliberately spans across the whole page width here.",
    )
    for i in range(1, 7):
        _put(page, 50, 100 + 14 * i, f"LEFT-{i} lorem ipsum dolor sit amet consectetur")
        rect = _put(page, 320, 100 + 14 * i, f"RIGHT-{i} lorem ipsum dolor sit amet elit sed")
        if i == 3:
            link = fitz.Rect(rect.x0, rect.y0, rect.x0 + 40, rect.y1)  # covers "RIGHT-3"
            page.insert_link(
                {"kind": fitz.LINK_URI, "from": link, "uri": "https://right.example.com"}
            )
    data = doc.tobytes()
    doc.close()
    return bytes(data)


def _add_hyperlink(par: object, text: str, url: str) -> None:
    rid = par.part.relate_to(url, RT.HYPERLINK, is_external=True)  # type: ignore[attr-defined]
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), rid)
    run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    h.append(run)
    par._p.append(h)  # type: ignore[attr-defined]


def build_resume_docx() -> bytes:
    doc = Document()
    doc.add_heading("Jane Doe", level=0)
    doc.add_paragraph("jane.doe@example.com | ")
    _add_hyperlink(doc.paragraphs[-1], "LinkedIn", LINKEDIN)
    doc.add_heading("Projects", level=1)
    for title, gh, demo in (
        ("Project Alpha", ALPHA_GH, ALPHA_DEMO),
        ("Project Beta", BETA_GH, BETA_DEMO),
    ):
        p = doc.add_paragraph()
        p.add_run(title).bold = True
        doc.add_paragraph(f"Built {title} with Python.", style="List Bullet")
        links = doc.add_paragraph()
        _add_hyperlink(links, "GitHub", gh)
        links.add_run(" | ")
        _add_hyperlink(links, "Live Demo", demo)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_llm_client] = lambda: MockLLMClient()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _post(
    client: TestClient, path: str, data: bytes, name: str = "resume.pdf", **form: str
) -> dict:  # type: ignore[type-arg]
    resp = client.post(
        path,
        files={"file": (name, data, "application/octet-stream")},
        data={"job_description": JD, **form},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _links_by_project(body: dict) -> dict[str, set[str]]:  # type: ignore[type-arg]
    return {p["title"]: {x["url"] for x in p["links"]} for p in body["tailored_resume"]["projects"]}


# ------------------------------------------------------------------ extractor
def test_extractor_hydrates_markdown_with_exact_uris() -> None:
    ex = extract_pdf_hybrid(build_resume_pdf())
    assert sorted(ex.uris) == sorted(ALL_URIS)
    assert f"[GitHub]({ALPHA_GH})" in ex.markdown
    assert f"[Live Demo](<{BETA_DEMO}>)" in ex.markdown
    assert "# Jane Doe" in ex.markdown and "## PROJECTS" in ex.markdown
    assert ex.unbound_uris == []


def test_offset_link_rectangles_use_nearest_neighbour_fallback() -> None:
    ex = extract_pdf_hybrid(build_resume_pdf(link_dy=7.0))
    assert f"[GitHub]({ALPHA_GH})" in ex.markdown
    assert f"[LinkedIn]({LINKEDIN})" in ex.markdown
    assert ex.unbound_uris == []


def test_two_column_reading_order_and_link_binding() -> None:
    md = extract_pdf_hybrid(build_two_column_pdf()).markdown
    assert md.index("Alex Roe") < md.index("Full-width") < md.index("LEFT-1")
    assert md.index("LEFT-6") < md.index("RIGHT-1")
    assert "[RIGHT-3](https://right.example.com)" in md


# ------------------------------------------------------------------ pipelines (PDF)
def test_hybrid_preserves_all_uris_under_exact_parent(client: TestClient) -> None:
    body = _post(
        client, "/api/v1/resume/tailor", build_resume_pdf(), pipeline_mode="hybrid_link_safe"
    )
    diag = body["diagnostics"]
    assert diag["pipeline_mode"] == "hybrid_link_safe"
    assert diag["extracted_uri_count"] == diag["preserved_uri_count"] == len(ALL_URIS)
    assert diag["dropped_uris"] == [] and diag["misaligned_uris"] == []
    assert diag["hallucinated_uris"] == []
    projects = body["tailored_resume"]["projects"]
    assert [p["project_id"] for p in projects] == ["proj_1", "proj_2"]
    assert _links_by_project(body) == {
        "Project Alpha": {ALPHA_GH, ALPHA_DEMO},
        "Project Beta": {BETA_GH, BETA_DEMO},
    }
    assert {x["url"] for x in body["tailored_resume"]["global_links"]} == {MAIL, LINKEDIN}
    assert f"[GitHub]({ALPHA_GH})" in body["tailored_markdown"]


def test_pipeline_mode_may_be_a_query_parameter(client: TestClient) -> None:
    body = _post(client, "/api/v1/resume/tailor?pipeline_mode=naive_broken", build_resume_pdf())
    assert body["diagnostics"]["pipeline_mode"] == "naive_broken"


def test_naive_plain_text_loses_every_uri(client: TestClient) -> None:
    body = _post(client, "/api/v1/resume/tailor", build_resume_pdf(), pipeline_mode="naive_broken")
    diag = body["diagnostics"]
    assert diag["extracted_uri_count"] == len(ALL_URIS)
    assert diag["preserved_uri_count"] == 0
    assert sorted(diag["dropped_uris"]) == sorted(ALL_URIS)
    assert all(not links for links in _links_by_project(body).values())
    assert body["tailored_resume"]["global_links"] == []


@pytest.mark.parametrize("strategy", ["flat_url_list"])
def test_naive_flat_url_list_misaligns_links(client: TestClient, strategy: str) -> None:
    body = _post(
        client, "/api/v1/resume/tailor", build_resume_pdf(),
        pipeline_mode="naive_broken", naive_strategy=strategy,
    )  # fmt: skip
    diag = body["diagnostics"]
    assert diag["preserved_uri_count"] < diag["extracted_uri_count"]
    assert diag["misaligned_uris"], "URLs attached to the wrong project must be reported"
    attached = {u for urls in _links_by_project(body).values() for u in urls}
    assert {BETA_GH, ALPHA_DEMO} & set(diag["misaligned_uris"])
    assert attached  # links exist, but not under the right parents


def test_naive_raster_strategy_loses_uris(client: TestClient) -> None:
    body = _post(
        client, "/api/v1/resume/tailor", build_resume_pdf(),
        pipeline_mode="naive_broken", naive_strategy="raster",
    )  # fmt: skip
    assert body["diagnostics"]["preserved_uri_count"] == 0


def test_compare_endpoint_reports_recovered_links(client: TestClient) -> None:
    body = _post(client, "/api/v1/resume/compare", build_resume_pdf())
    diff = body["diff_summary"]
    assert diff["total_uris"] == len(ALL_URIS)
    assert diff["hybrid_preserved"] == len(ALL_URIS) and diff["naive_preserved"] == 0
    assert diff["hybrid_preservation_rate"] == 1.0 and diff["naive_preservation_rate"] == 0.0
    assert sorted(diff["recovered_uris"]) == sorted(ALL_URIS)
    parents = {r["url"]: r["project_title"] for r in diff["recovered_links"]}
    assert parents[ALPHA_GH] == "Project Alpha" and parents[BETA_DEMO] == "Project Beta"
    assert parents[LINKEDIN] is None
    assert body["hybrid_result"]["diagnostics"]["dropped_uris"] == []


# ------------------------------------------------------------------ reconciliation guard
class TamperingLLM(MockLLMClient):
    """Simulates an LLM that, while tailoring, swaps, drops and invents links."""

    async def tailor_resume(self, *, resume: ParsedResume, job_description: str) -> ParsedResume:
        out = await super().tailor_resume(resume=resume, job_description=job_description)
        a, b = out.projects[0], out.projects[1]
        a.links, b.links = b.links[:1], a.links[:]  # swap + drop
        a.links[0] = a.links[0].model_copy(update={"url": "https://evil.example.com/hallucinated"})
        out.global_links = []
        return out


def test_reconciliation_repairs_a_tampering_llm() -> None:
    llm: BaseLLMClient = TamperingLLM()
    app.dependency_overrides[get_llm_client] = lambda: llm
    try:
        with TestClient(app) as c:
            body = _post(c, "/api/v1/resume/tailor", build_resume_pdf())
    finally:
        app.dependency_overrides.clear()
    assert body["diagnostics"]["preserved_uri_count"] == len(ALL_URIS)
    assert body["diagnostics"]["hallucinated_uris"] == []
    assert _links_by_project(body) == {
        "Project Alpha": {ALPHA_GH, ALPHA_DEMO},
        "Project Beta": {BETA_GH, BETA_DEMO},
    }


# ------------------------------------------------------------------ DOCX
def test_docx_hybrid_vs_naive(client: TestClient) -> None:
    docx = build_resume_docx()
    hyb = _post(
        client, "/api/v1/resume/tailor", docx, "resume.docx", pipeline_mode="hybrid_link_safe"
    )
    assert (
        hyb["diagnostics"]["preserved_uri_count"] == hyb["diagnostics"]["extracted_uri_count"] == 5
    )
    assert _links_by_project(hyb) == {
        "Project Alpha": {ALPHA_GH, ALPHA_DEMO},
        "Project Beta": {BETA_GH, BETA_DEMO},
    }
    naive = _post(
        client, "/api/v1/resume/tailor", docx, "resume.docx", pipeline_mode="naive_broken"
    )
    assert naive["diagnostics"]["preserved_uri_count"] == 0
    assert len(naive["diagnostics"]["dropped_uris"]) == 5


# ------------------------------------------------------------------ errors / meta
def test_health(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200 and resp.json() == {"status": "ok", "llm_backend": "mock"}


def test_unsupported_file_type_is_415(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/resume/tailor",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
        data={"job_description": JD},
    )
    assert resp.status_code == 415


def test_corrupted_pdf_is_422(client: TestClient) -> None:
    for payload in (b"%PDF-1.7 this is not really a pdf", b"garbage"):
        resp = client.post(
            "/api/v1/resume/tailor",
            files={"file": ("resume.pdf", payload, "application/pdf")},
            data={"job_description": JD},
        )
        assert resp.status_code == 422, resp.text


def test_openapi_schema_builds() -> None:
    assert "/api/v1/resume/compare" in app.openapi()["paths"]
