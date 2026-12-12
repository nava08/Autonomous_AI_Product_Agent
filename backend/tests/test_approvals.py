"""Human approval decisions: PRD (version-bound), conflicts (S4), reclassification (S3), PR delegation.
Covers unauthorized decisions, duplicates, stale approvals, concurrency and partial failures."""
import threading

import pytest

from app import approvals as approvals_mod
from app.approvals import DecisionError, conflict_record, decide
from app.db import get_conn
from app.tools.registry import TOOLS, ToolContext, execute_tool
from tests.conftest import auth
from tests.helpers import make_case, make_step
from tests.test_prd import FULL

RIYA, KIRAN, ARJUN, MEERA, DEV, ADMIN = 1, 2, 3, 4, 5, 6
WHO = {1: "requester", 2: "requester", 3: "pm", 4: "pm", 5: "engineer", 6: "admin"}
CSV = {"text": "Reports can be downloaded as CSV", "priority": "must", "rationale": "finance imports CSV into Excel"}


def tool(case_id, name, who=RIYA, **args):
    return execute_tool(ToolContext(case_id, "t", 1, {"id": who, "role": WHO[who]}), name, {"reason": "test", **args})


def q(sql, *p):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def status(case_id):
    return q("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"]


def submitted_prd(requirement_by=ARJUN):
    """A case with a complete PRD v1 (R1 'CSV' requested by arjun) submitted for approval."""
    cid = make_case(status="defining_requirements")
    out = tool(cid, "update_prd", who=requirement_by, change_summary="complete draft", sections=FULL,
               new_requirements=[CSV])
    assert out["ok"], out
    approval_id = tool(cid, "submit_prd_for_approval", summary="please review this PRD")["result"]["approval_id"]
    return cid, approval_id


def approved_prd():
    cid, approval_id = submitted_prd()
    decide(approval_id, MEERA, "approve")
    return cid


# --- PRD -----------------------------------------------------------------------------------------
def test_pm_approves_exact_version(client):
    cid, approval_id = submitted_prd()
    result = decide(approval_id, MEERA, "approve", "looks good")
    assert result["prd_version"] == 1
    assert q("SELECT status, approved_version FROM prds")[0] == {"status": "approved", "approved_version": 1}
    assert q("SELECT status, agreed_by FROM requirement_items")[0] == {"status": "agreed", "agreed_by": MEERA}
    assert status(cid) == "in_delivery"
    assert q("SELECT status, decided_by FROM approvals WHERE id = ?", approval_id)[0] == \
        {"status": "approved", "decided_by": MEERA}
    doc = q("SELECT title, doc_type FROM knowledge_docs WHERE case_id = ?", cid)[0]
    assert doc["doc_type"] == "prd" and "approved v1" in doc["title"]
    assert "approval_decided" in [r["action"] for r in q("SELECT action FROM audit_log WHERE case_id = ?", cid)]


def test_approved_prd_is_searchable_by_later_cases(client):
    approved_prd()
    later = make_case()
    hits = tool(later, "search_knowledge", query="download reports CSV finance")["result"]["results"]
    assert any(h["type"] == "prd" for h in hits)


def test_pm_rejection_needs_a_comment_and_returns_to_drafting(client):
    cid, approval_id = submitted_prd()
    with pytest.raises(DecisionError) as err:
        decide(approval_id, MEERA, "reject")
    assert err.value.status == 400
    decide(approval_id, MEERA, "reject", "success metric is not measurable")
    assert q("SELECT status FROM prds")[0]["status"] == "draft" and status(cid) == "defining_requirements"
    assert q("SELECT status FROM requirement_items")[0]["status"] == "proposed"


def test_stale_version_cannot_be_approved(client):
    cid, approval_id = submitted_prd()
    with get_conn() as conn:
        conn.execute("UPDATE prds SET current_version = 7")
    with pytest.raises(DecisionError) as err:
        decide(approval_id, MEERA, "approve")
    assert err.value.status == 409 and "stale" in str(err.value)


