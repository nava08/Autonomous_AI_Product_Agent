"""Requester validation / reopening and rule-based follow-ups."""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app.db import get_conn
from app.followups import run_followups
from app.validation import ValidationError, validate_case
from tests.conftest import auth
from tests.test_approvals import q

RIYA = {"id": 1, "role": "requester"}


def case(status="awaiting_validation", category="bug", requester=1):
    with get_conn() as conn:
        cid = conn.execute("INSERT INTO cases (requester_id, title, status, category) VALUES (?, 'Dashboard total', ?, ?)",
                           (requester, status, category)).lastrowid
        conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', ?, "
                     "'Dashboard total is wrong')", (cid, requester))
        conn.execute("INSERT INTO messages (case_id, author_type, content) VALUES (?, 'agent', "
                     "'Fixed: reversed payments were counted.')", (cid,))
    return cid


def status(cid):
    return q("SELECT status FROM cases WHERE id = ?", cid)[0]["status"]


def actions(cid):
    return [r["action"] for r in q("SELECT action FROM audit_log WHERE case_id = ? ORDER BY id", cid)]


# --- validation --------------------------------------------------------------------------------------
def test_requester_confirms_resolution(client):
    cid = case()
    res = client.post(f"/api/cases/{cid}/validation", json={"action": "confirm_resolved"}, headers=auth("riya"))
    assert res.status_code == 200 and res.json()["status"] == "closed" and res.json()["agent"] is None
    assert "validation_confirmed" in actions(cid)
    doc = q("SELECT doc_type, body FROM knowledge_docs WHERE case_id = ?", cid)[0]
    assert doc["doc_type"] == "resolved_case" and "reversed payments" in doc["body"]
    again = client.post(f"/api/cases/{cid}/validation", json={"action": "confirm_resolved"}, headers=auth("riya"))
    assert again.status_code == 409                                       # duplicate request


@pytest.mark.parametrize("user, code", [("kiran", 403), ("arjun", 403), ("dev", 403)])
def test_only_the_requester_can_validate(client, user, code):
    cid = case()
    res = client.post(f"/api/cases/{cid}/validation", json={"action": "confirm_resolved"}, headers=auth(user))
    assert res.status_code == code and status(cid) == "awaiting_validation"


def test_validation_does_not_depend_on_any_pm_approval(client):
    """Even with a PM approval pending elsewhere on the case, the requester decides validation alone."""
    cid = case()
    with get_conn() as conn:
        conn.execute("INSERT INTO approvals (case_id, approval_type, approver_role) VALUES (?, 'prd', 'pm')", (cid,))
    assert validate_case(cid, RIYA, "confirm_resolved")["status"] == "closed"


def test_unresolved_needs_an_explanation_and_returns_the_case_to_work(client):
    cid = case()
    res = client.post(f"/api/cases/{cid}/validation", json={"action": "report_unresolved"}, headers=auth("riya"))
    assert res.status_code == 400
    res = client.post(f"/api/cases/{cid}/validation", headers=auth("riya"),
                      json={"action": "report_unresolved", "explanation": "Totals for 2026-12-07 are still too high"})
    body = res.json()
    assert res.status_code == 200 and body["status"] == "investigating"
    assert body["agent"]["status"] == "failed"                           # no LLM in tests; the report is saved
    assert "still too high" in body["messages"][-1]["content"]
    assert "validation_rejected" in actions(cid)


def test_feature_cases_go_back_to_requirements(client):
    cid = case(category="feature")
    assert validate_case(cid, RIYA, "report_unresolved", "the export misses the agent column")["status"] == \
        "defining_requirements"


def test_second_unresolved_report_escalates(client):
    cid = case()
    validate_case(cid, RIYA, "report_unresolved", "still wrong after the first fix")
    with get_conn() as conn:
        conn.execute("UPDATE cases SET status = 'awaiting_validation' WHERE id = ?", (cid,))
    result = validate_case(cid, RIYA, "report_unresolved", "still wrong after the second fix")
    assert result["status"] == "escalated" and status(cid) == "escalated"
    assert "reported the delivered solution as not working 2 times" in q(
        "SELECT description FROM tickets WHERE case_id = ?", cid)[0]["description"]


