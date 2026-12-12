from fastapi import APIRouter, Depends

from app.auth import require
from app.db import get_conn, to_dicts

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(case_id: int | None = None, user: dict = Depends(require("audit.read"))):
    with get_conn() as conn:
        if case_id is None:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 200").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE case_id = ? ORDER BY id DESC LIMIT 200", (case_id,)
            ).fetchall()
    return to_dicts(rows)
