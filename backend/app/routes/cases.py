"""Case endpoints.

User input is ALWAYS committed before the agent runs. If the LLM is unavailable or fails, the case and
the message are kept, cases.agent_status becomes 'failed' (with the reason), and
POST /api/cases/{id}/agent/retry runs the agent again.
"""
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.agent.loop import AgentBusy, run_turn
from app.audit import log_action, user_actor
from app.auth import require
from app.db import get_conn, to_dicts
from app.permissions import can_access_case, has_permission

router = APIRouter(prefix="/api/cases", tags=["cases"])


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
    messages = conn.execute("SELECT * FROM messages WHERE case_id = ? ORDER BY id", (case["id"],)).fetchall()
    return {"case": case, "messages": to_dicts(messages)}


def _run_agent(case_id: int, user: dict) -> dict:
    """Run one agent turn for this user's event. Never raises (except AgentBusy): the HTTP request succeeds
    because the user's input is already saved; the outcome is reported in the 'agent' block."""
    try:
        result = run_turn(case_id, {"id": user["id"], "role": user["role"]})
    except AgentBusy:
        raise
    except Exception as exc:                    # unexpected bug: keep the input, mark the turn failed
        error = f"internal error ({type(exc).__name__}); your message is saved - please retry"
        with get_conn() as conn:
            conn.execute("UPDATE cases SET agent_status = 'failed', agent_error = ? WHERE id = ?", (error, case_id))
            log_action(conn, "system", "agent_turn_crashed", {"error": type(exc).__name__}, case_id)
        return {"status": "failed", "reply": None, "error": error}
    return {"status": result.status, "reply": result.reply, "error": result.error, "turn_id": result.turn_id,
            "steps": result.steps, "tool_calls": result.tool_calls, "tokens": result.tokens,
            "cost_usd": result.cost_usd}


def _with_case(case_id: int, user: dict, agent: dict) -> dict:
    with get_conn() as conn:
        return {**case_detail(conn, load_case(conn, case_id, user)), "agent": agent}


@router.post("", status_code=201)
def create_case(body: NewCase, user: dict = Depends(require("case.create"))):
    title = body.title or body.message[:80]
    with get_conn() as conn:                    # 1. save first (committed when the block ends)
        case_id = conn.execute("INSERT INTO cases (requester_id, title, agent_status) VALUES (?, ?, 'pending')",
                               (user["id"], title)).lastrowid
        conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', ?, ?)",
                     (case_id, user["id"], body.message))
        log_action(conn, user_actor(user), "case_created", {"title": title}, case_id)
    agent = _run_agent(case_id, user)           # 2. then let the agent work (a new case can't be busy)
    return _with_case(case_id, user, agent)


@router.get("")
def list_cases(user: dict = Depends(require("case.read"))):
    with get_conn() as conn:
        if has_permission(user["role"], "case.read_all"):
            rows = conn.execute("SELECT * FROM cases ORDER BY id DESC").fetchall()
        else:
            rows = conn.execute("SELECT * FROM cases WHERE requester_id = ? ORDER BY id DESC", (user["id"],)).fetchall()
    return to_dicts(rows)


@router.get("/{case_id}")
def get_case(case_id: int, user: dict = Depends(require("case.read"))):
    with get_conn() as conn:
        return case_detail(conn, load_case(conn, case_id, user))


@router.post("/{case_id}/messages", status_code=201)
def post_message(case_id: int, body: NewMessage, user: dict = Depends(require("case.chat"))):
    with get_conn() as conn:                    # save first
        load_case(conn, case_id, user)
        msg_id = conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', ?, ?)",
                              (case_id, user["id"], body.content)).lastrowid
        conn.execute("UPDATE cases SET updated_at = datetime('now'), "
                     "agent_status = CASE WHEN agent_status = 'running' THEN 'running' ELSE 'pending' END "
                     "WHERE id = ?", (case_id,))
        log_action(conn, user_actor(user), "message_posted", {"message_id": msg_id}, case_id)
    try:
        agent = _run_agent(case_id, user)
    except AgentBusy:                           # saved, but another turn is running: tell the client to retry later
        with get_conn() as conn:
            conn.execute("UPDATE cases SET agent_status = 'pending' WHERE id = ? AND agent_status != 'running'",
                         (case_id,))
        return JSONResponse(status_code=202, content={
            **_with_case(case_id, user, {"status": "busy", "reply": None,
                                         "error": "the agent is busy with this case; your message is saved - retry shortly"})})
    return _with_case(case_id, user, agent)


@router.post("/{case_id}/agent/retry")
def retry_agent(case_id: int, user: dict = Depends(require("case.chat"))):
    """Run the agent again after a failed or pending turn (e.g. the LLM was unavailable)."""
    with get_conn() as conn:
        case = load_case(conn, case_id, user)
        if case["agent_status"] not in ("pending", "failed"):
            raise HTTPException(status_code=409, detail=f"nothing to retry (agent status is '{case['agent_status']}')")
        log_action(conn, user_actor(user), "agent_retry_requested", {}, case_id)
    try:
        agent = _run_agent(case_id, user)
    except AgentBusy:
        raise HTTPException(status_code=409, detail="the agent is already working on this case") from None
    return _with_case(case_id, user, agent)


class ValidationRequest(BaseModel):
    action: str = Field(pattern=r"^(confirm_resolved|report_unresolved|reopen)$")
    explanation: str = Field(default="", max_length=2000)


@router.post("/{case_id}/validation")
def validate(case_id: int, body: ValidationRequest, user: dict = Depends(require("case.validate"))):
    """The requester confirms the outcome, reports it unresolved, or reopens a closed case."""
    from app.validation import ValidationError, validate_case
    try:
        result = validate_case(case_id, user, body.action, body.explanation)
    except ValidationError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    agent = None
    if result.pop("run_agent"):
        try:
            agent = _run_agent(case_id, user)
        except AgentBusy:
            agent = {"status": "busy", "reply": None, "error": "agent busy; your report is saved - retry later"}
    return {**result, **_with_case(case_id, user, agent)}


@router.get("/{case_id}/trace")
def get_trace(case_id: int, user: dict = Depends(require("trace.read"))):
    """Every agent step (model calls and tool calls) with sanitized structured results: the evidence trail."""
    with get_conn() as conn:
        load_case(conn, case_id, user)
        rows = to_dicts(conn.execute("SELECT * FROM agent_steps WHERE case_id = ? ORDER BY id", (case_id,)).fetchall())
    for r in rows:
        for col in ("args_json", "result_json"):
            r[col[:-5]] = json.loads(r.pop(col)) if r.get(col) else None
        r["evidence_ref"] = f"E{r['id']}" if r["is_evidence"] and r["ok"] else None
    return rows
