from fastapi import APIRouter, Depends, HTTPException

from app import config
from app.auth import get_current_user
from app.db import get_conn, to_dicts

router = APIRouter(prefix="/api", tags=["users"])


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return user


@router.get("/demo/users")
def demo_users():
    """DEMO ONLY: lists seeded users with their tokens so the UI can switch users.
    Disabled when DEMO_MODE=false. A real system would use a proper login instead."""
    if not config.DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not available")
    with get_conn() as conn:
        rows = conn.execute("SELECT id, username, name, role, api_token FROM users ORDER BY id").fetchall()
    return to_dicts(rows)
