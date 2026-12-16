"""LLM wrapper: Gemini / OpenAI structured outputs with a deterministic mock fallback."""

from __future__ import annotations

import base64
import json
from abc import ABC, abstractmethod
from collections.abc import Sequence
from functools import lru_cache
from typing import Any, TypeVar

from pydantic import BaseModel

from app.config import get_settings
from app.extractors.base import FLAT_URL_MARKER
from app.schemas.resume import ParsedResume, ProjectLink
from app.services.heuristic import (
    heuristic_tailor,
    label_from_url,
    parse_markdown_resume,
)

T = TypeVar("T", bound=BaseModel)

EXTRACT_SYSTEM = """You convert résumé Markdown into the provided JSON schema.
- Links appear inline as [anchor](url). Copy every url VERBATIM; never invent, shorten or
  normalise a url. Each link belongs to the project in which it appears; links in the header,
  contact, experience or education areas go to global_links. label = anchor text.
- Assign project_id values 'proj_1', 'proj_2', ... in document order.
- Do not add facts that are not in the résumé."""

TAILOR_SYSTEM = """You tailor an already-parsed résumé (JSON) to a job description.
- Rewrite and re-order bullets and skills to emphasise relevance to the job. Never invent
  employers, dates, metrics or experience.
- Do NOT change any project_id, project order, or the 'links' / 'global_links' arrays, and
  never invent URLs. Return the complete résumé JSON."""

NAIVE_SYSTEM = """Parse the résumé below into the provided schema and tailor it to the job
description in a single pass. Use project_id 'proj_1', 'proj_2', ... Include any links you can."""


class LLMError(RuntimeError):
    """Raised when the upstream model call fails or returns nothing usable."""


class BaseLLMClient(ABC):
    """High-level operations the pipelines need."""

    name: str = "base"

    @abstractmethod
    async def extract_resume(self, *, resume_markdown: str) -> ParsedResume:
        """Extract a :class:`ParsedResume` from link-hydrated Markdown."""

    @abstractmethod
    async def tailor_resume(self, *, resume: ParsedResume, job_description: str) -> ParsedResume:
        """Tailor bullets/skills to the job description without touching ids or links."""

    @abstractmethod
    async def parse_and_tailor(
        self,
        *,
        resume_text: str,
        images: Sequence[bytes],
        job_description: str,
        vision_fallback_text: str = "",
    ) -> ParsedResume:
        """Single-pass parse + tailor (naive pipeline)."""


class RemoteLLMClient(BaseLLMClient):
    """Prompting shared by the Gemini and OpenAI backends."""

    @abstractmethod
    async def _generate(
        self, *, system: str, user: str, images: Sequence[bytes], schema: type[T]
    ) -> T: ...

    async def extract_resume(self, *, resume_markdown: str) -> ParsedResume:
        return await self._generate(
            system=EXTRACT_SYSTEM,
            user=f"RÉSUMÉ (Markdown):\n\n{resume_markdown}",
            images=(),
            schema=ParsedResume,
        )

    async def tailor_resume(self, *, resume: ParsedResume, job_description: str) -> ParsedResume:
        return await self._generate(
            system=TAILOR_SYSTEM,
            user=f"JOB DESCRIPTION:\n{job_description}\n\nRÉSUMÉ JSON:\n{resume.model_dump_json()}",
            images=(),
            schema=ParsedResume,
        )

    async def parse_and_tailor(
        self,
        *,
        resume_text: str,
        images: Sequence[bytes],
        job_description: str,
        vision_fallback_text: str = "",
    ) -> ParsedResume:
        body = resume_text or "(résumé supplied as page images)"
        return await self._generate(
            system=NAIVE_SYSTEM,
            user=f"JOB DESCRIPTION:\n{job_description}\n\nRÉSUMÉ:\n{body}",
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


class GeminiClient(RemoteLLMClient):
    """Gemini structured outputs via ``response_json_schema``."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout: float) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._timeout = timeout

    async def _generate(
        self, *, system: str, user: str, images: Sequence[bytes], schema: type[T]
    ) -> T:
        from google.genai import types

        parts: list[Any] = [user]
        parts += [types.Part.from_bytes(data=img, mime_type="image/png") for img in images]
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            temperature=0.2,
        )
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model, contents=parts, config=config
            )
            return schema.model_validate_json(response.text or "")
        except Exception as exc:
            raise LLMError(f"Gemini request failed: {exc}") from exc


class MockLLMClient(BaseLLMClient):
    """Offline deterministic backend (no API key needed).

    * ``extract_resume`` — heuristic Markdown parser (honours inline links).
    * ``tailor_resume`` — keyword-based bullet/skill re-ordering.
    * ``parse_and_tailor`` — behaves like a naive single-pass LLM: it only sees flattened text,
      so there are no URIs; if a *flat URL list* is present it attaches URLs to projects
      positionally (round-robin), simulating silent misattribution.
    """

    name = "mock"

    async def extract_resume(self, *, resume_markdown: str) -> ParsedResume:
        return parse_markdown_resume(resume_markdown)

    async def tailor_resume(self, *, resume: ParsedResume, job_description: str) -> ParsedResume:
        return heuristic_tailor(resume, job_description)

    async def parse_and_tailor(
        self,
        *,
        resume_text: str,
        images: Sequence[bytes],
        job_description: str,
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
        return heuristic_tailor(parsed, job_description)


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
        return GeminiClient(gemini_key, s.gemini_model, s.llm_timeout_seconds)
    if provider == "openai" and openai_key:
        return OpenAIClient(openai_key, s.openai_model, s.llm_timeout_seconds)
    return MockLLMClient()


def dump_for_debug(resume: ParsedResume) -> str:
    """Pretty JSON, handy in logs."""
    return json.dumps(resume.model_dump(), indent=2)
