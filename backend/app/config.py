"""All settings in one place. Values are read from environment variables when present.

Local secrets (the LLM API key) live in <project root>/.env, which git ignores.
Real environment variables always take precedence over values in .env.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# credresolve-agent/ (two levels above this file: app/ -> backend/ -> project root)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIR = PROJECT_ROOT / "runtime"
ENV_FILE = PROJECT_ROOT / ".env"


def load_env_file(path: Path = ENV_FILE) -> bool:
    """Load KEY=value lines from .env into the process environment, without overriding
    variables that are already set. Returns False if the file does not exist."""
    return load_dotenv(path, override=False)


load_env_file()

# Demo mode exposes the seeded users' tokens so the UI can switch users.
# It must be turned off for anything other than a local demo.
DEMO_MODE = os.environ.get("DEMO_MODE", "true").lower() == "true"

# Agent limits and code-enforced escalation triggers (used from Stage 3/4 onwards).
MAX_STEPS_PER_TURN = 8
MAX_FIX_ATTEMPTS = 2
MAX_TOOL_ERRORS_IN_ROW = 3
MAX_RECLASSIFICATIONS = 2
MAX_VALIDATION_REJECTIONS = 2
MAX_TOKENS_PER_CASE = 200_000

# Per-turn budgets for the agent loop (Stage 4). Every turn is bounded by ALL of these.
MAX_TOOL_CALLS_PER_RESPONSE = 3      # extra tool calls in one model reply are refused
MAX_TOOL_CALLS_PER_TURN = 12
MAX_TOKENS_PER_TURN = 60_000         # input + output tokens across all model calls in the turn
MAX_COST_PER_TURN_USD = 0.05
MAX_FORMAT_CORRECTIONS = 1           # replies without a tool call get one correction, then the turn stops
TOOL_RESULT_CHARS = 3000             # tool output shown to the model is cut to this length
LLM_MAX_RETRIES = 2                  # retries for rate limits / server errors / timeouts
LLM_RETRY_BACKOFF_SECONDS = (1.0, 3.0)

# Follow-up rules (app/followups.py), run manually by an admin.
FOLLOWUP_APPROVAL_HOURS = 24         # pending approval older than this -> remind approvers
FOLLOWUP_BLOCKED_HOURS = 24          # ticket blocked this long -> tell PMs
FOLLOWUP_TICKET_STALE_DAYS = 3       # open/in-progress ticket untouched this long -> remind engineers
FOLLOWUP_VALIDATION_HOURS = 48       # case waiting for the requester this long -> remind requester
FOLLOWUP_REMIND_EVERY_HOURS = 24     # never remind about the same thing more often than this

# Bounds for what the trace stores (app/trace.py).
TRACE_MAX_STRING = 2000      # characters kept from any single string value
TRACE_MAX_ITEMS = 50         # items kept from any list / keys kept from any dict
TRACE_MAX_DEPTH = 4          # nesting levels kept
TRACE_EXCERPT_CHARS = 500    # length of the human-readable excerpt


def app_db_path() -> Path:
    """Read at call time (not import time) so tests can point to a temporary database."""
    return Path(os.environ.get("APP_DB_PATH", RUNTIME_DIR / "app.db"))


# --- Sandbox (Stage 2) --------------------------------------------------------
SANDBOX_TEMPLATE_DIR = PROJECT_ROOT / "sandbox_template"
SANDBOX_COMMAND_TIMEOUT = 30     # seconds for sandbox CLI / git commands
SANDBOX_TEST_TIMEOUT = 60        # seconds for a sandbox pytest run


def sandbox_repo_dir() -> Path:
    """The agent's working copy of the sandbox (a git repo). Read at call time for tests."""
    return Path(os.environ.get("SANDBOX_REPO_DIR", RUNTIME_DIR / "sandbox_repo")).resolve()


