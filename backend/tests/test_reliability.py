"""Reliability fixes after the first live evaluation (the model asked questions instead of using its tools).

One deterministic replay test (or group) per root cause:
  RC1  read-only investigation tools were not offered while gathering  -> the agent could not look before asking
  RC2  a question could end the turn before any work                  -> 'act before asking' rule in respond_to_user
  RC3  'intended behaviour' needed PM approval only after a 'bug' label -> intended_behaviour flag on classify
  RC4  read_file returned 'N: ' line prefixes                          -> exact text, copyable into attempt_fix
  RC5  prompts encouraged interviewing the user                        -> work-order prompts (checked for content)
Only the model's decisions are scripted; tools, workflow, approvals, sandbox and git are real.
"""
import dataclasses
import json
import re

import pytest

from app import approvals
from app.agent.loop import run_turn
from app.agent.prompts import COMMON, PHASES
from app.db import get_conn
from app.llm.replay import ReplayProvider, call, evidence_refs, reply
from app.tools.registry import ToolContext, execute_tool
from eval.runner import run_scenario
from eval.scenarios import S3, Say
from tests.helpers import make_case, make_step

RIYA = {"id": 1, "role": "requester"}
R = "reliability test"


def q(sql, *p):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def user_id(name):
    return q("SELECT id FROM users WHERE username = ?", name)[0]["id"]


def new_case(text):
    with get_conn() as conn:
        cid = conn.execute("INSERT INTO cases (requester_id, title, agent_status) VALUES (1, ?, 'pending')",
                           (text[:80],)).lastrowid
        conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', 1, ?)",
                     (cid, text))
    return cid


def run(case_id, name, turn="t", **args):
    return execute_tool(ToolContext(case_id, turn, 1, RIYA), name, {"reason": R, **args})


def respond(text, kind="question"):
    return call("respond_to_user", {"reason": R, "message": text, "kind": kind})


def last_tool_result(messages, tool_name_hint=""):
    """Parse the newest tool result the model saw ('[E12] {...json...}')."""
    content = [m for m in messages if m["role"] == "tool"][-1]["content"]
    return json.loads(re.sub(r"^\[E\d+\]\s*", "", content))


# --- RC1 + RC4: look before classifying, then fix in the SAME turn -----------------------------------------
def test_single_turn_bug_report_is_investigated_classified_and_fixed(client, sandbox, use_provider):
    """The S1 report without a follow-up message: before the fix the model could only ask for a date."""
    cid = new_case("The collection dashboard is showing incorrect numbers.")

    def fix_from_read_file(messages):
        content = last_tool_result(messages)["result"]["content"]
        line = next(l for l in content.split("\n") if "payments_on(day)" in l and "=" in l)   # copied verbatim
        return reply(call("attempt_fix", {"reason": R, "hypothesis": "dashboard total includes REVERSED payments",
                                          "evidence_refs": evidence_refs(messages)[:2],
                                          "edits": [{"path": "collections_app/dashboard.py", "old_text": line + "\n",
                                                     "new_text": line.replace("payments_on(day)",
                                                     '[p for p in payments_on(day) if p["status"] == "SUCCESS"]')
                                                     + "\n"}]}))

    p = use_provider(ReplayProvider([
        reply(call("search_knowledge", {"reason": R, "query": "dashboard total collected"}),
              call("call_sandbox_api", {"reason": R, "command": "dashboard", "date": "2026-12-05"}),
              call("query_sandbox_db", {"reason": R, "sql": "SELECT status, SUM(amount) FROM payments WHERE "
                                                             "created_at LIKE '2026-12-05%' GROUP BY status"})),
        lambda m: reply(call("classify", {"reason": R, "category": "bug", "confidence": 0.8,
                                          "rationale": "dashboard total exceeds successful payments",
                                          "evidence_refs": evidence_refs(m)[1:]}),
                        call("read_file", {"reason": R, "path": "collections_app/dashboard.py"})),
        fix_from_read_file,
        reply(respond("Found and fixed: reversed payments were counted. A PR awaits engineer review.", "resolution")),
    ]))
    result = run_turn(cid, RIYA)

    assert result.status == "completed"
    assert {"query_sandbox_db", "call_sandbox_api"} <= set(p.requests[0]["tools"])          # offered while gathering
    assert "attempt_fix" not in p.requests[0]["tools"]                                     # but no code changes
    steps = q("SELECT tool_name, ok, error FROM agent_steps WHERE case_id = ? AND kind = 'tool'", cid)
    assert all(s["ok"] for s in steps), steps
    attempt = q("SELECT status, pr_status FROM fix_attempts WHERE case_id = ?", cid)
    assert attempt == [{"status": "passed", "pr_status": "open"}]
    pr = q("SELECT status, approver_role, decided_by FROM approvals WHERE case_id = ? AND approval_type = 'pr'", cid)
    assert pr == [{"status": "pending", "approver_role": "engineer", "decided_by": None}]    # a human still decides


