# Resume Parse — Frontend

React 19 + Vite + TypeScript (strict) + Tailwind CSS v4. Talks to the FastAPI backend in `../backend` (never modified).

## Setup

Requires Node 20.19+ (or 22+).

```powershell
cd resume-parse\frontend
copy .env.example .env      # macOS/Linux: cp .env.example .env
npm install
npm run dev                 # http://localhost:5173
```

Start the backend separately so it listens on `http://127.0.0.1:8000` (see `../backend`). To point elsewhere, edit `VITE_API_BASE_URL` in `.env`.

## Sample kit

Put your resume at `frontend/public/sample/resume.pdf`. The home screen's **Sample kit** card loads it together with a sample Data Scientist job description (`src/sampleData.ts`) in one click.

## Scripts

| Command | What it does |
| --- | --- |
| `npm run dev` | Dev server with HMR |
| `npm run build` | Type-check (`tsc --noEmit`) then production build to `dist/` |
| `npx tsc --noEmit` | Type-check only |
| `npm run preview` | Serve the production build |

## Structure

```
src/
  styles/tokens.css      Design tokens extracted from the Elip screenshots (single source of truth)
  styles/index.css       Tailwind wired to the tokens + @media print rules
  api.ts                 fetch client: FormData, 180s timeout, AbortController, error mapping
  bestResult.ts          "Use best result" selection rule (spec section 6)
  components/            ResumeSheet, LinkAudit, UploadPanel, SampleKit, ui primitives
  App.tsx                state, views (Upload / Result), actions
```

## Behaviours worth knowing

- **DOCX guard:** choosing a `.docx` disables "Page images (PDF only)" and resets the strategy to `plain_text`.
- **Email dedupe:** if `global_links` already holds the `mailto:` link for `email`, it renders once.
- **Hidden sections:** empty arrays hide their heading; education/phone/location/summary are never rendered.
- **One Run button:** it calls `/api/v1/resume/compare`, so a single run returns both the Link-safe and the Baseline result. They appear as tabs in the result view, and the best one is selected automatically.
- **Download PDF:** `window.print()`; the print stylesheet hides everything except the resume sheet and keeps links clickable. Choose "Save as PDF" in the print dialog.
- **Safe links:** only `http(s)`, `mailto:` and `tel:` URLs become anchors; anything else renders as plain text.
- Results stay in React state, so switching tabs never needs a re-upload. Changing the file or job description starts a fresh result set on the next run.
