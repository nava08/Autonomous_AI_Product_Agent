import os
import sqlite3


def connect() -> sqlite3.Connection:
    """Open the Collections database named by the SANDBOX_DB environment variable."""
    path = os.environ.get("SANDBOX_DB")
    if not path:
        raise RuntimeError("SANDBOX_DB environment variable is not set")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn
