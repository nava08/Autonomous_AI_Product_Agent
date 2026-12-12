import pytest
from fastapi.testclient import TestClient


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
