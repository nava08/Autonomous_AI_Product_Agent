"""Case status changes go through one function and follow the transition table."""
import json

import pytest

from app.db import get_conn
from app.workflow import STATUSES, TRANSITIONS, InvalidTransition, transition
from tests.helpers import make_case


def test_valid_transition_updates_status_and_is_audited(client):
    case_id = make_case()
    with get_conn() as conn:
        case = transition(conn, case_id, "investigating", "classified as bug", "agent")
        audit = conn.execute("SELECT * FROM audit_log WHERE case_id = ?", (case_id,)).fetchone()
    assert case["status"] == "investigating"
    assert audit["action"] == "status_changed"
    assert json.loads(audit["details_json"]) == {"from": "gathering", "to": "investigating",
                                                 "reason": "classified as bug"}


@pytest.mark.parametrize("start, target", [
    ("gathering", "in_delivery"),          # can't skip approval
    ("gathering", "awaiting_validation"),
    ("investigating", "in_delivery"),      # a fix must be approved first
    ("closed", "escalated"),
    ("gathering", "gathering"),            # no-op moves are not transitions
])
def test_invalid_transitions_are_rejected_and_nothing_changes(client, start, target):
    case_id = make_case(status=start)
    with pytest.raises(InvalidTransition):
        with get_conn() as conn:
            transition(conn, case_id, target, "try", "agent")
    with get_conn() as conn:
        assert conn.execute("SELECT status FROM cases WHERE id = ?", (case_id,)).fetchone()[0] == start
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE case_id = ?", (case_id,)).fetchone()[0] == 0


def test_unknown_status_and_missing_reason_rejected(client):
    case_id = make_case()
    with get_conn() as conn:
        with pytest.raises(InvalidTransition):
            transition(conn, case_id, "classified", "old status name", "agent")
        with pytest.raises(InvalidTransition, match="reason"):
            transition(conn, case_id, "investigating", "  ", "agent")
        with pytest.raises(InvalidTransition, match="does not exist"):
            transition(conn, 999, "investigating", "x", "agent")


def test_table_covers_every_status_and_matches_the_database():
    assert set(TRANSITIONS) == set(STATUSES)
    for targets in TRANSITIONS.values():
        assert targets <= set(STATUSES)


def test_database_rejects_statuses_outside_the_list(client):
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        make_case(status="reopened")
