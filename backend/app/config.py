"""Application settings loaded from environment variables / ``.env``."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

#: Gemini cascade (tried in order). Override with GEMINI_MODELS="a,b,c".
DEFAULT_GEMINI_MODELS = (
    "gemini-2.5-flash,gemini-3.5-flash,gemini-flash-latest,"
    "gemini-2.5-flash-lite,gemini-3.1-flash-lite"
)


class Settings(BaseSettings):
    """Runtime configuration. Missing LLM keys put the app in mock mode."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_provider: Literal["auto", "openai", "gemini", "mock"] = "auto"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o"
    gemini_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    gemini_models: str = DEFAULT_GEMINI_MODELS  # comma-separated cascade, best first
    gemini_max_rounds: int = 4  # full passes over the cascade before giving up
    gemini_backoff_base: float = 2.0  # seconds; delay = base * 2**round (+ jitter)
    gemini_backoff_max: float = 30.0
    gemini_max_concurrency: int = 2  # simultaneous Gemini calls
    llm_timeout_seconds: float = 60.0  # per attempt
    max_jd_chars: int = 12000
    max_upload_mb: int = 10
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    @property
    def gemini_model_list(self) -> list[str]:
        """The cascade as a clean list (blank entries and duplicates removed)."""
        return list(dict.fromkeys(m.strip() for m in self.gemini_models.split(",") if m.strip()))


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings object."""
    return Settings()
