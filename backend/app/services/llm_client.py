"""LLM wrapper: Gemini (model cascade + backoff) / OpenAI structured outputs / offline mock."""

from __future__ import annotations

import asyncio
import base64
import logging
import random
from abc import ABC, abstractmethod
from collections.abc import Sequence
from functools import lru_cache
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.extractors.base import FLAT_URL_MARKER
from app.schemas.resume import JobProfile, ParsedResume, ProjectLink
from app.services.heuristic import (
    heuristic_job_profile,
    heuristic_tailor,
    label_from_url,
    parse_markdown_resume,
)

logger = logging.getLogger("resume_tailor")
T = TypeVar("T", bound=BaseModel)

ANALYZE_SYSTEM = """You convert a job description into a compact skills profile.
- must_have / nice_to_have: CANONICAL technology and skill names only, never sentences
  (e.g. 'Python', 'Docker', 'PyTorch', 'Kubernetes', 'CI/CD', 'REST APIs'). Normalise spelling
  and casing, merge synonyms, remove duplicates. Required skills go in must_have; items marked
  preferred / bonus / nice-to-have go in nice_to_have.
- responsibilities: at most 6 short phrases (under 15 words each).
- keywords: every must_have then nice_to_have item, plus other important domain terms
  (max 25, most important first). role_title: the job title, or null if unknown.
- Ignore company boilerplate, benefits, legal text and diversity statements."""

EXTRACT_SYSTEM = """You convert résumé Markdown into the provided JSON schema.
- Links appear inline as [anchor](url). Copy every url VERBATIM; never invent, shorten or
  normalise a url. Each link belongs to the project in which it appears; links in the header,
  contact, experience or education areas go to global_links. label = anchor text.
- Assign project_id values 'proj_1', 'proj_2', ... in document order.
- Do not add facts that are not in the résumé."""

TAILOR_SYSTEM = """You tailor an already-parsed résumé (JSON) to a target-role profile.
- Rewrite and re-order bullets and skills to emphasise the profile's must-have skills where
  the candidate genuinely has them. Never invent employers, dates, metrics or experience.
- Do NOT change any project_id, project order, or the 'links' / 'global_links' arrays, and
  never invent URLs. Return the complete résumé JSON."""

NAIVE_SYSTEM = """Parse the résumé below into the provided schema and tailor it to the target
role in a single pass. Use project_id 'proj_1', 'proj_2', ... Include any links you can."""


def profile_to_prompt(profile: JobProfile) -> str:
    """Render a :class:`JobProfile` as compact prompt text (replaces the raw JD)."""
    lines = [f"TARGET ROLE: {profile.role_title or 'not specified'}"]
    lines.append("MUST-HAVE: " + (", ".join(profile.must_have) or "-"))
    lines.append("NICE-TO-HAVE: " + (", ".join(profile.nice_to_have) or "-"))
    lines.append("KEYWORDS: " + (", ".join(profile.keywords) or "-"))
    if profile.responsibilities:
        lines.append("KEY RESPONSIBILITIES:")
        lines.extend(f"- {r}" for r in profile.responsibilities)
    return "\n".join(lines)


class LLMError(RuntimeError):
    """Raised when the upstream model call fails or returns nothing usable."""


class BaseLLMClient(ABC):
    """High-level operations the pipelines need."""

    name: str = "base"

    @abstractmethod
    async def analyze_job(self, *, job_description: str) -> JobProfile:
        """Condense a raw job description into canonical skills (Python, Docker, ...)."""

    @abstractmethod
    async def extract_resume(self, *, resume_markdown: str) -> ParsedResume:
        """Extract a :class:`ParsedResume` from link-hydrated Markdown."""

    @abstractmethod
    async def tailor_resume(self, *, resume: ParsedResume, job_profile: JobProfile) -> ParsedResume:
        """Tailor bullets/skills to the job profile without touching ids or links."""

    @abstractmethod
    async def parse_and_tailor(
        self,
        *,
        resume_text: str,
        images: Sequence[bytes],
        job_profile: JobProfile,
        vision_fallback_text: str = "",
    ) -> ParsedResume:
        """Single-pass parse + tailor (naive pipeline)."""


