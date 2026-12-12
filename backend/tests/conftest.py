import pytest
from fastapi.testclient import TestClient


LLM_ENV_VARS = ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "LLM_TOOL_CHOICE_REQUIRED",
                "LLM_TIMEOUT_SECONDS", "LLM_MAX_OUTPUT_TOKENS", "LLM_APP_TITLE", "LLM_APP_URL",
                "LLM_INPUT_COST_PER_M", "LLM_OUTPUT_COST_PER_M")


@pytest.fixture(autouse=True)
def no_real_llm_config(monkeypatch):
    """Every test starts with NO LLM configuration, even if the developer's .env holds a real key.
    Tests can never call OpenRouter or see the key by accident."""
    for name in LLM_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    from app.llm import providers
    monkeypatch.setattr(providers, "_override", None)


@pytest.fixture
def use_provider(monkeypatch):
    """use_provider(ReplayProvider([...])) makes the agent loop talk to that provider in this test."""
    from app.llm import providers

    def install(provider):
        monkeypatch.setattr(providers, "_override", provider)
        return provider
    return install


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A test client backed by a fresh, freshly seeded database in a temp folder.
    Every test starts from the same state and never touches runtime/app.db."""
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "test_app.db"))
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    from app.seed import reset_database
    from app.main import app

    reset_database()
    with TestClient(app) as c:
        yield c


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """A fresh sandbox (git repo + sandbox.db) in a temp folder; never touches runtime/."""
    monkeypatch.setenv("SANDBOX_REPO_DIR", str(tmp_path / "sbx" / "sandbox_repo"))
    monkeypatch.setenv("SANDBOX_DB_PATH", str(tmp_path / "sbx" / "sandbox.db"))
    from app import config
    from app.sandbox_ops import reset_sandbox

    reset_sandbox()
    return config.sandbox_repo_dir()


def auth(username: str) -> dict:
    """Request headers for a seeded demo user."""
    return {"X-User-Token": f"tok-{username}"}
