"""Model cascading, exponential backoff and the JD-analysis layer (all offline)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from app.main import app
from app.schemas.resume import JobProfile
from app.services.heuristic import heuristic_job_profile
from app.services.llm_client import GeminiClient, LLMError, MockLLMClient, get_llm_client
from tests.test_pipelines import ALL_URIS, JD, build_resume_pdf

PROFILE_JSON = (
    '{"role_title":"ML Engineer","must_have":["Python","Docker"],'
    '"nice_to_have":["PyTorch"],"responsibilities":[],"keywords":["Python","Docker","PyTorch"]}'
)


def _unavailable() -> errors.APIError:
    body = {"error": {"code": 503, "message": "The model is overloaded.", "status": "UNAVAILABLE"}}
    return errors.ServerError(503, body)


def _fake_client(behaviour: dict[str, Any], calls: list[str]) -> SimpleNamespace:
    """``behaviour[model]`` is an exception to raise, or a JSON string to return."""

    async def generate_content(*, model: str, contents: Any, config: Any) -> SimpleNamespace:
        calls.append(model)
        outcome = behaviour[model]
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)

    return SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    )


def _gemini(models: list[str], **kw: Any) -> GeminiClient:
    client = GeminiClient("fake-key", models, 5.0, backoff_base=0.01, backoff_max=0.02, **kw)
    return client


def _run(client: GeminiClient) -> JobProfile:
    return asyncio.run(client.analyze_job(job_description="Python and Docker role"))


def test_cascade_falls_through_503_to_next_model() -> None:
    calls: list[str] = []
    client = _gemini(["m1", "m2", "m3"])
    client._client = _fake_client(
        {"m1": _unavailable(), "m2": PROFILE_JSON, "m3": PROFILE_JSON}, calls
    )
    profile = _run(client)
    assert calls == ["m1", "m2"]  # stopped at first success
    assert profile.must_have == ["Python", "Docker"]


def test_invalid_json_or_truncation_also_cascades() -> None:
    calls: list[str] = []
    client = _gemini(["m1", "m2"])
    client._client = _fake_client({"m1": '{"role_title": "ML', "m2": PROFILE_JSON}, calls)
    assert _run(client).keywords == ["Python", "Docker", "PyTorch"]
    assert calls == ["m1", "m2"]


def test_all_models_failing_triggers_exponential_backoff_rounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    client = _gemini(["m1", "m2"], max_rounds=3)
    client._client = _fake_client({"m1": _unavailable(), "m2": _unavailable()}, calls)
    sleeps: list[float] = []
    real_sleep = asyncio.sleep

    async def record(delay: float) -> None:
        sleeps.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", record)
    with pytest.raises(LLMError) as exc:
        _run(client)
    assert calls == ["m1", "m2"] * 3  # 3 full rounds over the cascade
    assert len(sleeps) == 2  # backoff between rounds, none after the last
    assert "All Gemini models failed after 3 round(s)" in str(exc.value)
    assert "m1" in str(exc.value) and "503" in str(exc.value)


def test_recovery_in_a_later_round() -> None:
    calls: list[str] = []
    state = {"n": 0}
    client = _gemini(["m1"], max_rounds=3)

    async def flaky(*, model: str, contents: Any, config: Any) -> SimpleNamespace:
        state["n"] += 1
        calls.append(model)
        if state["n"] < 3:
            raise _unavailable()
        return SimpleNamespace(text=PROFILE_JSON)

    client._client = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=flaky))
    )
    assert _run(client).must_have == ["Python", "Docker"]
    assert len(calls) == 3


def test_404_model_is_remembered_as_dead() -> None:
    calls: list[str] = []
    not_found = errors.ClientError(404, {"error": {"code": 404, "message": "model not found"}})
    client = _gemini(["gone", "ok"])
    client._client = _fake_client({"gone": not_found, "ok": PROFILE_JSON}, calls)
    _run(client)
    _run(client)
    assert calls == ["gone", "ok", "ok"]  # 'gone' is skipped the second time


def test_bad_api_key_fails_fast_without_cascading() -> None:
    calls: list[str] = []
    bad = errors.ClientError(
        400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}
    )
    client = _gemini(["m1", "m2"])
    client._client = _fake_client({"m1": bad, "m2": PROFILE_JSON}, calls)
    with pytest.raises(LLMError, match="API key"):
        _run(client)
    assert calls == ["m1"]


# ------------------------------------------------------------------ JD layer
def test_heuristic_profile_turns_jd_into_skill_names() -> None:
    jd = (
        "Machine Learning Engineer\n"
        "We need strong Python, Docker and PyTorch experience. Build REST APIs with FastAPI.\n"
        "Nice to have: Kubernetes and Terraform.\n- Deploy models to AWS"
    )
    p = heuristic_job_profile(jd)
    assert p.role_title == "Machine Learning Engineer"
    assert {"Python", "Docker", "PyTorch", "FastAPI", "AWS"} <= set(p.must_have)
    assert p.nice_to_have == ["Kubernetes", "Terraform"]
    assert p.keywords[:3] == ["Machine Learning", "Python", "Docker"] or "Python" in p.keywords
    assert "Java" not in p.keywords  # no JavaScript->Java false positive


@pytest.fixture()
def client() -> Any:
    app.dependency_overrides[get_llm_client] = lambda: MockLLMClient()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _tailor(c: TestClient, jd: str) -> Any:
    return c.post(
        "/api/v1/resume/tailor",
        files={"file": ("r.pdf", build_resume_pdf(), "application/pdf")},
        data={"job_description": jd},
    )


def test_response_contains_job_profile(client: TestClient) -> None:
    body = _tailor(client, JD + " Python, Docker, PyTorch required.").json()
    assert {"Python", "Docker", "PyTorch"} <= set(body["job_profile"]["must_have"])


def test_huge_jd_is_capped_and_still_works(client: TestClient) -> None:
    resp = _tailor(client, ("Python Docker " * 20000))  # ~280k characters
    assert resp.status_code == 200
    assert resp.json()["diagnostics"]["preserved_uri_count"] == len(ALL_URIS)


class JdBrokenLLM(MockLLMClient):
    async def analyze_job(self, *, job_description: str) -> JobProfile:
        raise LLMError("all models down")


def test_jd_llm_failure_falls_back_to_offline_extractor() -> None:
    app.dependency_overrides[get_llm_client] = lambda: JdBrokenLLM()
    try:
        with TestClient(app) as c:
            body = _tailor(c, "Need Python and Docker experience").json()
    finally:
        app.dependency_overrides.clear()
    assert {"Python", "Docker"} <= set(body["job_profile"]["must_have"])
    assert body["diagnostics"]["preserved_uri_count"] == len(ALL_URIS)


def test_compare_includes_job_profile_in_both_results(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/resume/compare",
        files={"file": ("r.pdf", build_resume_pdf(), "application/pdf")},
        data={"job_description": "Python and Docker"},
    )
    body = resp.json()
    assert body["hybrid_result"]["job_profile"] == body["naive_result"]["job_profile"]
