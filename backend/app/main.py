"""FastAPI application entry point."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers.resume import router as resume_router
from app.services.llm_client import BaseLLMClient, get_llm_client

logger = logging.getLogger("resume_tailor")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialise the LLM backend once at startup."""
    client = get_llm_client()
    app.state.llm_backend = client.name
    logger.info(
        "LLM backend: %s%s", client.name, " (no API key set)" if client.name == "mock" else ""
    )
    yield


app = FastAPI(
    title="Link-safe Resume Tailor",
    version="0.1.0",
    description="Parses PDF/DOCX resumes, tailors them to a JD and preserves embedded hyperlinks.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(resume_router, prefix="/api/v1/resume", tags=["resume"])


@app.get("/health", tags=["meta"])
async def health(llm: Annotated[BaseLLMClient, Depends(get_llm_client)]) -> dict[str, str]:
    """Liveness probe; also reports which LLM backend is active."""
    return {"status": "ok", "llm_backend": llm.name}
