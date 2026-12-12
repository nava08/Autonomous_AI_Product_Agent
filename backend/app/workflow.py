"""The case workflow: the ONLY place where cases.status is changed.

Statuses are broad phases, not step-by-step scripts: inside a phase the LLM
chooses its own actions. This table only says which phase changes are legal.
"""
from app.audit import log_action

STATUSES = (
    "gathering", "investigating", "defining_requirements", "awaiting_approval",
    "in_delivery", "awaiting_validation", "escalated", "closed",
)

TRANSITIONS: dict[str, set[str]] = {
    "gathering":             {"investigating", "defining_requirements", "awaiting_approval", "escalated", "closed"},
    "investigating":         {"defining_requirements", "awaiting_approval", "awaiting_validation", "escalated", "closed"},
    "defining_requirements": {"investigating", "awaiting_approval", "escalated", "closed"},
    "awaiting_approval":     {"investigating", "defining_requirements", "in_delivery", "awaiting_validation", "escalated"},
    "in_delivery":           {"awaiting_validation", "defining_requirements", "escalated"},   # PRD re-approval rejected
    "awaiting_validation":   {"closed", "investigating", "defining_requirements", "escalated"},
    "escalated":             {"investigating", "in_delivery", "closed"},
    "closed":                {"investigating", "defining_requirements", "gathering"},   # reopen
}
assert set(TRANSITIONS) == set(STATUSES)


class InvalidTransition(Exception):
    pass


def transition(conn, case_id: int, new_status: str, reason: str, actor: str) -> dict:
    """Move a case to new_status if the move is legal; record it in the audit log.

    Runs inside the caller's transaction, so the status change and its audit row
    are saved together or not at all. Returns the updated case row.
    """
    if not reason or not reason.strip():
        raise InvalidTransition("a reason is required for every status change")
    row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if row is None:
        raise InvalidTransition(f"case {case_id} does not exist")
    old_status = row["status"]
    if new_status not in TRANSITIONS.get(old_status, set()):
        raise InvalidTransition(f"cannot move case {case_id} from '{old_status}' to '{new_status}'")

    conn.execute(
        "UPDATE cases SET status = ?, updated_at = datetime('now') WHERE id = ?", (new_status, case_id)
    )
    log_action(conn, actor, "status_changed",
               {"from": old_status, "to": new_status, "reason": reason}, case_id)
    return dict(conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone())


def notify_user(conn, user_id: int, case_id: int | None, body: str) -> None:
    """Simulated messaging: an in-app notification row."""
    conn.execute("INSERT INTO notifications (case_id, to_user_id, body) VALUES (?, ?, ?)", (case_id, user_id, body))


def notify_role(conn, role: str, case_id: int | None, body: str) -> None:
    for (user_id,) in conn.execute("SELECT id FROM users WHERE role = ?", (role,)).fetchall():
        notify_user(conn, user_id, case_id, body)


def escalate(conn, case_id: int, summary: str, actor: str) -> int:
    """Hand the case to engineers: status -> escalated, an engineer ticket, notifications.
    Runs in the caller's transaction. Returns the ticket id."""
    case = transition(conn, case_id, "escalated", summary[:300], actor)
    ticket_id = conn.execute(
        "INSERT INTO tickets (case_id, title, description) VALUES (?, ?, ?)",
        (case_id, f"[Escalation] case {case_id}: {case['title'][:80]}", summary),
    ).lastrowid
    notify_role(conn, "engineer", case_id, f"Case {case_id} escalated to engineering: ticket {ticket_id}.")
    notify_user(conn, case["requester_id"], case_id, "Your case has been handed to an engineer.")
    log_action(conn, actor, "case_escalated", {"ticket_id": ticket_id, "summary": summary[:500]}, case_id)
    return ticket_id
