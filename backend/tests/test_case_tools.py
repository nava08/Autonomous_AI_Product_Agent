"""Case tools through the real executor: respond, facts, knowledge, classify (incl. S3 approval), escalate."""
import pytest

from app.db import get_conn
from app.tools.registry import ToolContext, execute_tool
from tests.helpers import make_case, make_step

RIYA = {"id": 1, "role": "requester"}


def run(case_id, name, **args):
    return execute_tool(ToolContext(case_id, "t", 1, RIYA), name, {"reason": "test", **args})


def one(sql, *params):
    with get_conn() as conn:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None


def all_rows(sql, *params):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --- respond / facts / knowledge -------------------------------------------------------
def test_respond_saves_an_agent_message(client):
    case_id = make_case()
    run(case_id, "search_knowledge", query="dashboard total")          # act before asking (see below)
    out = run(case_id, "respond_to_user", message="Which date shows the wrong total?", kind="question",
              missing_info=["date"])
    assert out["ok"] and out["evidence_ref"] is None
    assert one("SELECT author_type, content FROM messages WHERE case_id = ?", case_id) == \
        {"author_type": "agent", "content": "Which date shows the wrong total?"}


def test_record_facts_upserts(client):
    case_id = make_case()
    run(case_id, "record_facts", facts=[{"key": "affected_date", "value": "2026-12-04", "source": "user"}])
    run(case_id, "record_facts", facts=[{"key": "affected_date", "value": "2026-12-05", "source": "user"},
                                        {"key": "metric", "value": "total collected", "source": "user"}])
    facts = all_rows("SELECT key, value FROM case_facts WHERE case_id = ? ORDER BY key", case_id)
    assert facts == [{"key": "affected_date", "value": "2026-12-05"}, {"key": "metric", "value": "total collected"}]


@pytest.mark.parametrize("bad", [{"key": "Bad Key", "value": "x", "source": "user"},
                                 {"key": "ok_key", "value": "", "source": "user"},
                                 {"key": "ok_key", "value": "x", "source": "guess"}])
def test_record_facts_validation(client, bad):
    assert run(make_case(), "record_facts", facts=[bad])["ok"] is False


def test_search_knowledge_is_evidence_and_flags_outdated_docs(client):
    case_id = make_case()
    out = run(case_id, "search_knowledge", query="calling window after 7 PM")
    assert out["ok"] and out["evidence_ref"]
    titles = {r["title"]: r for r in out["result"]["results"]}
    assert titles["Collection calling window"]["outdated"] is False
    old = titles["Collection calling window (old)"]
    assert old["outdated"] is True and old["superseded_by"] == "Collection calling window"


def test_search_knowledge_ignores_fts_syntax(client):
    out = run(make_case(), "search_knowledge", query='dialer" OR body:* NEAR(')
    assert out["ok"]


# --- classify -----------------------------------------------------------------------------
def test_initial_classification_without_evidence_moves_to_investigating(client):
    case_id = make_case()
    out = run(case_id, "classify", category="bug", rationale="dashboard total reportedly wrong", confidence=0.5)
    assert out["result"] == {"category": "bug", "status": "accepted", "phase": "investigating"}
    assert one("SELECT status, category FROM cases WHERE id = ?", case_id) == {"status": "investigating", "category": "bug"}


def test_feature_goes_to_defining_requirements(client):
    case_id = make_case()
    run(case_id, "classify", category="feature", rationale="asks for a new AI capability", confidence=0.6)
    assert one("SELECT status FROM cases WHERE id = ?", case_id)["status"] == "defining_requirements"


def test_bug_past_gathering_needs_evidence_from_this_case(client):
    case_id = make_case(status="investigating")
    out = run(case_id, "classify", category="bug", rationale="dashboard includes reversals", confidence=0.8)
    assert out["ok"] is False and "at least one evidence" in out["error"]
    foreign = make_step(make_case(requester_id=2))
    out = run(case_id, "classify", category="bug", rationale="dashboard includes reversals", confidence=0.8,
              evidence_refs=[f"E{foreign}"])
    assert out["ok"] is False and "another case" in out["error"]
    out = run(case_id, "classify", category="bug", rationale="dashboard includes reversals", confidence=0.8,
              evidence_refs=[f"E{make_step(case_id)}"])
    assert out["ok"]


