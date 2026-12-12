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


def auth(username: str) -> dict:
    """Request headers for a seeded demo user."""
    return {"X-User-Token": f"tok-{username}"}