def sandbox_db_path() -> Path:
    """Sandbox data lives OUTSIDE the repo, so file tools can never reach or edit it."""
    return Path(os.environ.get("SANDBOX_DB_PATH", RUNTIME_DIR / "sandbox.db")).resolve()


def sandbox_home_dir() -> Path:
    """An empty HOME for sandbox subprocesses (no access to the real user's config)."""
    return sandbox_repo_dir().parent / "sandbox_home"


# --- LLM provider (adapter: app/llm/openai_compat.py) -------------------------------
# Known providers and their default base URL. All speak the OpenAI-compatible chat API.
PROVIDER_DEFAULT_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "openai_compat": "",            # any other OpenAI-compatible server: LLM_BASE_URL required
}


@dataclass(frozen=True)
class LLMSettings:
    provider: str
    model: str
    base_url: str
    api_key: str = field(repr=False)          # never shown by repr(), print() or tracebacks of this object
    tool_choice_required: bool = True
    timeout_seconds: float = 60.0
    max_output_tokens: int = 1500
    app_title: str = ""
    app_url: str = ""
    input_cost_per_m: float = 0.10            # USD per million tokens, used when the provider reports no cost
    output_cost_per_m: float = 0.50

    def problems(self) -> list[str]:
        found = []
        if not self.provider:
            found.append("LLM_PROVIDER is not set")
        elif self.provider not in PROVIDER_DEFAULT_BASE_URLS:
            found.append(f"unknown LLM_PROVIDER '{self.provider}' (use: {', '.join(PROVIDER_DEFAULT_BASE_URLS)})")
        if not self.api_key:
            found.append("LLM_API_KEY is empty")
        if not self.model:
            found.append("LLM_MODEL is empty")
        if not self.base_url.startswith("https://"):
            found.append("LLM_BASE_URL must start with https://")
        return found

    def is_configured(self) -> bool:
        return not self.problems()

    def describe(self) -> dict:
        """Safe summary for logs and terminals: the key is reported only as set/missing."""
        return {
            "provider": self.provider or None, "model": self.model or None, "base_url": self.base_url or None,
            "api_key": "set" if self.api_key else "missing",
            "tool_choice_required": self.tool_choice_required, "timeout_seconds": self.timeout_seconds,
            "max_output_tokens": self.max_output_tokens, "configured": self.is_configured(),
            "problems": self.problems(),
        }


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _env_number(name: str, default, cast):
    try:
        return cast(_env(name)) if _env(name) else default
    except ValueError:
        return default


def llm_settings() -> LLMSettings:
    """Read the LLM configuration at call time (so tests can change it)."""
    provider = _env("LLM_PROVIDER").lower()
    return LLMSettings(
        provider=provider,
        model=_env("LLM_MODEL"),
        base_url=(_env("LLM_BASE_URL") or PROVIDER_DEFAULT_BASE_URLS.get(provider, "")).rstrip("/"),
        api_key=_env("LLM_API_KEY"),
        tool_choice_required=_env("LLM_TOOL_CHOICE_REQUIRED").lower() != "false",
        timeout_seconds=_env_number("LLM_TIMEOUT_SECONDS", 60.0, float),
        max_output_tokens=_env_number("LLM_MAX_OUTPUT_TOKENS", 1500, int),
        app_title=_env("LLM_APP_TITLE"),
        app_url=_env("LLM_APP_URL"),
        input_cost_per_m=_env_number("LLM_INPUT_COST_PER_M", 0.10, float),
        output_cost_per_m=_env_number("LLM_OUTPUT_COST_PER_M", 0.50, float),
    )


def llm_configured() -> bool:
    """True only when provider, base URL, model and API key are all present and valid."""
    return llm_settings().is_configured()


if __name__ == "__main__":
    # `python -m app.config` (from backend/): check the configuration without revealing the key.
    print(json.dumps({"env_file": str(ENV_FILE), "env_file_exists": ENV_FILE.exists(),
                      "llm": llm_settings().describe()}, indent=2))
