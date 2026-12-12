"""Read-only SQL against the sandbox database, with layered enforcement.

The keyword check is only a quick first filter with a friendly message.
The real protection comes from SQLite itself:
  1. read-only connection   (mode=ro URI + PRAGMA query_only) - SQLite refuses writes;
  2. authorizer callback     - SQLite asks us before every operation; we allow only
                               SELECT / READ / FUNCTION (minus dangerous functions) / RECURSIVE;
  3. single statement        - ';' only as the last character (Python also refuses multiple);
  4. limits                  - SQL length, rows returned, and a step budget that aborts
                               runaway queries;
  5. separate database file  - this module only ever opens the sandbox database.
"""
import sqlite3

from app import config
from app.safety import SandboxError

MAX_SQL_CHARS = 2000
MAX_ROWS = 200
PROGRESS_EVERY = 1000          # SQLite calls our handler every 1,000 VM instructions
MAX_PROGRESS_CALLS = 5000      # -> abort after about 5 million instructions
MAX_VALUE_CHARS = 500

ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),   # WITH RECURSIVE (bounded by the step budget)
}
DENIED_FUNCTIONS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}


class SqlRejected(SandboxError):
    """The query is not allowed (write, multiple statements, too long, too expensive...)."""


class SqlFailed(SandboxError):
    """The query was allowed but SQLite reported an error (syntax, unknown column...)."""


def _authorizer(action, arg1, arg2, db_name, trigger):
    if action not in ALLOWED_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in DENIED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _precheck(sql: str) -> str:
    if not isinstance(sql, str) or not sql.strip():
        raise SqlRejected("empty query")
    if len(sql) > MAX_SQL_CHARS:
        raise SqlRejected(f"query longer than {MAX_SQL_CHARS} characters")
    body = sql.strip()
    if body.endswith(";"):
        body = body[:-1].rstrip()
    if ";" in body:
        # Conservative: also rejects ';' inside string literals. Acceptable for investigation queries.
        raise SqlRejected("only a single statement is allowed (remove ';')")
    first_word = body.split(None, 1)[0].upper()
    if first_word not in ("SELECT", "WITH"):
        raise SqlRejected("only read-only SELECT queries are allowed")
    return body


def _clean_value(value):
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
        return value[:MAX_VALUE_CHARS] + "..."
    return value


def run_readonly_query(sql: str) -> dict:
    """Run one read-only query against the sandbox database and return columns + rows."""
    body = _precheck(sql)
    db_path = config.sandbox_db_path()
    if not db_path.exists():
        raise SqlFailed("sandbox database not found; run the sandbox reset")

    # mode=ro: the file is opened read-only, and SQLite will not create a missing file.
    conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        conn.execute("PRAGMA query_only = ON")      # second read-only switch, set before the authorizer
        conn.set_authorizer(_authorizer)
        calls = {"n": 0}

        def progress():
            calls["n"] += 1
            return 1 if calls["n"] > MAX_PROGRESS_CALLS else 0   # non-zero = abort the query

        conn.set_progress_handler(progress, PROGRESS_EVERY)
        try:
            cursor = conn.execute(body)
            columns = [d[0] for d in cursor.description or []]
            rows = cursor.fetchmany(MAX_ROWS + 1)
        except sqlite3.DatabaseError as exc:
            message = str(exc)
            if "not authorized" in message:
                raise SqlRejected("statement not allowed: only read-only queries on the sandbox data") from None
            if "interrupted" in message:
                raise SqlRejected("query too expensive: aborted after the step budget") from None
            if "readonly" in message or "read-only" in message:
                raise SqlRejected("the sandbox database is read-only") from None
            raise SqlFailed(f"SQL error: {message}") from None
    finally:
        conn.close()

    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]
    return {
        "columns": columns,
        "rows": [[_clean_value(v) for v in row] for row in rows],
        "row_count": len(rows),
        "truncated": truncated,
    }
