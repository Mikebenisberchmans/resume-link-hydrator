# Resume Parse: Backend

FastAPI service that parses PDF/DOCX resumes, tailors them to a job description (JD), and **keeps every embedded hyperlink attached to the right project**. It includes a deliberately naive baseline pipeline so the difference can be benchmarked side by side.

## Why

Most resume parsers flatten a file to plain text or images, which strips the PDF link layer. A project's `GitHub` and `Live Demo` links get dropped or attached to the wrong project. This backend binds each link to its exact anchor text and project *before* any LLM sees the document, then re-attaches links deterministically afterwards.

## Quick start

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                    # install dependencies
cp .env.example .env                       # optional: add GEMINI_API_KEY or OPENAI_API_KEY
uv run uvicorn app.main:app --reload       # http://127.0.0.1:8000
```

- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`
- With no API key the app runs in an offline **mock** mode (check `GET /health`). Use it for demos and tests.

```bash
uv run pytest -q                           # tests (always offline, forced to mock mode)
uv run ruff check . && uv run mypy app tests
```

## API

Base path `/api/v1/resume`. Uploads are `multipart/form-data`. Accepted files: PDF and DOCX, max 10 MB.

| Method | Route | Purpose |
|---|---|---|
| GET | `/health` | Liveness and active LLM backend (`mock`, `gemini` or `openai`) |
| POST | `/api/v1/resume/tailor` | Parse and tailor a resume with one pipeline |
| POST | `/api/v1/resume/compare` | Run both pipelines concurrently and diff them |

### `POST /tailor`

| Field | Required | Notes |
|---|---|---|
| `file` | yes | PDF or DOCX |
| `job_description` | yes | Non-empty text |
| `pipeline_mode` | no | `hybrid_link_safe` (default) or `naive_broken`. Form field or query parameter. |
| `naive_strategy` | no | Baseline only: `plain_text` (default), `flat_url_list`, `raster` (PDF only) |

Returns `TailorResponse`:

```text
tailored_resume   full_name, email, global_links[], experience[], projects[], skills[]
                  project = { project_id, title, bullets[], links[{label, url, anchor_context}] }
tailored_markdown resume rendered as Markdown
diagnostics       pipeline_mode, extracted_uri_count, preserved_uri_count,
                  dropped_uris[], misaligned_uris[], hallucinated_uris[]
job_profile       role_title, must_have[], nice_to_have[], responsibilities[], keywords[]
```

### `POST /compare`

Takes `file`, `job_description` and optional `naive_strategy`. Returns `hybrid_result`, `naive_result` (both `TailorResponse`) and `diff_summary` (`total_uris`, `hybrid_preserved`, `naive_preserved`, preservation rates, `recovered_links[]`, `summary`).

### Errors

Errors are `{"detail": ...}`.

| Status | Cause |
|---|---|
| 400 | Empty file |
| 413 | File too large |
| 415 | Not a PDF or DOCX |
| 422 | Corrupted or password-protected file, no extractable text (scanned PDF), `raster` with DOCX, or a missing form field (`detail` is then a list) |
| 502 | All LLM models failed after retries (`detail` lists each model's error) |

## Pipelines

**`hybrid_link_safe`**

1. **Dual-stream extraction:** PyMuPDF reads text spans (with per-character boxes) and URI annotations together. Columns are ordered by gutter detection. DOCX resolves `<w:hyperlink r:id>` against the file's relationships.
2. **Spatial binding:** each link rectangle is matched to the text under it by overlap ratio, with a nearest-line fallback for offset boxes. The Markdown is hydrated with `[anchor](uri)`.
3. **Schema-constrained LLM extraction and tailoring:** projects get `proj_1…proj_n` IDs, and a `{project_id: links}` snapshot is taken before tailoring. The LLM is told not to touch IDs or invent URLs.
4. **Deterministic reconciliation:** links are re-attached by `project_id` from the source file. Whatever the LLM returned for links is discarded, then an audit reports preserved, dropped, misaligned and hallucinated URIs.

**`naive_broken`**: a simulated baseline, not a known system. The LLM sees only flattened text (`plain_text`), text plus a loose URL list (`flat_url_list`, which misattributes links), or page images (`raster`). The link-aware extractor is used only to audit the result.

## LLM layer

- **Job-description layer:** the JD is capped at 12,000 characters and condensed into canonical skills (Python, Docker, PyTorch…) in `job_profile`. Tailoring prompts use this profile, not the raw JD. If the LLM fails, an offline vocabulary extractor takes over.
- **Gemini model cascade:** models in `GEMINI_MODELS` are tried in order. A 503, 429, 5xx, timeout, empty or invalid JSON, or a 400 moves to the next model, and a 404 marks the model dead for the process. If a whole pass fails, it backs off 2s/4s/8s (capped at 30s, with jitter) and retries, up to `GEMINI_MAX_ROUNDS`. An invalid API key fails immediately.
- OpenAI is supported with structured outputs, using a single model and no cascade.

## Configuration (`.env`)

| Variable | Default | Description |
|---|---|---|
| `LLM_PROVIDER` | `auto` | `auto` (Gemini, then OpenAI, then mock), `gemini`, `openai`, `mock` |
| `GEMINI_API_KEY` | none | Also accepts `GOOGLE_API_KEY` |
| `GEMINI_MODELS` | `gemini-2.5-flash,gemini-3.5-flash,gemini-flash-latest,gemini-2.5-flash-lite,gemini-3.1-flash-lite` | Cascade order, best first |
| `GEMINI_MAX_ROUNDS` | `4` | Full cascade passes before giving up |
| `GEMINI_BACKOFF_BASE` / `GEMINI_BACKOFF_MAX` | `2` / `30` | Backoff seconds |
| `GEMINI_MAX_CONCURRENCY` | `2` | Simultaneous Gemini calls |
| `LLM_TIMEOUT_SECONDS` | `60` | Per attempt |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | none / `gpt-4o` | OpenAI settings |
| `MAX_JD_CHARS` | `12000` | JD length cap |
| `MAX_UPLOAD_MB` | `10` | Upload limit |
| `CORS_ORIGINS` | `["*"]` | JSON list of allowed origins |

## Project structure

```text
app/
├── main.py                  # app, CORS, lifespan, /health
├── config.py                # settings (.env)
├── schemas/resume.py        # Pydantic v2 models
├── extractors/              # pdf_hybrid, docx_hybrid, naive_extractor, base
├── pipelines/               # hybrid_pipeline, naive_pipeline, compare, common (audit, JD profile)
├── services/                # llm_client (Gemini/OpenAI/mock), heuristic (offline parser)
└── routers/resume.py        # API routes
tests/                       # in-memory PDF/DOCX fixtures, pipeline + resilience tests
```

## Limitations

- Scanned (image-only) PDFs are not supported; there is no OCR.
- Column detection is tested on synthetic one- and two-column layouts, so unusual real-world layouts may parse imperfectly.
- DOCX text boxes are not read.
- The schema has no education, phone, location or summary fields.
- No authentication or rate limiting, and results are not stored.
- In mock mode, tailoring only re-orders bullets and skills by JD relevance.