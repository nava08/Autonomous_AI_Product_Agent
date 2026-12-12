"""Read-only SQL: layered enforcement, not just keyword checks."""
import hashlib

import pytest

from app import config
from app.safety.sql_guard import SqlFailed, SqlRejected, run_readonly_query


def db_fingerprint() -> str:
    return hashlib.sha256(config.sandbox_db_path().read_bytes()).hexdigest()


def test_normal_select(sandbox):
    out = run_readonly_query(
        "SELECT status, SUM(amount) FROM payments WHERE created_at LIKE '2026-12-05%' GROUP BY status ORDER BY status")
    assert out["columns"] == ["status", "SUM(amount)"]
    assert out["rows"] == [["FAILED", 900], ["REVERSED", 1800], ["SUCCESS", 10200]]


def test_cte_and_trailing_semicolon_allowed(sandbox):
    out = run_readonly_query("WITH s AS (SELECT amount FROM payments WHERE status = 'SUCCESS') SELECT COUNT(*) FROM s;")
    assert out["rows"] == [[14]]


@pytest.mark.parametrize("sql", [
    "INSERT INTO payments (ref, account_id, amount, status, created_at) VALUES ('X', 1001, 1, 'SUCCESS', 'x')",
    "UPDATE payments SET amount = 0",
    "DELETE FROM payments",
    "DROP TABLE payments",
    "CREATE TABLE evil (x)",
    "REPLACE INTO accounts VALUES (1, 'x', 'A1', 0)",
    "PRAGMA writable_schema = 1",
    "ATTACH DATABASE '/tmp/evil.db' AS evil",
    "VACUUM",
])
def test_non_select_statements_rejected(sandbox, sql):
    before = db_fingerprint()
    with pytest.raises(SqlRejected):
        run_readonly_query(sql)
    assert db_fingerprint() == before


@pytest.mark.parametrize("sql", [
    # These pass the keyword filter (start with WITH/SELECT) and are stopped by SQLite itself.
    "WITH x AS (SELECT 1) DELETE FROM payments",
    "WITH x AS (SELECT 1) UPDATE payments SET amount = 0",
    "WITH x AS (SELECT 1) INSERT INTO accounts VALUES (9, 'x', 'A1', 0)",
    "SELECT load_extension('/tmp/evil.so')",
    "SELECT * FROM pragma_table_info('payments')",   # pragma table-valued function -> PRAGMA action denied
])
def test_writes_hidden_behind_select_or_with_are_blocked_by_sqlite(sandbox, sql):
    before = db_fingerprint()
    with pytest.raises(SqlRejected, match="not allowed|read-only"):
        run_readonly_query(sql)
    assert db_fingerprint() == before


@pytest.mark.parametrize("sql", [
    "SELECT 1; DROP TABLE payments",
    "SELECT 1; SELECT 2",
    "SELECT * FROM payments;;",
])
def test_multiple_statements_rejected(sandbox, sql):
    with pytest.raises(SqlRejected, match="single statement"):
        run_readonly_query(sql)


def test_limits(sandbox):
    with pytest.raises(SqlRejected, match="longer than"):
        run_readonly_query("SELECT 1 " + " " * 2100)
    big = run_readonly_query("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 1000) SELECT i FROM n")
    assert big["row_count"] == 200 and big["truncated"] is True
    with pytest.raises(SqlRejected, match="too expensive"):
        run_readonly_query("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n")


def test_ordinary_sql_errors_are_reported_not_hidden(sandbox):
    with pytest.raises(SqlFailed, match="no such column"):
        run_readonly_query("SELECT nonexistent FROM payments")


def test_app_database_is_unreachable(sandbox, client):
    """The guard only opens sandbox.db: platform tables such as users do not exist there."""
    with pytest.raises(SqlFailed, match="no such table: users"):
        run_readonly_query("SELECT api_token FROM users")
