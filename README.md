# Resume Parse

Upload a resume (PDF or DOCX), paste a job description, and get back a resume tailored to that job, with **every hyperlink still attached to the project it belongs to**.

**Live frontend:** https://frontend-resume-parse.vercel.app/

## The problem

Most resume parsers flatten a file to plain text or page images. That strips the PDF link layer, so a project's `GitHub` and `Live Demo` links are dropped or end up under the wrong project.

This project binds each link to its exact anchor text and project *before* any LLM sees the document, then re-attaches links deterministically after tailoring. The LLM never gets to touch URLs, so it cannot lose, move or invent them.

A single **Run** produces two results so the difference is visible:

| Result | What it is |
| --- | --- |
| **Link-safe pipeline** | Reads text and the link layer together, binds links to projects, re-attaches them by `project_id` after tailoring. |
| **Baseline (assumed naive parser)** | A simulated typical parser that flattens the file. It is our *assumption* of how such parsers behave, not a known system, so treat the comparison as illustrative. |

## Repository layout

```text
resume-parse/
├── backend/     FastAPI service: parsing, link binding, tailoring, audit
└── frontend/    React + Vite + TypeScript + Tailwind app
```

- Backend details: [`backend/README.md`](backend/README.md)
- Frontend details: [`frontend/README.md`](frontend/README.md)

## How it works

```text
PDF / DOCX
   │
   ▼
Dual-stream extraction ── text spans + URI annotations read together
   │
   ▼
Spatial binding ───────── each link rectangle matched to the text under it
   │
   ▼
Schema-constrained LLM ── extract + tailor; project IDs proj_1…proj_n,
   │                      links are snapshotted and never given to the model
   ▼
Deterministic reconcile ─ links re-attached by project_id from the source file
   │
   ▼
Audit ─────────────────── preserved / dropped / misaligned / hallucinated URIs
```

The frontend never parses resumes itself. It calls the API, renders the returned JSON as a resume, and visualises the link audit.

## Using the app

1. Open the live frontend, or run it locally (below).
2. Click **Load sample** in the Sample kit card to fill in a sample resume and a Data Scientist job description, or upload your own PDF/DOCX and paste a job description.
3. Click **Run**. One call to `POST /api/v1/resume/compare` returns both results.
4. On the Result screen, switch between **Link-safe pipeline** and **Baseline**. The best one is selected automatically with a *Best Result* badge and the reason.
5. Use the **Link audit** panel to verify links: preserved ratio, dropped and misaligned URLs, hallucination warnings. Hover a project in the resume to highlight its links, and vice versa.
6. Export with **Download PDF** (print stylesheet, links stay clickable), **Copy Markdown** or **Copy JSON**.

The baseline strategy dropdown has three options: plain text only, text plus a loose URL list, and page images. Page images work for PDF only, so that option is disabled when a DOCX is selected.

## Run locally

Requirements: Python 3.11+ with [uv](https://docs.astral.sh/uv/), and Node 20.19+ (or 22+).

**1. Backend**

```bash
cd backend
uv sync
cp .env.example .env        # Windows PowerShell: copy .env.example .env
uv run uvicorn app.main:app --reload
```

The API is at `http://127.0.0.1:8000` (Swagger at `/docs`). With no API key set it runs in an offline **mock** mode: tailoring only re-orders bullets and skills by keyword relevance, which is enough to demo the link handling. Add `GEMINI_API_KEY` or `OPENAI_API_KEY` to `.env` for real tailoring.

**2. Frontend**

```bash
cd frontend
cp .env.example .env        # Windows PowerShell: copy .env.example .env
npm install
npm run dev                 # http://localhost:5173
```

To use **Load sample**, put your resume at `frontend/public/sample/resume.pdf`.

## Configuration

| Where | Variable | Purpose |
| --- | --- | --- |
| frontend | `VITE_API_BASE_URL` | Backend base URL (default `http://127.0.0.1:8000`) |
| backend | `LLM_PROVIDER` | `auto` (Gemini, then OpenAI, then mock), `gemini`, `openai`, `mock` |
| backend | `GEMINI_API_KEY` / `OPENAI_API_KEY` | Enables real LLM tailoring |
| backend | `CORS_ORIGINS` | JSON list of allowed origins (default `["*"]`) |

The full list of backend settings is in [`backend/README.md`](backend/README.md).

## API at a glance

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/health` | Liveness and active LLM backend (`mock`, `gemini`, `openai`) |
| POST | `/api/v1/resume/tailor` | One pipeline (`hybrid_link_safe` or `naive_broken`) |
| POST | `/api/v1/resume/compare` | Both pipelines concurrently, plus `diff_summary` |

Uploads are `multipart/form-data`, PDF or DOCX, max 10 MB. Errors are `{"detail": ...}` with `400`, `413`, `415`, `422` and `502` as documented in the backend README.

## Deployment

The frontend is deployed on Vercel at https://frontend-resume-parse.vercel.app/.

- Set `VITE_API_BASE_URL` in the Vercel project settings to the public URL of the backend, then redeploy. Vite reads it at build time.
- The backend must be served over **HTTPS**, because browsers block an HTTPS page from calling an HTTP API (mixed content).
- Make sure the backend's `CORS_ORIGINS` allows the Vercel domain (the default `["*"]` already does).
- Calls can take 10 to 60 seconds with a real LLM, so the frontend allows up to 180 seconds and offers a Cancel button.

## Tests and checks

```bash
# backend (always offline, forced to mock mode)
cd backend
uv run pytest -q
uv run ruff check . && uv run mypy app tests

# frontend
cd frontend
npx tsc --noEmit
npm run build
```

## Limitations

- Scanned (image-only) PDFs are not supported; there is no OCR.
- Column detection is tested on synthetic one- and two-column layouts, so unusual real-world layouts may parse imperfectly.
- DOCX text boxes are not read.
- The schema has no education, phone, location or summary fields, so the frontend hides those sections rather than showing placeholders.
- No authentication or rate limiting, and results are not stored.
- In mock mode, tailoring is keyword re-ordering only.
- The baseline pipeline is a simulation based on an assumption about typical parsers.