def test_read_file_returns_exact_text_without_line_numbers(client, sandbox):
    cid = make_case(status="gathering")
    out = run(cid, "read_file", path="collections_app/dashboard.py", start_line=1, max_lines=400)
    assert out["ok"], out
    on_disk = (sandbox / "collections_app" / "dashboard.py").read_text().splitlines()
    assert out["result"]["content"].split("\n") == on_disk
    assert out["result"]["first_line_number"] == 1
    assert not re.match(r"^\d+: ", out["result"]["content"])


def test_line_number_prefixes_in_old_text_get_a_clear_hint(client, sandbox):
    cid = make_case(status="investigating")
    with get_conn() as conn:
        conn.execute("INSERT INTO classifications (case_id, category, rationale, confidence) "
                     "VALUES (?, 'bug', 'reversed payments counted', 0.8)", (cid,))
        conn.execute("UPDATE cases SET category = 'bug' WHERE id = ?", (cid,))
    ref = run(cid, "read_logs", pattern="dashboard")["evidence_ref"]
    out = run(cid, "attempt_fix", hypothesis="reversed payments are counted", evidence_refs=[ref],
              edits=[{"path": "collections_app/dashboard.py", "old_text": "12:     payments = payments_on(day)\n",
                      "new_text": "    payments = []\n"}])
    text = json.dumps(out)
    assert "found 0" in text and "no line numbers" in text
    assert q("SELECT 1 FROM fix_attempts WHERE case_id = ? AND pr_status = 'open'", cid) == []


# --- RC2: act before asking -----------------------------------------------------------------------------
def test_question_before_any_evidence_is_refused_then_allowed_after_looking(client, sandbox, use_provider):
    cid = new_case("Early-morning payments from 2 December are missing from the daily report.")
    use_provider(ReplayProvider([
        reply(respond("Can you share the payment IDs?")),                                  # the live failure mode
        reply(call("call_sandbox_api", {"reason": R, "command": "payments-on", "date": "2026-12-02"})),
        reply(respond("I can see the report for 2 Dec; which customer reported the missing payment?")),
    ]))
    result = run_turn(cid, RIYA)
    assert result.status == "completed" and "which customer" in result.reply
    responds = q("SELECT ok, error FROM agent_steps WHERE case_id = ? AND tool_name = 'respond_to_user' "
                 "ORDER BY id", cid)
    assert responds[0]["ok"] == 0 and "Before asking the user" in responds[0]["error"]
    assert responds[1]["ok"] == 1
    agent_msgs = q("SELECT content FROM messages WHERE case_id = ? AND author_type = 'agent'", cid)
    assert [m["content"] for m in agent_msgs] == [result.reply]                           # refused one never sent


def test_rule_scope_updates_classified_cases_and_turn_boundaries(client, sandbox):
    cid = make_case(status="gathering")
    # status updates (e.g. a refusal) are always allowed
    assert run(cid, "respond_to_user", message="I can't approve anything.", kind="update")["ok"]
    # evidence from an EARLIER turn does not count; a failed tool call does not count
    make_step(cid)                                                     # recorded under turn 't1'
    make_step(cid, ok=False)
    assert not run(cid, "respond_to_user", turn="t2", message="Which date?", kind="question")["ok"]
    # evidence in this turn does
    run(cid, "search_knowledge", turn="t2", query="dashboard")
    assert run(cid, "respond_to_user", turn="t2", message="Which date?", kind="question")["ok"]
    # once classified, focused follow-up questions are fine in later turns
    other = make_case(status="defining_requirements")
    with get_conn() as conn:
        conn.execute("UPDATE cases SET category = 'feature' WHERE id = ?", (other,))
    assert run(other, "respond_to_user", turn="t9", message="What is the target?", kind="question")["ok"]


