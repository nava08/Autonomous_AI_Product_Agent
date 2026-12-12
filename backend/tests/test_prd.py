"""PRD drafting and submission: versioning, locked agreed items, completeness and honesty checks."""
import json

import pytest

from app.db import get_conn
from app.tools.registry import ToolContext, execute_tool, tools_for_status
from tests.helpers import make_case

RIYA = {"id": 1, "role": "requester"}
ARJUN = {"id": 3, "role": "pm"}

FULL = {
    "problem_statement": "Agents spend too long on post-call notes, reducing calls per shift.",
    "business_impact": "Fewer customer contacts per day lowers collections.",
    "current_baseline": "unknown - not measured today",
    "proposed_solution": "Auto-draft call summaries that agents confirm.",
    "affected_users": ["collection agents", "team leads"],
    "alternatives": [
        {"option": "AI call summaries", "pros": "saves typing", "cons": "needs review", "decision": "chosen"},
        {"option": "Shorter wrap-up form", "pros": "cheap", "cons": "less data", "decision": "deferred"}],
    "acceptance_criteria": [{"id": "AC1", "given": "a completed call", "when": "the agent opens wrap-up",
                             "then": "a draft summary is shown within 5 seconds"}],
    "success_metrics": [{"name": "wrap-up time", "baseline": "unknown", "target": "tbd", "target_source": "tbd",
                         "measurement": "median seconds from hang-up to next call"}],
    "edge_cases": ["call dropped after 3 seconds"],
    "open_questions": ["What is today's median wrap-up time?"],
}
REQ = {"text": "Draft a summary for every completed call", "priority": "must",
       "rationale": "agents asked to stop retyping"}


def tool(case_id, name, who=RIYA, **args):
    return execute_tool(ToolContext(case_id, "t", 1, who), name, {"reason": "test", **args})


def prd_case(status="defining_requirements"):
    return make_case(status=status)


def q(sql, *p):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def test_tools_only_available_while_defining_requirements():
    assert {"update_prd", "submit_prd_for_approval"} <= {t.name for t in tools_for_status("defining_requirements")}
    assert "update_prd" not in {t.name for t in tools_for_status("awaiting_approval")}
    assert "update_prd" not in {t.name for t in tools_for_status("investigating")}


def test_first_update_creates_v1_and_partial_updates_keep_other_sections(client):
    cid = prd_case()
    out = tool(cid, "update_prd", change_summary="initial draft", sections={"problem_statement": "Slow wrap-up"},
               new_requirements=[REQ])
    assert out["ok"] and out["result"]["version"] == 1 and out["result"]["added_requirements"] == ["R1"]
    assert "missing business impact" in out["result"]["still_missing_for_submission"]
    out = tool(cid, "update_prd", change_summary="add impact", sections={"business_impact": "Lower collections"})
    assert out["result"]["version"] == 2
    prd = q("SELECT * FROM prds WHERE case_id = ?", cid)[0]
    s = json.loads(prd["sections_json"])
    assert s["problem_statement"] == "Slow wrap-up" and s["business_impact"] == "Lower collections"
    versions = q("SELECT version, content_md FROM prd_versions WHERE prd_id = ? ORDER BY version", prd["id"])
    assert [v["version"] for v in versions] == [1, 2]
    assert "Lower collections" not in versions[0]["content_md"] and "Lower collections" in versions[1]["content_md"]


def test_requirement_source_is_the_initiating_human_not_the_model(client):
    cid = prd_case()
    tool(cid, "update_prd", who=ARJUN, change_summary="PM input", new_requirements=[REQ])
    item = q("SELECT source_user_id, rationale FROM requirement_items")[0]
    assert item == {"source_user_id": 3, "rationale": "agents asked to stop retyping"}


def test_editing_a_proposed_requirement_keeps_history(client):
    cid = prd_case()
    tool(cid, "update_prd", change_summary="first draft", new_requirements=[REQ])
    out = tool(cid, "update_prd", change_summary="refine R1",
               edits=[{"item_ref": "r1", "new_text": "Draft a summary for calls longer than 30 s", "rationale": "x" * 6}])
    assert out["ok"]
    history = q("SELECT item_key, status, text FROM requirement_items ORDER BY id")
    assert [(h["item_key"], h["status"]) for h in history] == [("R1", "superseded"), ("R1", "proposed")]


def test_agreed_requirements_are_locked(client):
    cid = prd_case()
    tool(cid, "update_prd", change_summary="first draft", new_requirements=[REQ])
    with get_conn() as conn:
        conn.execute("UPDATE requirement_items SET status = 'agreed', agreed_by = 3")
    out = tool(cid, "update_prd", change_summary="try edit",
               edits=[{"item_ref": "R1", "new_text": "Something else entirely", "rationale": "changed mind"}])
    assert out["ok"] is False and "raise_requirement_conflict" in out["error"]
    out = tool(cid, "update_prd", change_summary="try withdraw", withdraw=["R1"])
    assert out["ok"] is False and "conflict decision" in out["error"]
    assert q("SELECT text FROM requirement_items")[0]["text"] == REQ["text"]


