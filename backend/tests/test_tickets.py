"""Tickets from an approved PRD, the ticket API, and the PRD read API."""
import pytest

from app.approvals import decide
from app.db import get_conn
from app.tools.registry import tools_for_status
from tests.conftest import auth
from tests.test_approvals import ADMIN, ARJUN, CSV, MEERA, q, tool
from tests.test_prd import FULL
from tests.helpers import make_case

PDF = {"text": "Reports can also be exported as PDF", "priority": "should", "rationale": "auditors want PDF copies"}
T1 = {"title": "CSV export endpoint", "description": "Add CSV download to Reports page", "requirement_refs": ["R1"],
      "acceptance_criteria_ids": ["AC1"]}
T2 = {"title": "PDF export endpoint", "description": "Add PDF download after CSV is done", "requirement_refs": ["R2"],
      "depends_on": 0}


def approved_two_requirements():
    cid = make_case(status="defining_requirements")
    tool(cid, "update_prd", who=ARJUN, change_summary="complete draft", sections=FULL, new_requirements=[CSV, PDF])
    approval = tool(cid, "submit_prd_for_approval", summary="please review this PRD")["result"]["approval_id"]
    decide(approval, MEERA, "approve")
    return cid


def test_tickets_only_offered_in_delivery():
    assert "create_tickets" in {t.name for t in tools_for_status("in_delivery")}
    assert "create_tickets" not in {t.name for t in tools_for_status("defining_requirements")}


def test_create_tickets_with_dependency(client):
    cid = approved_two_requirements()
    out = tool(cid, "create_tickets", tickets=[T1, T2])
    assert out["ok"], out
    rows = q("SELECT id, status, blocked_by_id, requirement_refs, acceptance_criteria, prd_version, created_by "
             "FROM tickets ORDER BY id")
    assert rows[0]["status"] == "open" and rows[1]["status"] == "blocked" and rows[1]["blocked_by_id"] == rows[0]["id"]
    assert rows[0]["requirement_refs"] == '["R1"]' and rows[0]["acceptance_criteria"] == '["AC1"]'
    assert {r["prd_version"] for r in rows} == {1} and {r["created_by"] for r in rows} == {"agent"}
    assert len(q("SELECT * FROM notifications WHERE to_user_id = 5 AND body LIKE '%ticket%'")) == 1


@pytest.mark.parametrize("tickets, message", [
    ([{**T1, "requirement_refs": ["R9"]}, {**T2, "depends_on": None}], "not agreed"),
    ([{**T1, "acceptance_criteria_ids": ["AC7"]}, {**T2, "depends_on": None}], "unknown acceptance criteria"),
    ([T1], "uncovered: ['R2']"),
    ([{**T1, "depends_on": 1}, {**T2, "depends_on": None}], "earlier ticket"),
])
def test_invalid_ticket_batches_rejected(client, tickets, message):
    cid = approved_two_requirements()
    out = tool(cid, "create_tickets", tickets=tickets)
    assert out["ok"] is False and message in out["error"]
    assert q("SELECT * FROM tickets") == []


def test_duplicate_ticket_batch_refused(client):
    cid = approved_two_requirements()
    tool(cid, "create_tickets", tickets=[T1, T2])
    out = tool(cid, "create_tickets", tickets=[T1, T2])
    assert out["ok"] is False and "already exist" in out["error"]
    assert len(q("SELECT * FROM tickets")) == 2


def test_no_tickets_while_a_changed_prd_awaits_reapproval(client):
    cid = approved_two_requirements()
    conflict = tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R2", new_text="PDF export is a must",
                    rationale="audit deadline next month")["result"]["approval_id"]
    decide(conflict, ADMIN, "accept_new", "audit deadline")
    out = tool(cid, "create_tickets", tickets=[T1, T2])
    assert out["ok"] is False and "not approved yet" in out["error"]


# --- ticket API ------------------------------------------------------------------------------------
def test_ticket_flow_unblocks_and_moves_case_to_validation(client):
    cid = approved_two_requirements()
    tool(cid, "create_tickets", tickets=[T1, T2])
    t1, t2 = [r["id"] for r in q("SELECT id FROM tickets ORDER BY id")]
    assert client.patch(f"/api/tickets/{t1}", json={"status": "done"}, headers=auth("riya")).status_code == 403
    res = client.patch(f"/api/tickets/{t2}", json={"status": "done"}, headers=auth("dev"))
    assert res.status_code == 409 and "depends on" in res.json()["detail"]
    assert client.patch(f"/api/tickets/{t1}", json={"status": "done", "assignee_id": 5}, headers=auth("dev")).json()["status"] == "done"
    assert q("SELECT status FROM tickets WHERE id = ?", t2)[0]["status"] == "open"          # unblocked
    assert q("SELECT status FROM cases WHERE id = ?", cid)[0]["status"] == "in_delivery"
    client.patch(f"/api/tickets/{t2}", json={"status": "done"}, headers=auth("arjun"))
    assert q("SELECT status FROM cases WHERE id = ?", cid)[0]["status"] == "awaiting_validation"
    assert any("Please confirm" in n["body"] for n in q("SELECT body FROM notifications WHERE to_user_id = 1"))
    again = client.patch(f"/api/tickets/{t2}", json={"status": "done"}, headers=auth("dev"))   # duplicate request
    assert again.status_code == 200
    assert len([a for a in q("SELECT details_json FROM audit_log WHERE action = 'status_changed' AND case_id = ?", cid)
                if "awaiting_validation" in a["details_json"]]) == 1


def test_ticket_assignment_validation(client):
    cid = approved_two_requirements()
    tool(cid, "create_tickets", tickets=[T1, T2])
    t1 = q("SELECT id FROM tickets ORDER BY id")[0]["id"]
    assert client.patch(f"/api/tickets/{t1}", json={"assignee_id": 3}, headers=auth("dev")).status_code == 400
    assert client.patch("/api/tickets/999", json={"status": "done"}, headers=auth("dev")).status_code == 404
    assert len(client.get(f"/api/tickets?case_id={cid}", headers=auth("arjun")).json()) == 2


# --- PRD read API -----------------------------------------------------------------------------------
def test_prd_api_shows_versions_history_and_conflicts(client):
    cid = approved_two_requirements()
    conflict = tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R1", new_text="Excel export instead of CSV",
                    rationale="ops uses Excel")["result"]["approval_id"]
    decide(conflict, ADMIN, "keep_existing", "CSV opens in Excel already")
    body = client.get(f"/api/cases/{cid}/prd", headers=auth("riya")).json()        # requester owns the case
    assert body["prd"]["approved_version"] == 1 and [v["version"] for v in body["versions"]] == [1]
    assert {r["item_key"] for r in body["requirements"]} == {"R1", "R2"}
    c = body["conflicts"][0]
    assert c["original"]["text"] == CSV["text"] and c["proposed"]["rationale"] == "ops uses Excel"
    assert c["decision"]["comment"] == "CSV opens in Excel already"
    v1 = client.get(f"/api/cases/{cid}/prd/versions/1", headers=auth("arjun")).json()
    assert "## Requirements" in v1["content_md"]
    assert client.get(f"/api/cases/{cid}/prd", headers=auth("kiran")).status_code == 403
    assert client.get(f"/api/cases/{cid}/prd/versions/9", headers=auth("arjun")).status_code == 404
