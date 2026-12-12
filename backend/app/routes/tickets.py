"""Simulated issue tracker. Engineers and PMs update tickets; the platform reacts:
  * a 'done' ticket unblocks the tickets that depended on it;
  * when every ticket of an in-delivery case is done, the case moves to awaiting_validation and the
    requester is asked to confirm the outcome."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.audit import log_action, user_actor
from app.auth import require
from app.db import get_conn, to_dicts
from app.workflow import notify_user, transition

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


class TicketUpdate(BaseModel):
    status: Literal["open", "in_progress", "blocked", "done", "reopened"] | None = None
    assignee_id: int | None = None


@router.get("")
def list_tickets(case_id: int | None = None, status: str | None = None, user: dict = Depends(require("ticket.read"))):
    sql, params = "SELECT * FROM tickets WHERE 1 = 1", []
    if case_id is not None:
        sql, params = sql + " AND case_id = ?", params + [case_id]
    if status:
        sql, params = sql + " AND status = ?", params + [status]
    with get_conn() as conn:
        return to_dicts(conn.execute(sql + " ORDER BY id", params).fetchall())


@router.patch("/{ticket_id}")
def update_ticket(ticket_id: int, body: TicketUpdate, user: dict = Depends(require("ticket.update"))):
    with get_conn(immediate=True) as conn:            # serialise concurrent updates
        ticket = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if ticket is None:
            raise HTTPException(404, "ticket not found")
        ticket = dict(ticket)
        if body.assignee_id is not None:
            assignee = conn.execute("SELECT role FROM users WHERE id = ?", (body.assignee_id,)).fetchone()
            if assignee is None or assignee["role"] != "engineer":
                raise HTTPException(400, "tickets can only be assigned to engineers")
            conn.execute("UPDATE tickets SET assignee_id = ?, updated_at = datetime('now') WHERE id = ?",
                         (body.assignee_id, ticket_id))
        if body.status and body.status != ticket["status"]:
            if body.status == "done" and ticket["blocked_by_id"]:
                blocker = conn.execute("SELECT status FROM tickets WHERE id = ?", (ticket["blocked_by_id"],)).fetchone()
                if blocker["status"] != "done":
                    raise HTTPException(409, f"ticket {ticket_id} depends on ticket {ticket['blocked_by_id']}, which is not done")
            conn.execute("UPDATE tickets SET status = ?, updated_at = datetime('now') WHERE id = ?", (body.status, ticket_id))
            log_action(conn, user_actor(user), "ticket_updated",
                       {"ticket_id": ticket_id, "from": ticket["status"], "to": body.status}, ticket["case_id"])
            if body.status == "done":
                conn.execute("UPDATE tickets SET status = 'open', updated_at = datetime('now') "
                             "WHERE blocked_by_id = ? AND status = 'blocked'", (ticket_id,))
                _maybe_ready_for_validation(conn, ticket["case_id"], user)
        return dict(conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone())


def _maybe_ready_for_validation(conn, case_id: int, user: dict) -> None:
    case = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    remaining = conn.execute("SELECT COUNT(*) FROM tickets WHERE case_id = ? AND status != 'done'", (case_id,)).fetchone()[0]
    if case["status"] == "in_delivery" and remaining == 0:
        transition(conn, case_id, "awaiting_validation", "all tickets done", user_actor(user))
        notify_user(conn, case["requester_id"], case_id,
                    "All work for your request is done. Please confirm whether it solves the original problem.")
