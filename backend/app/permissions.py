"""Role-based access control: the single source of truth for who may do what.

Two kinds of actors:
  * Humans (log in with a token) -> ROLE_PERMISSIONS, checked by API routes.
  * The AI agent (no login, not a users row) -> AGENT_PERMISSIONS, checked by the
    tool executor (Stage 4) through authorize_agent().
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
        "prd.read", "prd.edit", "ticket.read", "ticket.update", "audit.read", "trace.read",
    },
    "engineer": {
        "case.read", "case.read_all", "case.chat",
        "feedback.create", "notification.read",
        "approval.read", "approval.decide",
        "prd.read", "pr.read", "ticket.read", "ticket.update", "audit.read", "trace.read",
    },
}
# Admin can do everything the other roles can, plus admin-only actions.
ROLE_PERMISSIONS["admin"] = set().union(*ROLE_PERMISSIONS.values()) | {"admin.manage"}

# What the AI agent may do. It can PROPOSE and REQUEST, never DECIDE.
AGENT_ACTOR = "agent"
AGENT_PERMISSIONS: set[str] = {
    "case.read", "case.reply", "facts.write", "case.classify", "case.escalate",
    "knowledge.read", "sandbox.read", "sandbox.fix",
    "prd.draft", "ticket.create", "approval.request", "notification.send",
}

# Actions that must always be performed by a human. Checked by a test and below.
HUMAN_ONLY: set[str] = {"approval.decide", "case.validate", "admin.manage", "prd.edit", "ticket.update"}
assert not (AGENT_PERMISSIONS & HUMAN_ONLY), "agent must never hold a human-only permission"


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())


def can_access_case(user: dict, case: dict) -> bool:
    """Requesters only see their own cases; pm/engineer/admin see all."""
    return has_permission(user["role"], "case.read_all") or case["requester_id"] == user["id"]


class AgentNotAuthorized(Exception):
    """Raised when the agent tries something it may not do. The message is shown to the LLM."""


def authorize_agent(permission: str, case: dict, turn_case_id: int, initiator: dict) -> None:
    """Allow an agent action only if ALL of these hold:

    1. the agent's capability list contains the permission (and it is not human-only);
    2. the action targets the case this turn is running for (no cross-case actions);
    3. the human whose event started this turn may access that case
       (the agent never sees more than the person it is working for).
    """
    if permission in HUMAN_ONLY or permission not in AGENT_PERMISSIONS:
        raise AgentNotAuthorized(f"agent lacks permission '{permission}'")
    if case["id"] != turn_case_id:
        raise AgentNotAuthorized(f"agent is working on case {turn_case_id}, not case {case['id']}")
    if not can_access_case(initiator, case):
        raise AgentNotAuthorized(f"initiating user {initiator['id']} cannot access case {case['id']}")