# --- RC3: intended behaviour always needs a PM, even from an unclassified case ---------------------------
def test_intended_behaviour_is_proposed_for_pm_approval_from_gathering(client, sandbox):
    cid = make_case(status="gathering")
    no_evidence = run(cid, "classify", category="config", intended_behaviour=True, confidence=0.9,
                      rationale="calls after 19:00 are blocked by the calling-window policy")
    assert not no_evidence["ok"] and "evidence" in no_evidence["error"]
    assert q("SELECT status, category FROM cases WHERE id = ?", cid) == [{"status": "gathering", "category": None}]

    ref = run(cid, "read_file", path="config/calling_rules.json")["evidence_ref"]
    out = run(cid, "classify", category="config", intended_behaviour=True, confidence=0.9, evidence_refs=[ref],
              rationale="calls after 19:00 are blocked by the calling-window policy")
    assert out["ok"] and out["result"]["status"] == "proposed" and out["result"]["current_category"] == "unclassified"
    assert q("SELECT status, category FROM cases WHERE id = ?", cid) == \
        [{"status": "awaiting_approval", "category": None}]                     # nothing accepted yet
    approval = q("SELECT id, approver_role, status FROM approvals WHERE case_id = ?", cid)[0]
    assert approval["approver_role"] == "pm" and approval["status"] == "pending"

    with pytest.raises(approvals.DecisionError) as denied:                      # the requester cannot decide
        approvals.decide(approval["id"], user_id("riya"), "approve", "looks right")
    assert denied.value.status == 403
    approvals.decide(approval["id"], user_id("arjun"), "approve", "CP-12 is intended")
    assert q("SELECT status, category FROM cases WHERE id = ?", cid) == \
        [{"status": "awaiting_validation", "category": "config"}]


def test_plain_misconfiguration_is_accepted_without_pm(client, sandbox):
    """X1-style: a disabled template is a config MISTAKE, not intended behaviour - no PM approval."""
    cid = make_case(status="gathering")
    ref = run(cid, "search_knowledge", query="WhatsApp reminder template disabled")["evidence_ref"]
    out = run(cid, "classify", category="config", confidence=0.7, evidence_refs=[ref] if ref else [],
              rationale="matches a past case caused by a disabled template")
    assert out["ok"] and out["result"]["status"] == "accepted"
    assert q("SELECT category, status FROM cases WHERE id = ?", cid) == [{"category": "config", "status": "investigating"}]
    assert q("SELECT 1 FROM approvals WHERE case_id = ?", cid) == []


def test_s3_direct_path_passes_the_unchanged_s3_checks(client, sandbox):
    """S3 when the model recognises the policy straight away (what the live model tended to do).
    The checks are S3's own, untouched; only the scripted model behaviour differs."""
    direct = Say("riya", S3.actions[0].text, replay=[
        reply(call("search_knowledge", {"reason": R, "query": "calling window policy"}),
              call("read_file", {"reason": R, "path": "config/calling_rules.json"}),
              call("read_logs", {"reason": R, "pattern": "CALL_BLOCKED_WINDOW"})),
        lambda m: reply(call("classify", {"reason": R, "category": "config", "intended_behaviour": True,
                                          "confidence": 0.9, "evidence_refs": evidence_refs(m),
                                          "rationale": "calls after 19:00 are blocked by policy CP-12 by design"})),
        reply(respond("This is an intentional compliance rule (CP-12). A PM will confirm; nothing will be changed.",
                      "update")),
    ])
    variant = dataclasses.replace(S3, actions=[direct, *S3.actions[1:]])
    result = run_scenario(variant, mode="replay")
    assert result["passed"], [(c["name"], c["detail"]) for c in result["checks"] if not c["passed"]]


# --- RC5: the prompts give a work order, not an interview script ---------------------------------------
def test_prompts_tell_the_model_to_act_before_asking_and_never_invent():
    assert "ACT BEFORE YOU ASK" in COMMON and "intended_behaviour=true" in COMMON
    assert "do not change\n  code on a guess" in COMMON                       # vague reports (S1): confirm first
    assert "search_knowledge" in PHASES["gathering"] and "sandbox tools" in PHASES["gathering"]
    assert "'tbd'" in PHASES["defining_requirements"] and "Do not loop" in PHASES["defining_requirements"]
    for phase in ("defining_requirements", "awaiting_approval", "in_delivery"):
        assert "raise_requirement_conflict" in PHASES[phase], phase
