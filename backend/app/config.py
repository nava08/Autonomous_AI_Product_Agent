"""All settings in one place. Values are read from environment variables when present."""
import os
from pathlib import Path

# credresolve-agent/ (two levels above this file: app/ -> backend/ -> project root)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIR = PROJECT_ROOT / "runtime"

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


def llm_configured() -> bool:
    """True only when a real LLM provider has been configured (Stage 4)."""
    return bool(os.environ.get("LLM_PROVIDER"))
