"""Approval inbox and decisions (humans only). After a decision the agent runs a turn for the case,
on behalf of the reviewer, e.g. to create tickets after a PRD approval or to inform the requester."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.agent.loop import AgentBusy
from app.approvals import DecisionError, conflict_record, decide
from app.audit import log_action, user_actor
from app.auth import require
from app.db import get_conn, to_dicts
from app.routes.cases import _run_agent

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class Decision(BaseModel):
    decision: Literal["approve", "reject", "accept_new", "keep_existing"]
    comment: str = Field(default="", max_length=1000)


@router.get("")
def list_approvals(status: str = "pending", user: dict = Depends(require("approval.read"))):
    with get_conn() as conn:
        sql = ("SELECT a.*, c.title AS case_title FROM approvals a JOIN cases c ON c.id = a.case_id "
               "WHERE a.status = ?")
        params = [status]
        if user["role"] != "admin":
            sql += " AND a.approver_role = ?"
            params.append(user["role"])
        rows = to_dicts(conn.execute(sql + " ORDER BY a.id", params).fetchall())
        for r in rows:
            if r["approval_type"] == "conflict":
                r["conflict"] = conflict_record(conn, r["target_id"])
    return rows


@router.post("/{approval_id}/decide")
def decide_approval(approval_id: int, body: Decision, user: dict = Depends(require("approval.decide"))):
    try:
        result = decide(approval_id, user["id"], body.decision, body.comment)
    except DecisionError as exc:
        if exc.status == 403:
            with get_conn() as conn:
                log_action(conn, user_actor(user), "approval_decision_denied",
                           {"approval_id": approval_id, "reason": str(exc)})
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    try:
        agent = _run_agent(result["case_id"], user)
    except AgentBusy:
        with get_conn() as conn:
            conn.execute("UPDATE cases SET agent_status = 'pending' WHERE id = ? AND agent_status != 'running'",
                         (result["case_id"],))
        agent = {"status": "busy", "reply": None, "error": "agent busy; the decision is saved - retry the agent later"}
    return {**result, "agent": agent}
