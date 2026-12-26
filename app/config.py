"""All settings come from environment variables, so the same code runs locally and in production."""
import os


def _db_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///twiggy.db")
    # Neon/Supabase hand out postgres:// URLs; SQLAlchemy needs the driver name.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _db_url()
DATA_DIR = os.getenv("DATA_DIR", "data")
PORT = int(os.getenv("PORT", "8000"))
MCP_URL = os.getenv("MCP_URL", f"http://127.0.0.1:{PORT}/mcp")

# Any OpenAI-compatible endpoint with tool calling (Gemini, Groq, OpenRouter).
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.8-flash")
# USD per 1M tokens, used only for the cost column in evals.
LLM_PRICE_IN = float(os.getenv("LLM_PRICE_IN", "0"))
LLM_PRICE_OUT = float(os.getenv("LLM_PRICE_OUT", "0"))

HIGH_VALUE_LIMIT = 2000          # rupees; above this we ask a second time
CONFIRMATION_TTL = int(os.getenv("CONFIRMATION_TTL", "300"))
ORDER_STEP_SECONDS = int(os.getenv("ORDER_STEP_SECONDS", "20"))
DELIVERY_SPEED_KMPH = float(os.getenv("DELIVERY_SPEED_KMPH", "20"))
# "HH:MM" pins the clock used for opening hours (tests and evals).
FAKE_TIME = os.getenv("FAKE_TIME", "")