def test_reopen_closed_case_with_explanation(client):
    cid = case(status="closed")
    with pytest.raises(ValidationError) as err:
        validate_case(cid, RIYA, "reopen", "short")
    assert err.value.status == 400
    assert validate_case(cid, RIYA, "reopen", "The problem came back this morning")["status"] == "investigating"
    assert "case_reopened" in actions(cid)
    with pytest.raises(ValidationError) as err:                          # only closed cases can be reopened
        validate_case(cid, RIYA, "reopen", "The problem came back this morning")
    assert err.value.status == 409


def test_reopen_unclassified_case_goes_back_to_gathering(client):
    cid = case(status="closed", category=None)
    assert validate_case(cid, RIYA, "reopen", "this was not a duplicate after all")["status"] == "gathering"


def test_concurrent_confirmations_exactly_one_wins(client):
    cid = case()
    outcomes, barrier = [], threading.Barrier(2)

    def attempt():
        barrier.wait()
        try:
            validate_case(cid, RIYA, "confirm_resolved")
            outcomes.append("ok")
        except ValidationError as exc:
            outcomes.append(exc.status)
    threads = [threading.Thread(target=attempt) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert sorted(outcomes, key=str) == [409, "ok"]
    assert actions(cid).count("validation_confirmed") == 1


# --- follow-ups -------------------------------------------------------------------------------------
def later(hours: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")


def test_nothing_to_do_when_everything_is_fresh(client):
    case(status="awaiting_validation")
    assert run_followups("user:6")["actions"] == []


def test_pending_approval_reminder_is_not_repeated_within_a_day(client):
    cid = case(status="awaiting_approval")
    with get_conn() as conn:
        conn.execute("INSERT INTO approvals (case_id, approval_type, approver_role) VALUES (?, 'prd', 'pm')", (cid,))
    first = run_followups("user:6", now=later(25))
    assert [(a["rule"], a["notified"]) for a in first["actions"]] == [("pending_approval", [3, 4])]
    second = run_followups("user:6", now=later(26))                     # duplicate run: no spam
    assert second["actions"] == [] and second["skipped_recently_reminded"] == 1
    third = run_followups("user:6", now=later(50))
    assert [a["rule"] for a in third["actions"]] == ["pending_approval"]


def test_blocked_overdue_and_validation_rules(client):
    validation_case = case(status="awaiting_validation")
    work_case = case(status="in_delivery", category="feature")
    with get_conn() as conn:
        conn.execute("INSERT INTO tickets (case_id, title, description, status) VALUES (?, 'B', 'blocked one', 'blocked')",
                     (work_case,))
        conn.execute("INSERT INTO tickets (case_id, title, description, status, assignee_id) VALUES "
                     "(?, 'O', 'open one', 'open', 5)", (work_case,))
    report = run_followups("user:6", now=later(24 * 4))
    rules = {(a["rule"], a["case_id"]): a["notified"] for a in report["actions"]}
    assert rules[("blocked_ticket", work_case)] == [3, 4]
    assert rules[("overdue_ticket", work_case)] == [5]
    assert rules[("awaiting_validation", validation_case)] == [1]


def test_all_tickets_done_moves_case_to_validation(client):
    cid = case(status="in_delivery", category="feature")
    with get_conn() as conn:
        conn.execute("INSERT INTO tickets (case_id, title, description, status) VALUES (?, 'T', 'done', 'done')", (cid,))
    report = run_followups("user:6")
    assert ("ready_for_validation", cid) in {(a["rule"], a["case_id"]) for a in report["actions"]}
    assert status(cid) == "awaiting_validation"


def test_followups_endpoint_is_admin_only(client):
    assert client.post("/api/admin/run-followups", headers=auth("arjun")).status_code == 403
    res = client.post("/api/admin/run-followups", json={"now": later(1)}, headers=auth("admin"))
    assert res.status_code == 200 and "actions" in res.json()
    assert client.post("/api/admin/run-followups", json={"now": "tomorrow"}, headers=auth("admin")).status_code == 422
