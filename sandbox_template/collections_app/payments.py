from datetime import datetime, timedelta, timezone

from collections_app.db import connect

IST = timezone(timedelta(hours=5, minutes=30))


def payments_on(day: str) -> list[dict]:
    """All payments whose time falls on the given IST calendar day (YYYY-MM-DD)."""
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT ref, account_id, amount, status, created_at FROM payments ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows if r["created_at"][:10] == day]
