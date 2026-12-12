"""The AI agent's identity: limited capabilities, bound to one case, never approves."""
import sqlite3

import pytest

from app.db import get_conn
from app.permissions import (AGENT_PERMISSIONS, HUMAN_ONLY, ROLE_PERMISSIONS,
                             AgentNotAuthorized, authorize_agent)

RIYA = {"id": 1, "role": "requester"}
KIRAN = {"id": 2, "role": "requester"}
ARJUN = {"id": 3, "role": "pm"}
RIYAS_CASE = {"id": 10, "requester_id": 1}


def test_agent_is_not_a_login_user(client):
    assert "agent" not in ROLE_PERMISSIONS
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users WHERE username = 'agent'").fetchone()[0] == 0


def test_agent_never_holds_human_only_permissions():
    assert not AGENT_PERMISSIONS & HUMAN_ONLY
    assert "approval.decide" not in AGENT_PERMISSIONS


def test_allowed_action_on_own_case_for_an_authorised_initiator():
    authorize_agent("sandbox.read", RIYAS_CASE, turn_case_id=10, initiator=RIYA)   # no exception
    authorize_agent("sandbox.fix", RIYAS_CASE, turn_case_id=10, initiator=ARJUN)   # PM may access any case


@pytest.mark.parametrize("permission", ["approval.decide", "case.validate", "admin.manage", "made.up"])
def test_capability_check(permission):
    with pytest.raises(AgentNotAuthorized, match="lacks permission"):
        authorize_agent(permission, RIYAS_CASE, turn_case_id=10, initiator=RIYA)


def test_agent_cannot_act_on_a_different_case_than_its_turn():
    with pytest.raises(AgentNotAuthorized, match="working on case 99"):
        authorize_agent("sandbox.read", RIYAS_CASE, turn_case_id=99, initiator=RIYA)


def test_agent_inherits_case_access_of_the_initiating_human():
    """Kiran cannot see Riya's case, so an agent turn started by Kiran cannot touch it either."""
    with pytest.raises(AgentNotAuthorized, match="cannot access case 10"):
        authorize_agent("sandbox.read", RIYAS_CASE, turn_case_id=10, initiator=KIRAN)


def test_database_rejects_a_decision_without_a_human(client):
    """approvals.decided_by must be a users.id; the agent has none, so it can never approve."""
    from tests.helpers import make_case

    case_id = make_case()
    with pytest.raises(sqlite3.IntegrityError):
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO approvals (case_id, approval_type, approver_role, status) "
                "VALUES (?, 'prd', 'pm', 'approved')", (case_id,))
