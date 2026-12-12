"""Role-based access control: the single source of truth for who may do what.

Both the API routes (now) and the agent's tool executor (Stage 4) check this dict.
"""

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "requester": {
        "case.create", "case.read", "case.chat", "case.validate",
        "feedback.create", "notification.read",
    },
    "pm": {
        "case.create", "case.read", "case.read_all", "case.chat",
        "feedback.create", "notification.read",
        "approval.read", "approval.decide",
        "prd.read", "prd.edit", "ticket.read", "ticket.update", "audit.read",
    },
    "engineer": {
        "case.read", "case.read_all", "case.chat",
        "feedback.create", "notification.read",
        "approval.read", "approval.decide",
        "prd.read", "pr.read", "ticket.read", "ticket.update", "audit.read",
    },
}
# Admin can do everything the other roles can, plus admin-only actions.
ROLE_PERMISSIONS["admin"] = set().union(*ROLE_PERMISSIONS.values()) | {"admin.manage"}


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())


def can_access_case(user: dict, case: dict) -> bool:
    """Requesters only see their own cases; pm/engineer/admin see all."""
    return has_permission(user["role"], "case.read_all") or case["requester_id"] == user["id"]