class RemoteLLMClient(BaseLLMClient):
    """Prompting shared by the Gemini and OpenAI backends."""

    @abstractmethod
    async def _generate(
        self, *, system: str, user: str, images: Sequence[bytes], schema: type[T]
    ) -> T: ...

    async def analyze_job(self, *, job_description: str) -> JobProfile:
        return await self._generate(
            system=ANALYZE_SYSTEM,
            user=f"JOB DESCRIPTION:\n\n{job_description}",
            images=(),
            schema=JobProfile,
        )

    async def extract_resume(self, *, resume_markdown: str) -> ParsedResume:
        return await self._generate(
            system=EXTRACT_SYSTEM,
            user=f"RÉSUMÉ (Markdown):\n\n{resume_markdown}",
            images=(),
            schema=ParsedResume,
        )

    async def tailor_resume(self, *, resume: ParsedResume, job_profile: JobProfile) -> ParsedResume:
        return await self._generate(
            system=TAILOR_SYSTEM,
            user=f"{profile_to_prompt(job_profile)}\n\nRÉSUMÉ JSON:\n{resume.model_dump_json()}",
            images=(),
            schema=ParsedResume,
        )

    async def parse_and_tailor(
        self,
        *,
        resume_text: str,
        images: Sequence[bytes],
        job_profile: JobProfile,
        vision_fallback_text: str = "",
    ) -> ParsedResume:
        body = resume_text or "(résumé supplied as page images)"
        return await self._generate(
            system=NAIVE_SYSTEM,
            user=f"{profile_to_prompt(job_profile)}\n\nRÉSUMÉ:\n{body}",
            images=images,
            schema=ParsedResume,
        )


class OpenAIClient(RemoteLLMClient):
    """OpenAI structured outputs (``chat.completions.parse``)."""

    name = "openai"

    def __init__(self, api_key: str, model: str, timeout: float) -> None:
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=api_key, timeout=timeout)
        self._model = model

    async def _generate(
        self, *, system: str, user: str, images: Sequence[bytes], schema: type[T]
    ) -> T:
        content: list[dict[str, Any]] = [{"type": "text", "text": user}]
        for img in images:
            b64 = base64.b64encode(img).decode()
            content.append(
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
            )
        messages: list[Any] = [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ]
        try:
            completion = await self._client.chat.completions.parse(
                model=self._model, messages=messages, response_format=schema, temperature=0.2
            )
        except Exception as exc:
            raise LLMError(f"OpenAI request failed: {exc}") from exc
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise LLMError("OpenAI returned no parsable output (possible refusal).")
        return parsed


def _is_fatal(code: int | None, message: str) -> bool:
    """Errors no other model can fix (bad API key)."""
    low = message.lower()
    return code == 401 or "api key not valid" in low or "api_key_invalid" in low


class GeminiClient(RemoteLLMClient):
    """Gemini structured outputs with **model cascading** and **exponential backoff**.

    One *round* tries every model in ``models`` in order; the first success wins. Per-model
    failures (503 overloaded, 429 quota, 5xx, timeouts, truncated/invalid JSON, 400) just move
    on to the next model. If a whole round fails, sleep ``base * 2**round`` seconds (jittered,
    capped) and run the cascade again. 404 marks a model unusable for the process lifetime and a
    bad API key aborts immediately.
    """

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        models: Sequence[str],
        timeout: float,
        *,
        max_rounds: int = 4,
        backoff_base: float = 2.0,
        backoff_max: float = 30.0,
        concurrency: int = 2,
    ) -> None:
        from google import genai

        if not models:
            raise ValueError("At least one Gemini model is required.")
        self._client: Any = genai.Client(api_key=api_key)
        self._models = list(models)
        self._dead: set[str] = set()
        self._timeout = timeout
        self._max_rounds = max(1, max_rounds)
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._slots = asyncio.Semaphore(max(1, concurrency))

    def _config(self, model: str, system: str, schema: type[BaseModel]) -> Any:
        from google.genai import types

        extra: dict[str, Any] = {}
        if "2.5-flash" in model:  # stop hidden 'thinking' tokens from truncating the JSON
            extra["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        return types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            temperature=0.2,
            max_output_tokens=16384,
            **extra,
        )

    async def _generate(
        self, *, system: str, user: str, images: Sequence[bytes], schema: type[T]
    ) -> T:
        from google.genai import errors, types

        parts: list[Any] = [user]
        parts += [types.Part.from_bytes(data=img, mime_type="image/png") for img in images]
        failures: dict[str, str] = {}
        for round_no in range(self._max_rounds):
            live = [m for m in self._models if m not in self._dead]
            if not live:
                break
            for model in live:
                try:
                    async with self._slots:
                        response = await asyncio.wait_for(
                            self._client.aio.models.generate_content(
                                model=model,
                                contents=parts,
                                config=self._config(model, system, schema),
                            ),
                            timeout=self._timeout,
                        )
                    text = (response.text or "").strip()
                    if not text:
                        raise LLMError("empty response")
                    result = schema.model_validate_json(text)
                except errors.APIError as exc:
                    code = getattr(exc, "code", None)
                    msg = str(getattr(exc, "message", None) or exc)[:200]
                    if _is_fatal(code, msg):
                        raise LLMError(f"Gemini rejected the API key: {msg}") from exc
                    if code == 404:
                        self._dead.add(model)
                    failures[model] = f"{code}: {msg}"
                    logger.warning("Gemini %s failed (%s: %s) -> next model", model, code, msg)
                    continue
                except (ValidationError, LLMError, TimeoutError) as exc:
                    failures[model] = f"{type(exc).__name__}: {str(exc)[:160]}"
                    logger.warning("Gemini %s unusable (%s) -> next model", model, failures[model])
                    continue
                except Exception as exc:  # network resets, DNS, etc.
                    failures[model] = f"{type(exc).__name__}: {str(exc)[:160]}"
                    logger.warning("Gemini %s error (%s) -> next model", model, failures[model])
                    continue
                if model != self._models[0]:
                    logger.info("Gemini request served by fallback model %s", model)
                return result
            if round_no < self._max_rounds - 1:
                delay = min(self._backoff_max, self._backoff_base * 2**round_no)
                delay = random.uniform(delay / 2, delay)
                logger.warning(
                    "All Gemini models failed (round %d/%d); backing off %.1fs",
                    round_no + 1,
                    self._max_rounds,
                    delay,
                )
                await asyncio.sleep(delay)
        detail = "; ".join(f"{m} -> {why}" for m, why in failures.items()) or "no usable model"
        raise LLMError(f"All Gemini models failed after {self._max_rounds} round(s): {detail}")


