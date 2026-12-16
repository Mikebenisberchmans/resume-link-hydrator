"""Force offline mock mode so tests never call (or bill) a real LLM, whatever is in .env."""

import os

os.environ["LLM_PROVIDER"] = "mock"
