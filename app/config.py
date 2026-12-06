import os
from decimal import Decimal
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT / "data"))).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
ANALYTICS_PATH = DATA_DIR / "analytics.duckdb"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'app.sqlite3'}")
SEARCH_KEY = os.getenv("BRAVE_API_KEY", "")
TAVILY_KEY = os.getenv("TAVILY_API_KEY", "")
SEARCH_PROVIDER = os.getenv("SEARCH_PROVIDER", "tavily" if TAVILY_KEY else "brave").lower()
# A larger allowance or a zero safety margin cannot accidentally enable paid usage.
TAVILY_CREDIT_LIMIT = min(1000, max(0, int(os.getenv("TAVILY_CREDIT_LIMIT", "1000"))))
TAVILY_SAFETY_CREDITS = max(50, int(os.getenv("TAVILY_SAFETY_CREDITS", "50")))


def search_enabled():
    if SEARCH_PROVIDER == "claude":
        return LLM_PROVIDER == "anthropic" and llm_enabled()
    return bool(TAVILY_KEY) if SEARCH_PROVIDER == "tavily" else bool(SEARCH_KEY) if SEARCH_PROVIDER == "brave" else False
DADATA_KEY = os.getenv("DADATA_API_KEY", "")
LLM_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "anthropic").lower()
ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_WORKSPACE = os.getenv("ANTHROPIC_WORKSPACE_ID", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-haiku-5-5")
_claude_budget = Decimal(os.getenv("CLAUDE_BUDGET_USD", "4.00"))
if not _claude_budget.is_finite() or _claude_budget < 0:
    raise ValueError("CLAUDE_BUDGET_USD должен быть неотрицательной суммой")
CLAUDE_BUDGET_NANO = int(min(_claude_budget, Decimal("4.00")) * 1_000_000_000)
CLAUDE_MAX_INPUT = min(60000, max(1, int(os.getenv("CLAUDE_MAX_INPUT_TOKENS", "60000"))))
CLAUDE_MAX_OUTPUT = min(2400, max(1, int(os.getenv("CLAUDE_MAX_OUTPUT_TOKENS", "2400"))))


def llm_enabled():
    if LLM_PROVIDER == "anthropic":
        return bool(ANTHROPIC_KEY and LLM_MODEL)
    return bool(LLM_KEY and LLM_MODEL) if LLM_PROVIDER == "openai-compatible" else False
AUTH_USERS = os.getenv("AUTH_USERS", "")
ALLOW_REMOTE_WITHOUT_AUTH = os.getenv("ALLOW_REMOTE_WITHOUT_AUTH", "false").lower() == "true"
