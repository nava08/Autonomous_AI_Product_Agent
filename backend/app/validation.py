"""Requester validation - independent of PM approvals. Only the person who raised the case decides.

confirm_resolved   awaiting_validation -> closed; the case becomes a 'resolved_case' knowledge doc
report_unresolved  awaiting_validation -> back to work (investigating / defining_requirements);
                   the explanation becomes a message for the agent. The 2nd report escalates.
reopen             closed -> back to work, with an explanation

Runs under BEGIN IMMEDIATE, so duplicate or concurrent clicks are serialised: the second one gets 409.
"""
from app import config
from app.audit import log_action, user_actor
from app.db import get_conn
from app.workflow import InvalidTransition, escalate, transition

ACTIONS = ("confirm_resolved", "report_unresolved", "reopen")
BACK_TO_WORK = {"bug": "investigating", "config": "investigating",
                "feature": "defining_requirements", "enhancement": "defining_requirements"}


class ValidationError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def validate_case(case_id: int, user: dict, action: str, explanation: str = "") -> dict:
    explanation = (explanation or "").strip()
    if action not in ACTIONS:
        raise ValidationError(400, f"action must be one of {ACTIONS}")
    if action != "confirm_resolved" and len(explanation) < 10:
        raise ValidationError(400, "please explain what is still wrong (at least 10 characters)")
    with get_conn(immediate=True) as conn:
        case = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
        if case is None:
            raise ValidationError(404, "case not found")
        case = dict(case)
        if case["requester_id"] != user["id"]:
            raise ValidationError(403, "only the person who raised the case can validate or reopen it")
        expected = "closed" if action == "reopen" else "awaiting_validation"
        if case["status"] != expected:
            raise ValidationError(409, f"'{action}' needs the case to be {expected} (it is {case['status']})")
        actor = user_actor(user)
        if explanation:
            conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', ?, ?)",
                         (case_id, user["id"], f"[{action.replace('_', ' ')}] {explanation}"))

        if action == "confirm_resolved":
            transition(conn, case_id, "closed", "requester confirmed the problem is solved", actor)
            _remember_resolution(conn, case)
            log_action(conn, actor, "validation_confirmed", {}, case_id)
            return {"action": action, "status": "closed", "run_agent": False}

        rejections = conn.execute("SELECT COUNT(*) FROM audit_log WHERE case_id = ? AND action = "
                                  "'validation_rejected'", (case_id,)).fetchone()[0]
        if action == "report_unresolved":
            log_action(conn, actor, "validation_rejected", {"explanation": explanation[:500]}, case_id)
            if rejections + 1 >= config.MAX_VALIDATION_REJECTIONS:
                escalate(conn, case_id, f"Requester reported the delivered solution as not working "
                         f"{rejections + 1} times. Latest: {explanation[:300]}", "system")
                return {"action": action, "status": "escalated", "run_agent": True}
        target = BACK_TO_WORK.get(case["category"], "gathering")
        if case["status"] == "awaiting_validation" and target == "gathering":
            target = "investigating"            # no gathering edge from awaiting_validation; investigate instead
        try:
            transition(conn, case_id, target, f"{action.replace('_', ' ')} by requester: {explanation[:200]}", actor)
        except InvalidTransition as exc:
            raise ValidationError(409, str(exc)) from None
        conn.execute("UPDATE cases SET agent_status = 'pending' WHERE id = ?", (case_id,))
        if action == "reopen":
            log_action(conn, actor, "case_reopened", {"explanation": explanation[:500]}, case_id)
        return {"action": action, "status": target, "run_agent": True}


def _remember_resolution(conn, case: dict) -> None:
    """Resolved cases become searchable history (previously resolved bugs, assignment §2F)."""
    first = conn.execute("SELECT content FROM messages WHERE case_id = ? AND author_type = 'user' ORDER BY id LIMIT 1",
                         (case["id"],)).fetchone()
    last_agent = conn.execute("SELECT content FROM messages WHERE case_id = ? AND author_type = 'agent' "
                              "ORDER BY id DESC LIMIT 1", (case["id"],)).fetchone()
    body = (f"Category: {case['category'] or 'unclassified'}. Request: {first[0] if first else case['title']}. "
            f"Outcome: {last_agent[0] if last_agent else 'resolved'} (confirmed by the requester).")
    conn.execute("INSERT INTO knowledge_docs (doc_type, title, body, case_id, created_by) VALUES "
                 "('resolved_case', ?, ?, ?, 'system')", (f"Resolved case #{case['id']}: {case['title']}",
                                                          body[:3000], case["id"]))
