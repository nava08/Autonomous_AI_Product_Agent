"""Investigation tools through the real executor: checks, evidence and trace."""
import json

import pytest

from app.db import get_conn
from app.tools.registry import TOOLS, ToolContext, execute_tool, tools_for_status
from tests.helpers import make_case

RIYA = {"id": 1, "role": "requester"}
KIRAN = {"id": 2, "role": "requester"}


@pytest.fixture
def ctx(client, sandbox):
    case_id = make_case(requester_id=1, status="investigating")
    return ToolContext(case_id=case_id, turn_id="turn-1", step_no=1, initiator=RIYA)


def run(ctx, name, **args):
    return execute_tool(ctx, name, {"reason": "test investigation", **args})


def step_row(step_id):
    with get_conn() as conn:
        return dict(conn.execute("SELECT * FROM agent_steps WHERE id = ?", (step_id,)).fetchone())


# --- allowed operations (one example each) ---------------------------------------
def test_query_sandbox_db(ctx):
    out = run(ctx, "query_sandbox_db",
              sql="SELECT SUM(amount) FROM payments WHERE status = 'SUCCESS' AND created_at LIKE '2026-12-05%'")
    assert out["ok"] and out["result"]["rows"] == [[10200]]
    assert out["evidence_ref"] == f"E{out['step_id']}"


def test_call_sandbox_api_shows_the_s1_mismatch(ctx):
    out = run(ctx, "call_sandbox_api", command="dashboard", date="2026-12-05")
    assert out["ok"] and out["result"]["response"]["total_collected"] == 12900


def test_read_file(ctx):
    out = run(ctx, "read_file", path="collections_app/dashboard.py")
    assert out["ok"] and "sum(p[\"amount\"] for p in payments)" in out["result"]["content"]


def test_search_code(ctx):
    out = run(ctx, "search_code", term="window_end")
    paths = {m["path"] for m in out["result"]["matches"]}
    assert {"collections_app/dialer.py", "config/calling_rules.json"} <= paths


def test_read_logs(ctx):
    out = run(ctx, "read_logs", pattern="CALL_BLOCKED_WINDOW")
    assert out["ok"] and out["result"]["total_matches"] == 3


def test_successful_read_is_traced_as_evidence(ctx):
    out = run(ctx, "read_logs", pattern="dashboard")
    row = step_row(out["step_id"])
    assert (row["is_evidence"], row["ok"], row["tool_name"], row["reason"]) == (1, 1, "read_logs", "test investigation")
    assert json.loads(row["result_json"])["total_matches"] == 2
    assert "2 log line(s)" in row["result_excerpt"]


# --- rejected calls (always traced, never evidence) ------------------------------
@pytest.mark.parametrize("name, args, message", [
    ("query_sandbox_db", {"sql": "DELETE FROM payments"}, "only read-only"),
    ("read_file", {"path": "../sandbox.db"}, "outside the sandbox"),
    ("call_sandbox_api", {"command": "dashboard"}, "needs 'date'"),
    ("call_sandbox_api", {"command": "rm", "date": "2026-12-05"}, "invalid arguments"),
    ("call_sandbox_api", {"command": "dashboard", "date": "2026-12-05; ls"}, "invalid arguments"),
    ("read_file", {"path": "x.py", "evil": 1}, "invalid arguments"),
    ("run_shell", {"cmd": "id"}, "unknown tool"),
])
def test_bad_calls_are_rejected_and_traced(ctx, name, args, message):
    out = run(ctx, name, **args)
    assert out["ok"] is False and message in out["error"]
    row = step_row(out["step_id"])
    assert (row["ok"], row["is_evidence"]) == (0, 0)


def test_reason_is_required(ctx):
    out = execute_tool(ctx, "read_logs", {"pattern": "dialer"})
    assert out["ok"] is False and "reason" in out["error"]


def test_phase_gate(client, sandbox):
    # Read-only tools work while gathering (look before asking); changing code (attempt_fix) does not.
    case_id = make_case(requester_id=1, status="gathering")
    assert run(ToolContext(case_id, "t", 1, RIYA), "read_logs", pattern="dialer")["ok"] is True
    out = run(ToolContext(case_id, "t", 1, RIYA), "attempt_fix", hypothesis="x" * 20, evidence_refs=[1],
              edits=[{"path": "collections_app/dashboard.py", "old_text": "a", "new_text": "b"}])
    assert out["ok"] is False and "not available while the case is 'gathering'" in out["error"]
    read_tools = {"query_sandbox_db", "read_file", "search_code", "read_logs", "call_sandbox_api"}
    case_tools = {"respond_to_user", "record_facts", "search_knowledge", "classify", "escalate"}
    assert {t.name for t in tools_for_status("gathering")} == read_tools | case_tools
    assert {t.name for t in tools_for_status("investigating")} == read_tools | case_tools | {"attempt_fix"}
    for phase in ("awaiting_approval", "defining_requirements", "in_delivery", "closed", "escalated"):
        assert not read_tools & {t.name for t in tools_for_status(phase)}, phase
        assert "attempt_fix" not in {t.name for t in tools_for_status(phase)}


def test_initiator_without_case_access_is_denied_and_audited(ctx):
    out = execute_tool(ToolContext(ctx.case_id, "t", 1, KIRAN), "read_logs",
                       {"reason": "probe", "pattern": "dialer"})
    assert out["ok"] is False and "cannot access case" in out["error"]
    with get_conn() as conn:
        actions = [r[0] for r in conn.execute("SELECT action FROM audit_log WHERE case_id = ?", (ctx.case_id,))]
    assert "agent_action_denied" in actions


def test_tool_schemas_come_from_the_validation_models():
    schema = TOOLS["call_sandbox_api"].schema()
    assert schema["parameters"]["properties"]["command"]["enum"] == ["dashboard", "payments-on", "can-call"]
    assert "reason" in schema["parameters"]["required"]