@pytest.mark.parametrize("reviewer, code", [(RIYA, 403), (KIRAN, 403), (DEV, 403), (999, 403)])
def test_unauthorized_reviewers(client, reviewer, code):
    _, approval_id = submitted_prd()
    with pytest.raises(DecisionError) as err:
        decide(approval_id, reviewer, "approve")
    assert err.value.status == code
    assert q("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] == "pending"


def test_admin_may_decide_and_wrong_decision_words_are_rejected(client):
    _, approval_id = submitted_prd()
    with pytest.raises(DecisionError) as err:
        decide(approval_id, ADMIN, "accept_new")
    assert err.value.status == 400
    decide(approval_id, ADMIN, "approve")


def test_duplicate_decision_is_refused(client):
    _, approval_id = submitted_prd()
    decide(approval_id, MEERA, "approve")
    with pytest.raises(DecisionError) as err:
        decide(approval_id, ARJUN, "reject", "changed my mind")
    assert err.value.status == 409 and "already approved" in str(err.value)


def test_concurrent_decisions_exactly_one_wins(client):
    _, approval_id = submitted_prd()
    outcomes, barrier = [], threading.Barrier(2)

    def attempt(reviewer, decision, comment):
        barrier.wait()
        try:
            decide(approval_id, reviewer, decision, comment)
            outcomes.append("ok")
        except DecisionError as exc:
            outcomes.append(exc.status)
    threads = [threading.Thread(target=attempt, args=(MEERA, "approve", "")),
               threading.Thread(target=attempt, args=(ARJUN, "reject", "not ready yet"))]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert sorted(outcomes, key=str) == [409, "ok"]
    assert q("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] in ("approved", "rejected")


def test_partial_failure_rolls_back_the_whole_decision(client, monkeypatch):
    cid, approval_id = submitted_prd()

    def broken(*a, **k):
        raise RuntimeError("database hiccup (simulated)")
    monkeypatch.setattr(approvals_mod, "transition", broken)
    with pytest.raises(RuntimeError):
        decide(approval_id, MEERA, "approve")
    assert q("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] == "pending"
    assert q("SELECT status, approved_version FROM prds")[0] == {"status": "in_review", "approved_version": None}
    assert q("SELECT status FROM requirement_items")[0]["status"] == "proposed"
    assert q("SELECT * FROM knowledge_docs WHERE case_id = ?", cid) == []


# --- conflicts (S4) --------------------------------------------------------------------------------
def test_s4_conflict_keeps_original_and_records_both_sides(client):
    cid = approved_prd()                                           # R1 CSV agreed, requested by arjun
    out = tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R1", new_text="Reports only as PDF",
               rationale="auditors require tamper-evident PDF exports")
    assert out["ok"] and out["result"]["original_unchanged"]
    items = q("SELECT item_key, text, status, source_user_id FROM requirement_items ORDER BY id")
    assert items == [{"item_key": "R1", "text": CSV["text"], "status": "agreed", "source_user_id": ARJUN},
                     {"item_key": "R1", "text": "Reports only as PDF", "status": "conflicted", "source_user_id": MEERA}]
    approval_id = out["result"]["approval_id"]
    assert {n["to_user_id"] for n in q("SELECT to_user_id FROM notifications WHERE body LIKE '%conflict%'")} >= {ARJUN, MEERA}

    with pytest.raises(DecisionError) as err:                       # the author cannot decide her own change
        decide(approval_id, MEERA, "accept_new")
    assert err.value.status == 403

    decide(approval_id, ARJUN, "keep_existing", "finance workflow depends on CSV; add PDF later")
    with get_conn() as conn:
        record = conflict_record(conn, items and q("SELECT id FROM requirement_items WHERE status='rejected'")[0]["id"])
    assert record["original"] == {"id": record["original"]["id"], "text": CSV["text"], "status": "agreed",
                                  "requested_by": "Arjun (PM-A)", "rationale": CSV["rationale"]}
    assert record["proposed"]["rationale"] == "auditors require tamper-evident PDF exports"
    assert record["proposed"]["requested_by"] == "Meera (PM-B)" and record["proposed"]["status"] == "rejected"
    assert record["decision"]["status"] == "rejected" and record["decision"]["decided_by"] == "Arjun (PM-A)"
    assert "finance workflow" in record["decision"]["comment"]
    assert q("SELECT current_version FROM prds")[0]["current_version"] == 1          # nothing changed


def test_accepting_a_change_creates_a_new_version_that_needs_reapproval(client):
    cid = approved_prd()
    approval_id = tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R1", new_text="CSV and PDF exports",
                       rationale="auditors need PDF as well")["result"]["approval_id"]
    result = decide(approval_id, ADMIN, "accept_new", "support both formats")
    assert result["kept"] == "replacement" and result["new_version"] == 2
    items = q("SELECT text, status FROM requirement_items ORDER BY id")
    assert items == [{"text": CSV["text"], "status": "superseded"}, {"text": "CSV and PDF exports", "status": "agreed"}]
    prd = q("SELECT status, current_version, approved_version FROM prds")[0]
    assert prd == {"status": "in_review", "current_version": 2, "approved_version": 1}   # v2 not yet approved
    reapproval = q("SELECT * FROM approvals WHERE id = ?", result["reapproval_id"])[0]
    assert (reapproval["status"], reapproval["target_version"]) == ("pending", 2)
    assert status(cid) == "in_delivery"
    decide(result["reapproval_id"], ARJUN, "approve")
    assert q("SELECT approved_version FROM prds")[0]["approved_version"] == 2
    assert len(q("SELECT * FROM prd_versions")) == 2                                    # history preserved


def test_open_conflict_blocks_prd_approval_and_old_approval_becomes_stale(client):
    cid, first = submitted_prd()
    conflict = tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R1", new_text="PDF exports only",
                    rationale="audit requirement from compliance")["result"]["approval_id"]
    with pytest.raises(DecisionError) as err:
        decide(first, ARJUN, "approve")
    assert err.value.status == 409 and "conflicts" in str(err.value)
    result = decide(conflict, ARJUN, "accept_new", "compliance wins")
    with pytest.raises(DecisionError) as err:
        decide(first, ARJUN, "approve")
    assert err.value.status == 409 and "stale" in str(err.value)
    assert q("SELECT status FROM approvals WHERE id = ?", first)[0]["status"] == "superseded"
    decide(result["reapproval_id"], ARJUN, "approve")


