"""Demo seed data for app.db.

Run from backend/:  python -m app.seed --reset
All business content here is FICTIONAL sandbox data, not CredResolve information.
(Sandbox app data is added in Stage 2; the S4 PRD is added in Stage 5.)
"""
import argparse

from app import config
from app.db import get_conn, init_db

USERS = [
    # username, display name, role
    ("riya", "Riya (Ops)", "requester"),
    ("kiran", "Kiran (Ops)", "requester"),
    ("arjun", "Arjun (PM-A)", "pm"),
    ("meera", "Meera (PM-B)", "pm"),
    ("dev", "Dev (Engineer)", "engineer"),
    ("admin", "Admin", "admin"),
]


def demo_token(username: str) -> str:
    return f"tok-{username}"  # fixed demo tokens; see config.DEMO_MODE


def seed(conn) -> None:
    conn.executemany(
        "INSERT INTO users (username, name, role, api_token) VALUES (?, ?, ?, ?)",
        [(u, n, r, demo_token(u)) for u, n, r in USERS],
    )

    conn.execute("INSERT INTO settings (key, value) VALUES ('force_llm_error', 'false'), ('sandbox_dirty', 'false')")

    # --- Knowledge base ------------------------------------------------------
    def add_doc(doc_type, title, body, valid_from=None, superseded_by=None) -> int:
        cur = conn.execute(
            "INSERT INTO knowledge_docs (doc_type, title, body, valid_from, superseded_by) VALUES (?, ?, ?, ?, ?)",
            (doc_type, title, body, valid_from, superseded_by),
        )
        return cur.lastrowid

    rule_id = add_doc(
        "business_rule", "Collection calling window",
        "Agents may place collection calls to customers only between 08:00 and 19:00 IST. "
        "The dialer blocks calls outside this window on purpose. Fictional compliance policy CP-12 "
        "(sandbox demo). Changing it requires Compliance approval; it is not a bug.",
        valid_from="2026-04-01",
    )
    # Outdated version kept on purpose, to demonstrate handling of conflicting/old information.
    add_doc(
        "business_rule", "Collection calling window (old)",
        "Collection calls are allowed between 09:00 and 18:00 IST.",
        valid_from="2025-01-01", superseded_by=rule_id,
    )
    add_doc(
        "doc", "Collection dashboard metric definitions",
        "Total collected for a day = sum of payment amounts with status SUCCESS whose payment time "
        "falls on that IST calendar day. REVERSED and FAILED payments are excluded.",
    )
    add_doc(
        "doc", "Reports: daily collections CSV export",
        "Supervisors can already download the daily collections report as CSV from Reports > Daily Collections.",
    )
    add_doc(
        "doc", "Dialer overview",
        "The dialer places outbound collection calls from agent queues. It checks the calling window "
        "rule before every call and logs blocked calls as CALL_BLOCKED_WINDOW.",
    )
    add_doc(
        "resolved_case", "WhatsApp messages not delivered",
        "Customers stopped receiving WhatsApp reminders. Root cause: template 'payment_reminder_v2' was "
        "disabled in configuration. Resolution: template re-enabled (configuration change, no code change). "
        "Category: config.",
    )


def reset_database() -> None:
    """Delete app.db (and its WAL side files), recreate the tables, insert seed data."""
    db_path = config.app_db_path()
    for suffix in ("", "-wal", "-shm"):
        p = db_path.with_name(db_path.name + suffix)
        if p.exists():
            p.unlink()
    init_db()
    with get_conn() as conn:
        seed(conn)


def ensure_seeded() -> None:
    """Called at server start: create tables, and seed only if the database is empty."""
    init_db()
    with get_conn() as conn:
        empty = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        if empty:
            seed(conn)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="delete and re-create app.db")
    args = parser.parse_args()
    if args.reset:
        from app.sandbox_ops import reset_sandbox

        reset_database()
        print(f"Database reset and seeded: {config.app_db_path()}")
        reset_sandbox()
        print(f"Sandbox reset: {config.sandbox_repo_dir()} (data: {config.sandbox_db_path()})")
    else:
        ensure_seeded()
        print(f"Database ready: {config.app_db_path()}")