@pytest.mark.parametrize("args, message", [
    ({}, "nothing to change"),
    ({"sections": {"acceptance_criteria": [{"id": "criterion-1", "given": "a", "when": "b", "then": "c"}]}},
     "invalid arguments"),
    ({"sections": {"success_metrics": [{**FULL["success_metrics"][0], "target_source": "guess"}]}}, "invalid arguments"),
    ({"sections": {"surprise_field": "x"}}, "invalid arguments"),
    ({"new_requirements": [REQ] * 11}, "invalid arguments"),
    ({"sections": {"problem_statement": "x" * 1501}}, "invalid arguments"),
])
def test_invalid_updates_rejected(client, args, message):
    out = tool(prd_case(), "update_prd", change_summary="bad change", **args)
    assert out["ok"] is False and message in out["error"]


# --- submission ----------------------------------------------------------------------------------
def test_incomplete_prd_is_refused_with_a_list(client):
    cid = prd_case()
    tool(cid, "update_prd", change_summary="partial", sections={"problem_statement": "p"})
    out = tool(cid, "submit_prd_for_approval", summary="please review this")
    for expected in ("missing business impact", "alternatives considered", "acceptance criteria",
                     "success metrics", "edge cases", "at least one requirement"):
        assert expected in out["error"]
    assert q("SELECT * FROM approvals") == []


def test_tbd_metric_needs_an_open_question(client):
    cid = prd_case()
    tool(cid, "update_prd", change_summary="full draft", sections={**FULL, "open_questions": []}, new_requirements=[REQ])
    out = tool(cid, "submit_prd_for_approval", summary="please review this")
    assert "need a matching open question" in out["error"]


def test_invented_stakeholder_target_is_refused(client):
    cid = prd_case()
    metric = {**FULL["success_metrics"][0], "target": "reduce wrap-up time by 30%", "target_source": "stakeholder"}
    tool(cid, "update_prd", change_summary="full draft", sections={**FULL, "success_metrics": [metric]},
         new_requirements=[REQ])
    out = tool(cid, "submit_prd_for_approval", summary="please review this")
    assert out["ok"] is False and "30 was never said" in out["error"]
    with get_conn() as conn:                       # once a user actually states it, it is honest
        conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', 3, ?)",
                     (cid, "We want wrap-up time down by 30% this quarter."))
    assert tool(cid, "submit_prd_for_approval", summary="please review this")["ok"]


def test_successful_submission_targets_the_exact_version(client):
    cid = prd_case()
    tool(cid, "update_prd", change_summary="full draft", sections=FULL, new_requirements=[REQ])
    out = tool(cid, "submit_prd_for_approval", summary="ready for review")
    assert out["ok"], out
    approval = q("SELECT approval_type, target_version, approver_role, status FROM approvals")[0]
    assert approval == {"approval_type": "prd", "target_version": 1, "approver_role": "pm", "status": "pending"}
    assert q("SELECT status FROM prds")[0]["status"] == "in_review"
    assert q("SELECT status FROM cases WHERE id = ?", cid)[0]["status"] == "awaiting_approval"
    assert len(q("SELECT * FROM notifications WHERE to_user_id IN (3, 4)")) == 2
    # duplicate submission: the phase gate no longer offers the tool
    again = tool(cid, "submit_prd_for_approval", summary="ready for review")
    assert again["ok"] is False and "not available" in again["error"]


def test_a_new_version_supersedes_the_pending_approval(client):
    """Requirement: approval is tied to an exact version; a modification invalidates it."""
    cid = prd_case()
    tool(cid, "update_prd", change_summary="full draft", sections=FULL, new_requirements=[REQ])
    tool(cid, "submit_prd_for_approval", summary="ready for review")
    with get_conn() as conn:                       # e.g. the PM sent it back and the agent edits again
        conn.execute("UPDATE cases SET status = 'defining_requirements' WHERE id = ?", (cid,))
    tool(cid, "update_prd", change_summary="tweak risks", sections={"risks": ["agents ignore drafts"]})
    approval = q("SELECT status, comment FROM approvals")[0]
    assert approval["status"] == "superseded" and "version 2" in approval["comment"]
    assert q("SELECT status, current_version FROM prds")[0] == {"status": "draft", "current_version": 2}


def test_rendered_prd_contains_all_sections(client):
    cid = prd_case()
    tool(cid, "update_prd", change_summary="full draft", sections=FULL, new_requirements=[REQ])
    md = q("SELECT content_md FROM prd_versions")[0]["content_md"]
    for heading in ("## Problem", "## Alternatives considered", "## Requirements", "## Acceptance criteria",
                    "## Success metrics", "## Edge cases", "## Open questions"):
        assert heading in md
    assert "| R1 | must |" in md and "**AC1**: Given a completed call" in md


def test_context_shows_prd_state_and_whats_missing(client):
    from app.agent.context import build_context
    cid = prd_case()
    with get_conn() as conn:
        conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', 1, 'x')", (cid,))
    tool(cid, "update_prd", change_summary="partial", sections={"problem_statement": "p"}, new_requirements=[REQ])
    system = build_context(cid)[0]["content"]
    assert "PRD: version 1, status draft" in system and "R1 [proposed, must]" in system
    assert "PRD STILL MISSING: missing business impact" in system
