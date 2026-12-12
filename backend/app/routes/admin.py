from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.audit import user_actor
from app.auth import require
from app.followups import run_followups

router = APIRouter(prefix="/api/admin", tags=["admin"])


class FollowupRun(BaseModel):
    now: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$",
                            description="Optional simulated UTC time for demos, e.g. '2026-12-20 09:00:00'.")


@router.post("/run-followups")
def run_followups_endpoint(body: FollowupRun | None = None, user: dict = Depends(require("admin.manage"))):
    try:
        return run_followups(user_actor(user), now=body.now if body else None)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/reset-demo")
def reset_demo(user: dict = Depends(require("admin.manage"))):
    """Fresh demo: re-create app.db with seed data and a clean sandbox repo (also clears sandbox_dirty)."""
    from app.sandbox_ops import reset_sandbox
    from app.seed import reset_database
    reset_database()
    reset_sandbox()
    return {"status": "reset"}