def test_duplicate_conflict_on_same_requirement_is_refused(client):
    cid = approved_prd()
    tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R1", new_text="PDF only", rationale="audit needs PDF")
    out = tool(cid, "raise_requirement_conflict", who=ADMIN, item_ref="R1", new_text="XLSX only",
               rationale="ops prefers Excel files")
    assert out["ok"] is False and "already has a conflict" in out["error"]


def test_original_rationale_can_be_recorded_once(client):
    cid = make_case(status="defining_requirements")
    with get_conn() as conn:
        prd = conn.execute("INSERT INTO prds (case_id) VALUES (?)", (cid,)).lastrowid
        conn.execute("INSERT INTO requirement_items (prd_id, item_key, text, source_user_id) VALUES (?, 'R1', 'CSV', 3)",
                     (prd,))
    out = tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R1", new_text="PDF only",
               rationale="audit requirement", original_rationale="finance tooling")
    assert out["ok"], out
    assert q("SELECT rationale FROM requirement_items WHERE status = 'proposed'")[0]["rationale"] == "finance tooling"


# --- reclassification (S3) --------------------------------------------------------------------------
def s3_case():
    cid = make_case()
    tool(cid, "classify", category="bug", rationale="calls fail after 7 PM", confidence=0.4)
    out = tool(cid, "classify", category="config", rationale="policy CP-12 calling window", confidence=0.9,
               evidence_refs=[f"E{make_step(cid)}"])
    return cid, out["result"]["approval_id"]


def test_s3_pm_confirms_intended_behaviour(client):
    cid, approval_id = s3_case()
    decide(approval_id, ARJUN, "approve")
    assert q("SELECT category FROM cases WHERE id = ?", cid)[0]["category"] == "config"
    assert status(cid) == "awaiting_validation"
    assert [r["status"] for r in q("SELECT status FROM classifications ORDER BY id")] == ["accepted", "accepted"]


def test_s3_pm_rejects_so_investigation_continues(client):
    cid, approval_id = s3_case()
    decide(approval_id, ARJUN, "reject", "the window should be 20:00 now; this is a bug")
    assert q("SELECT category FROM cases WHERE id = ?", cid)[0]["category"] == "bug"
    assert status(cid) == "investigating"
    assert q("SELECT status FROM classifications ORDER BY id DESC")[0]["status"] == "rejected"


# --- the LLM can never decide ------------------------------------------------------------------------
def test_no_agent_tool_can_decide_anything():
    names = set(TOOLS)
    assert not {n for n in names if any(w in n for w in ("approve", "decide", "merge", "accept", "reject"))}


# --- HTTP API --------------------------------------------------------------------------------------
def test_api_inbox_is_role_filtered_and_shows_conflict_records(client):
    cid = approved_prd()
    tool(cid, "raise_requirement_conflict", who=MEERA, item_ref="R1", new_text="PDF only", rationale="audit needs PDF")
    inbox = client.get("/api/approvals", headers=auth("arjun")).json()
    assert [a["approval_type"] for a in inbox] == ["conflict"]
    assert inbox[0]["conflict"]["original"]["text"] == CSV["text"]
    assert client.get("/api/approvals", headers=auth("dev")).json() == []
    assert client.get("/api/approvals", headers=auth("riya")).status_code == 403


def test_api_decision_enforces_roles_and_runs_the_agent(client):
    _, approval_id = submitted_prd()
    res = client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("riya"))
    assert res.status_code == 403
    res = client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("dev"))
    assert res.status_code == 403 and "cannot decide pm approvals" in res.json()["detail"]
    assert "approval_decision_denied" in [r["action"] for r in q("SELECT action FROM audit_log")]
    res = client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("meera"))
    assert res.status_code == 200 and res.json()["prd_version"] == 1
    assert res.json()["agent"]["status"] == "failed"            # no LLM configured: decision still stands
    assert q("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] == "approved"
    res = client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("meera"))
    assert res.status_code == 409


def test_api_pr_decision_delegates_to_pr_review(client, sandbox):
    from tests.test_fix_pipeline import classify, edit, fix
    cid = make_case(requester_id=1, status="investigating")
    approval_id = fix(cid, classify(cid), [edit("s1_correct_fix")])["result"]["approval_id"]
    res = client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("arjun"))
    assert res.status_code == 403                                # PMs cannot merge code
    res = client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("dev"))
    assert res.status_code == 200 and res.json()["status"] == "merged"
    assert status(cid) == "awaiting_validation"
