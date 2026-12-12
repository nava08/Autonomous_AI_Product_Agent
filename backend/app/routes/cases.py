"""Case endpoints.

Stage 1: messages are STORED only. The agent is connected in Stage 4, so every
response says agent_status = "not_connected" instead of pretending to reply.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.audit import log_action, user_actor
from app.auth import require
from app.db import get_conn, to_dicts
from app.permissions import can_access_case, has_permission

router = APIRouter(prefix="/api/cases", tags=["cases"])

AGENT_STATUS = "not_connected"  # becomes real in Stage 4


class NewCase(BaseModel):
    message: str = Field(min_length=3, max_length=4000)
    title: str | None = Field(default=None, max_length=200)


class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


def load_case(conn, case_id: int, user: dict) -> dict:
    """Fetch a case and enforce that this user may see it."""
    row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Case not found")
    case = dict(row)
    if not can_access_case(user, case):
        raise HTTPException(status_code=403, detail="You can only access your own cases")
    return case


def case_detail(conn, case: dict) -> dict:
    messages = conn.execute(
        "SELECT * FROM messages WHERE case_id = ? ORDER BY id", (case["id"],)
    ).fetchall()
    return {"case": case, "messages": to_dicts(messages), "agent_status": AGENT_STATUS}


@router.post("", status_code=201)
def create_case(body: NewCase, user: dict = Depends(require("case.create"))):
    title = body.title or body.message[:80]
    with get_conn() as conn:
        case_id = conn.execute(
            "INSERT INTO cases (requester_id, title) VALUES (?, ?)", (user["id"], title)
        ).lastrowid
        conn.execute(
            "INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', ?, ?)",
            (case_id, user["id"], body.message),
        )
        log_action(conn, user_actor(user), "case_created", {"title": title}, case_id)
        case = load_case(conn, case_id, user)
        return case_detail(conn, case)


@router.get("")
def list_cases(user: dict = Depends(require("case.read"))):
    with get_conn() as conn:
        if has_permission(user["role"], "case.read_all"):
            rows = conn.execute("SELECT * FROM cases ORDER BY id DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM cases WHERE requester_id = ? ORDER BY id DESC", (user["id"],)
            ).fetchall()
    return to_dicts(rows)


@router.get("/{case_id}")
def get_case(case_id: int, user: dict = Depends(require("case.read"))):
    with get_conn() as conn:
        return case_detail(conn, load_case(conn, case_id, user))


@router.post("/{case_id}/messages", status_code=201)
def post_message(case_id: int, body: NewMessage, user: dict = Depends(require("case.chat"))):
    with get_conn() as conn:
        load_case(conn, case_id, user)  # 404/403 checks
        msg_id = conn.execute(
            "INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', ?, ?)",
            (case_id, user["id"], body.content),
        ).lastrowid
        conn.execute("UPDATE cases SET updated_at = datetime('now') WHERE id = ?", (case_id,))
        log_action(conn, user_actor(user), "message_posted", {"message_id": msg_id}, case_id)
        message = dict(conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone())
    return {"message": message, "agent_reply": None, "agent_status": AGENT_STATUS}
