import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def sandbox_db(tmp_path, monkeypatch):
    """Each test gets its own copy of the seed data, so tests never touch the shared database."""
    db = tmp_path / "test_collections.db"
    conn = sqlite3.connect(db)
    conn.executescript((ROOT / "data" / "seed_sandbox.sql").read_text())
    conn.commit()
    conn.close()
    monkeypatch.setenv("SANDBOX_DB", str(db))
