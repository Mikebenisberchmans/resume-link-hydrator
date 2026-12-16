# Link-safe Resume Tailor

```bash
uv sync                                   # install deps (creates .venv)
cp .env.example .env                      # optional: add OPENAI_API_KEY or GEMINI_API_KEY
uv run pytest -q                          # run tests
uv run ruff check . && uv run mypy app tests
uv run uvicorn app.main:app --reload      # http://127.0.0.1:8000/docs
```
Without an API key the app runs in deterministic **mock** mode (see `/health`).