class MockLLMClient(BaseLLMClient):
    """Offline deterministic backend (no API key needed).

    * ``analyze_job`` — vocabulary-based skill extraction (Python, Docker, PyTorch, ...).
    * ``extract_resume`` — heuristic Markdown parser (honours inline links).
    * ``tailor_resume`` — re-orders bullets/skills by profile relevance.
    * ``parse_and_tailor`` — behaves like a naive single-pass LLM: it only sees flattened text,
      so there are no URIs; if a *flat URL list* is present it attaches URLs to projects
      positionally (round-robin), simulating silent misattribution.
    """

    name = "mock"

    async def analyze_job(self, *, job_description: str) -> JobProfile:
        return heuristic_job_profile(job_description)

    async def extract_resume(self, *, resume_markdown: str) -> ParsedResume:
        return parse_markdown_resume(resume_markdown)

    async def tailor_resume(self, *, resume: ParsedResume, job_profile: JobProfile) -> ParsedResume:
        return heuristic_tailor(resume, job_profile)

    async def parse_and_tailor(
        self,
        *,
        resume_text: str,
        images: Sequence[bytes],
        job_profile: JobProfile,
        vision_fallback_text: str = "",
    ) -> ParsedResume:
        text = resume_text or vision_fallback_text  # a VLM sees pixels, never URIs
        body, _, url_block = text.partition(FLAT_URL_MARKER)
        urls = [u.strip() for u in url_block.splitlines() if u.strip()]
        parsed = parse_markdown_resume(body)
        slot = 0
        for url in urls:
            label = label_from_url(url)
            link = ProjectLink(label=label, url=url, anchor_context=None)
            if label in ("Email", "LinkedIn") or not parsed.projects:
                parsed.global_links.append(link)
            else:
                parsed.projects[slot % len(parsed.projects)].links.append(link)
                slot += 1
        return heuristic_tailor(parsed, job_profile)


@lru_cache
def get_llm_client() -> BaseLLMClient:
    """Pick Gemini/OpenAI when a key is configured, else the mock backend."""
    s = get_settings()
    openai_key = (s.openai_api_key or "").strip()
    gemini_key = (s.gemini_api_key or "").strip()
    provider = s.llm_provider
    if provider == "auto":
        provider = "gemini" if gemini_key else "openai" if openai_key else "mock"
    if provider == "gemini" and gemini_key:
        return GeminiClient(
            gemini_key,
            s.gemini_model_list,
            s.llm_timeout_seconds,
            max_rounds=s.gemini_max_rounds,
            backoff_base=s.gemini_backoff_base,
            backoff_max=s.gemini_backoff_max,
            concurrency=s.gemini_max_concurrency,
        )
    if provider == "openai" and openai_key:
        return OpenAIClient(openai_key, s.openai_model, s.llm_timeout_seconds)
    return MockLLMClient()