def test_s3_bug_to_config_is_only_proposed_until_pm_approves(client):
    """Requirement: the original classification is not overwritten before PM approval."""
    case_id = make_case()
    run(case_id, "classify", category="bug", rationale="user says calls fail after 7 PM", confidence=0.4)
    ref = f"E{make_step(case_id)}"
    out = run(case_id, "classify", category="config", rationale="calling window 08:00-19:00 is policy CP-12",
              confidence=0.9, evidence_refs=[ref])
    assert out["ok"] and out["result"]["status"] == "proposed"
    case = one("SELECT status, category FROM cases WHERE id = ?", case_id)
    assert case == {"status": "awaiting_approval", "category": "bug"}            # still 'bug'
    history = all_rows("SELECT category, status FROM classifications WHERE case_id = ? ORDER BY id", case_id)
    assert history == [{"category": "bug", "status": "accepted"}, {"category": "config", "status": "proposed"}]
    approval = one("SELECT approval_type, approver_role, status FROM approvals WHERE case_id = ?", case_id)
    assert approval == {"approval_type": "reclassification", "approver_role": "pm", "status": "pending"}
    assert one("SELECT COUNT(*) AS n FROM notifications WHERE to_user_id IN (3, 4) AND case_id = ?", case_id)["n"] == 2


def test_s3_proposal_requires_evidence_and_blocks_fixes(client, sandbox):
    case_id = make_case()
    run(case_id, "classify", category="bug", rationale="user says calls fail after 7 PM", confidence=0.4)
    out = run(case_id, "classify", category="config", rationale="probably intended behaviour", confidence=0.7)
    assert out["ok"] is False and "evidence" in out["error"]
    ref = f"E{make_step(case_id)}"
    run(case_id, "classify", category="config", rationale="calling window is policy CP-12", confidence=0.9,
        evidence_refs=[ref])
    from app.fix_pipeline import FixRejected, attempt_fix
    with get_conn() as conn:                       # even if the phase were investigating, the proposal blocks fixes
        conn.execute("UPDATE cases SET status = 'investigating' WHERE id = ?", (case_id,))
    with pytest.raises(FixRejected, match="awaiting PM approval"):
        attempt_fix(case_id, "a hypothesis long enough", [{"path": "collections_app/dialer.py",
                                                          "old_text": "x", "new_text": "y"}], [ref])


def test_too_many_reclassifications_escalate(client):
    case_id = make_case()
    for cat in ("feature", "enhancement", "feature"):
        run(case_id, "classify", category=cat, rationale="changing my mind again", confidence=0.5)
    out = run(case_id, "classify", category="enhancement", rationale="and once more again", confidence=0.5)
    assert out["result"] == {"escalated": True}
    assert one("SELECT status FROM cases WHERE id = ?", case_id)["status"] == "escalated"


def test_duplicate_closes_with_link(client):
    original, dup = make_case(), make_case()
    out = run(dup, "classify", category="duplicate", rationale="same dashboard issue as earlier case",
              confidence=0.9, duplicate_of_case_id=original)
    assert out["ok"]
    assert one("SELECT status, duplicate_of FROM cases WHERE id = ?", dup) == {"status": "closed", "duplicate_of": original}
    assert run(make_case(), "classify", category="duplicate", rationale="duplicate of nothing", confidence=0.9,
               duplicate_of_case_id=999)["ok"] is False


# --- escalate -------------------------------------------------------------------------------
def test_escalate_creates_ticket_with_evidence(client):
    case_id = make_case(status="investigating")
    ref = make_step(case_id)
    out = run(case_id, "escalate", summary="Root cause unclear after log and DB review.", evidence_refs=[f"E{ref}"])
    assert out["ok"]
    ticket = one("SELECT description FROM tickets WHERE case_id = ?", case_id)
    assert f"E{ref}" in ticket["description"]
    assert one("SELECT status FROM cases WHERE id = ?", case_id)["status"] == "escalated"
    assert run(case_id, "escalate", summary="escalating twice is not allowed")["ok"] is False


def test_closed_cases_accept_no_agent_tools(client):
    case_id = make_case(status="closed")
    assert run(case_id, "respond_to_user", message="hi", kind="update")["ok"] is False
