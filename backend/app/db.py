"""Database helpers: open a connection, create tables."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app import config

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


@contextmanager
def get_conn(immediate: bool = False):
    """Open a connection, commit if the block succeeds, roll back if it fails, always close.

    Usage:
        with get_conn() as conn:
            conn.execute(...)

    immediate=True takes the database write lock at the START of the block (BEGIN IMMEDIATE).
    Use it for read-check-write decisions (approvals, validation): two simultaneous requests
    then run one after the other, so the second one sees the first one's result.
    """
    conn = sqlite3.connect(config.app_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row             # rows behave like dicts: row["title"]
    conn.execute("PRAGMA foreign_keys = ON")   # SQLite has FK checks OFF by default
    if immediate:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create all tables (safe to call many times)."""
    db_path = config.app_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode = WAL")  # readers don't block the writer
        conn.executescript(SCHEMA_PATH.read_text())


def to_dicts(rows) -> list[dict]:
    return [dict(r) for r in rows]
