import sqlite3

import pytest

from app.db import get_conn

EXPECTED_TABLES = {
    "users", "settings", "cases", "knowledge_docs", "messages", "case_facts",
    "agent_steps", "classifications", "fix_attempts", "prds", "prd_versions",
    "requirement_items", "tickets", "approvals", "notifications", "audit_log",
}


def test_exactly_the_planned_tables_exist(client):
    """16 regular tables + the knowledge_fts index (FTS5 adds its own internal
    'knowledge_fts_*' tables, which are not ours and are excluded here)."""
    with get_conn() as conn:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'knowledge_fts_%'")}
    assert names == EXPECTED_TABLES | {"knowledge_fts"}
    assert len(EXPECTED_TABLES) == 16


def test_foreign_keys_enforced(client):
    with pytest.raises(sqlite3.IntegrityError):
        with get_conn() as conn:
            conn.execute("INSERT INTO messages (case_id, author_type, content) VALUES (999, 'user', 'x')")


def test_check_constraint_rejects_bad_role(client):
    with pytest.raises(sqlite3.IntegrityError):
        with get_conn() as conn:
            conn.execute("INSERT INTO users (username, name, role, api_token) VALUES ('x', 'X', 'hacker', 't')")


def test_seed_users_and_roles(client):
    with get_conn() as conn:
        roles = dict(conn.execute("SELECT username, role FROM users").fetchall())
    assert roles == {"riya": "requester", "kiran": "requester", "arjun": "pm",
                     "meera": "pm", "dev": "engineer", "admin": "admin"}


def test_fulltext_search_finds_calling_rule(client):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT d.title, d.superseded_by FROM knowledge_fts f JOIN knowledge_docs d ON d.id = f.rowid "
            "WHERE knowledge_fts MATCH 'calling window' ORDER BY rank"
        ).fetchall()
    titles = [r["title"] for r in rows]
    assert "Collection calling window" in titles
    # the outdated rule is still searchable but marked as superseded
    old = [r for r in rows if r["title"] == "Collection calling window (old)"][0]
    assert old["superseded_by"] is not None


def test_audit_log_is_append_only(client):
    with get_conn() as conn:
        conn.execute("INSERT INTO audit_log (actor, action) VALUES ('system', 'test')")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with get_conn() as conn:
            conn.execute("UPDATE audit_log SET action = 'changed'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with get_conn() as conn:
            conn.execute("DELETE FROM audit_log")


def test_init_is_idempotent(client):
    from app.seed import ensure_seeded

    ensure_seeded()  # must not fail or duplicate users
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 6
