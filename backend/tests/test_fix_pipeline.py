"""attempt_fix: success, failure, rollback and partial-failure paths.

Every failure test checks the same two invariants:
  * the sandbox is back on a clean main at the starting commit with no attempt branch;
  * nothing approvable exists (no open PR, no PR approval).
"""
import json
import sqlite3
from pathlib import Path

import pytest

from app import config, fix_pipeline
from app.db import get_conn
from app.safety.runner import run_safe
from app.tools.registry import ToolContext, execute_tool
from tests.helpers import make_case, make_step

PATCHES = json.loads((Path(__file__).parent / "fixtures" / "sandbox_patches.json").read_text())
RIYA = {"id": 1, "role": "requester"}
KIRAN = {"id": 2, "role": "requester"}


# --- helpers ---------------------------------------------------------------------
def edit(name):
    p = PATCHES[name]
    return {"path": p["path"], "old_text": p["old_text"], "new_text": p["new_text"]}


def git(*args):
    return run_safe("git", list(args)).stdout.strip()


def snapshot():
    """Everything that must be unchanged after a rejected or rolled-back attempt."""
    return {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "head": git("rev-parse", "HEAD"),
            "status": git("status", "--porcelain"), "branches": git("branch", "--list")}


def classify(case_id, category="bug", confidence=0.8):
    step = make_step(case_id)
    with get_conn() as conn:
        conn.execute("INSERT INTO classifications (case_id, category, rationale, confidence, evidence_refs) "
                     "VALUES (?, ?, 'test', ?, ?)", (case_id, category, confidence, json.dumps([step])))
    return f"E{step}"


@pytest.fixture
def bug_case(client, sandbox):
    case_id = make_case(requester_id=1, status="investigating")
    ref = classify(case_id)
    return case_id, ref


def fix(case_id, ref, edits, initiator=RIYA, hypothesis="dashboard counts REVERSED and FAILED payments"):
    out = execute_tool(ToolContext(case_id, "turn", 1, initiator), "attempt_fix",
                       {"reason": "fix the root cause", "hypothesis": hypothesis, "edits": edits, "evidence_refs": [ref]})
    return out


def rows(sql, *params):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def assert_nothing_approvable(case_id):
    assert rows("SELECT * FROM fix_attempts WHERE case_id = ? AND pr_status != 'none'", case_id) == []
    assert rows("SELECT * FROM approvals WHERE case_id = ? AND approval_type = 'pr'", case_id) == []


def assert_clean_main(before):
    after = snapshot()
    assert after == before, (before, after)


def cli_total(day="2026-12-05"):
    return json.loads(run_safe("sandbox_cli", ["dashboard", "--date", day]).stdout)["total_collected"]


# --- success -----------------------------------------------------------------------
def test_s1_correct_fix_opens_pr_and_requests_engineer_approval(bug_case):
    case_id, ref = bug_case
    before = snapshot()
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert out["ok"], out
    r = out["result"]
    assert (r["outcome"], r["pr_open"], r["failure_stage"]) == ("passed", True, None)
    assert out["evidence_ref"] == f"E{out['step_id']}"                       # citable later

    attempt = rows("SELECT * FROM fix_attempts WHERE id = ?", r["attempt_id"])[0]
    assert (attempt["status"], attempt["pr_status"]) == ("passed", "open")
    assert "-    payments = payments_on(day)" in attempt["diff_text"]
    approval = rows("SELECT * FROM approvals WHERE case_id = ?", case_id)[0]
    assert (approval["approval_type"], approval["approver_role"], approval["status"]) == ("pr", "engineer", "pending")
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "awaiting_approval"
    assert rows("SELECT COUNT(*) AS n FROM notifications WHERE to_user_id = 5", )[0]["n"] == 1     # dev

    # main is untouched until a human merges; the PR branch exists with one commit
    after = snapshot()
    assert (after["branch"], after["head"], after["status"]) == ("main", before["head"], "")
    assert r["branch"] in after["branches"]
    assert cli_total() == 12900


# --- failure + rollback --------------------------------------------------------------
def test_s5_naive_fix_fails_rolls_back_and_records_output(bug_case):
    case_id, ref = bug_case
    before = snapshot()
    out = fix(case_id, ref, [edit("s5_naive_fix")], hypothesis="payments_on compares the UTC date with the IST day")
    r = out["result"]
    assert (r["outcome"], r["failure_stage"], r["rolled_back"], r["pr_open"]) == ("failed", "test", True, False)
    assert "test_explicit_ist_offset_late_evening" in r["test_output"]
    assert r["attempts_remaining"] == 1 and r["escalated"] is False

    attempt = rows("SELECT * FROM fix_attempts WHERE id = ?", r["attempt_id"])[0]
    assert (attempt["status"], attempt["failure_stage"], attempt["rolled_back"]) == ("failed", "test", 1)
    assert "timedelta(hours=5, minutes=30)" in attempt["diff_text"]            # what was tried is kept
    assert_clean_main(before)
    assert_nothing_approvable(case_id)
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "investigating"


def test_s5_recovery_second_attempt_with_revised_hypothesis_passes(bug_case):
    case_id, ref = bug_case
    first = fix(case_id, ref, [edit("s5_naive_fix")], hypothesis="payments_on compares the UTC date with the IST day")
    second = fix(case_id, first["evidence_ref"], [edit("s5_correct_fix")],          # cites the failed attempt
                 hypothesis="timestamps carry different offsets; convert each to IST before taking the date")
    assert second["result"]["outcome"] == "passed" and second["result"]["attempt_no"] == 2


def test_two_failures_escalate_automatically(bug_case):
    case_id, ref = bug_case
    fix(case_id, ref, [edit("s5_naive_fix")], hypothesis="payments_on compares the UTC date with the IST day")
    out = fix(case_id, ref, [edit("s5_naive_fix")], hypothesis="same idea again, still converting naively")
    assert out["result"]["escalated"] is True
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "escalated"
    ticket = rows("SELECT * FROM tickets WHERE case_id = ?", case_id)[0]
    assert "attempts exhausted" in ticket["description"] and "#1 failed/test" in ticket["description"]
    assert_nothing_approvable(case_id)


# --- pre-checks: rejected before anything changes ------------------------------------
def assert_rejected_without_changes(out, case_id, before, message):
    assert out["ok"] is False and message in out["error"], out
    assert rows("SELECT * FROM fix_attempts WHERE case_id = ?", case_id) == []   # no attempt consumed
    assert_clean_main(before)


@pytest.mark.parametrize("edits, message", [
    ([{"path": "../sandbox.db", "old_text": "x", "new_text": "y"}], "outside the sandbox"),
    ([{"path": "/etc/passwd", "old_text": "x", "new_text": "y"}], "absolute"),
    ([{"path": ".git/config", "old_text": "x", "new_text": "y"}], "hidden"),
    ([{"path": "config/calling_rules.json", "old_text": "19:00", "new_text": "23:00"}], "config are protected"),
    ([{"path": "tests/test_payments.py", "old_text": "assert", "new_text": "pass  #"}], "tests and config are protected"),
    ([{"path": "collections_app/missing.py", "old_text": "x", "new_text": "y"}], "does not exist"),
    ([{"path": "collections_app/dashboard.py", "old_text": "not in file", "new_text": "y"}], "found 0"),
    ([{"path": "collections_app/dashboard.py", "old_text": "payments", "new_text": "p"}], "exactly once"),  # ambiguous
    ([{"path": "collections_app/dashboard.py", "old_text": "total", "new_text": "total"}], "identical"),
    ([{"path": "collections_app/dashboard.py", "old_text": "   ", "new_text": "x"}], "must not be empty"),
])
def test_bad_edits_rejected(bug_case, edits, message):
    case_id, ref = bug_case
    before = snapshot()
    assert_rejected_without_changes(fix(case_id, ref, edits), case_id, before, message)


@pytest.mark.parametrize("args_patch, message", [
    ({"edits": [edit("s1_correct_fix")] * 6}, "invalid arguments"),                      # > 5 edits
    ({"edits": [{**edit("s1_correct_fix"), "new_text": "x" * 5001}]}, "invalid arguments"),
    ({"hypothesis": "   short  "}, "hypothesis"),
    ({"evidence_refs": []}, "invalid arguments"),
])
def test_bad_arguments_rejected(bug_case, args_patch, message):
    case_id, ref = bug_case
    before = snapshot()
    args = {"reason": "fix", "hypothesis": "dashboard counts reversed payments", "edits": [edit("s1_correct_fix")],
            "evidence_refs": [ref], **args_patch}
    out = execute_tool(ToolContext(case_id, "t", 1, RIYA), "attempt_fix", args)
    assert_rejected_without_changes(out, case_id, before, message)


def test_requires_bug_classification(client, sandbox):
    case_id = make_case(requester_id=1, status="investigating")
    ref = classify(case_id, category="config")
    before = snapshot()
    assert_rejected_without_changes(fix(case_id, ref, [edit("s1_correct_fix")]), case_id, before, "classified as a bug")


def test_requires_any_classification(client, sandbox):
    case_id = make_case(requester_id=1, status="investigating")
    ref = f"E{make_step(case_id)}"
    before = snapshot()
    assert_rejected_without_changes(fix(case_id, ref, [edit("s1_correct_fix")]), case_id, before, "classified as a bug")


def test_rejects_evidence_from_another_case(bug_case):
    case_id, _ = bug_case
    other_ref = f"E{make_step(make_case(requester_id=2))}"
    before = snapshot()
    assert_rejected_without_changes(fix(case_id, other_ref, [edit("s1_correct_fix")]), case_id, before,
                                     "belongs to another case")


def test_rejects_wrong_status_and_unauthorised_initiator(bug_case):
    case_id, ref = bug_case
    before = snapshot()
    assert_rejected_without_changes(fix(case_id, ref, [edit("s1_correct_fix")], initiator=KIRAN), case_id, before,
                                    "cannot access case")
    with get_conn() as conn:
        conn.execute("UPDATE cases SET status = 'gathering' WHERE id = ?", (case_id,))
    assert_rejected_without_changes(fix(case_id, ref, [edit("s1_correct_fix")]), case_id, before, "not available")


def test_rejects_when_attempt_limit_reached(bug_case):
    case_id, ref = bug_case
    with get_conn() as conn:
        for n in (1, 2):
            conn.execute("INSERT INTO fix_attempts (case_id, attempt_no, hypothesis, evidence_refs, edits_json, branch, "
                         "status, failure_stage) VALUES (?, ?, 'earlier idea here', '[]', '[]', 'b', 'failed', 'test')",
                         (case_id, n))
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert out["ok"] is False and "limit reached" in out["error"]


def test_rejects_while_a_pr_is_open(bug_case):
    case_id, ref = bug_case
    assert fix(case_id, ref, [edit("s1_correct_fix")])["result"]["pr_open"]
    with get_conn() as conn:
        conn.execute("UPDATE cases SET status = 'investigating' WHERE id = ?", (case_id,))
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert out["ok"] is False and "already awaiting review" in out["error"]


def test_rejects_dirty_flag_and_dirty_tree(bug_case, sandbox):
    case_id, ref = bug_case
    (sandbox / "collections_app" / "scratch.py").write_text("x = 1\n")        # untracked file on main
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert out["ok"] is False and "not clean" in out["error"]
    (sandbox / "collections_app" / "scratch.py").unlink()
    with get_conn() as conn:
        conn.execute("UPDATE settings SET value = 'true' WHERE key = 'sandbox_dirty'")
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert out["ok"] is False and "marked dirty" in out["error"]


def test_concurrent_attempt_rejected(bug_case):
    case_id, ref = bug_case
    fix_pipeline.FIX_LOCK.acquire()
    try:
        out = fix(case_id, ref, [edit("s1_correct_fix")])
    finally:
        fix_pipeline.FIX_LOCK.release()
    assert out["ok"] is False and "another fix attempt is running" in out["error"]


# --- partial failures ------------------------------------------------------------------
def fail_git_when(monkeypatch, first_args):
    real = fix_pipeline._git

    def fake(*args):
        if args[: len(first_args)] == first_args:
            from app.safety.runner import RunResult
            return RunResult(returncode=128, stdout="", stderr="simulated git failure", timed_out=False, duration_ms=1)
        return real(*args)
    monkeypatch.setattr(fix_pipeline, "_git", fake)


def run_failing(bug_case, expected_status, expected_stage, edits=None):
    case_id, ref = bug_case
    before = snapshot()
    out = fix(case_id, ref, edits or [edit("s1_correct_fix")])
    r = out["result"]
    assert (r["outcome"], r["failure_stage"], r["rolled_back"]) == (expected_status, expected_stage, True), r
    attempt = rows("SELECT * FROM fix_attempts WHERE id = ?", r["attempt_id"])[0]
    assert (attempt["status"], attempt["failure_stage"], attempt["rolled_back"]) == (expected_status, expected_stage, 1)
    assert_clean_main(before)
    assert_nothing_approvable(case_id)
    return r


def test_branch_creation_failure(bug_case, monkeypatch):
    fail_git_when(monkeypatch, ("checkout", "-q", "-b"))
    r = run_failing(bug_case, "error", "branch")
    assert "simulated git failure" in r["message"]


def test_edit_failure_midway_restores_files(bug_case, monkeypatch, sandbox):
    calls = {"n": 0}
    real_write = fix_pipeline._write_file

    def flaky_write(path, content):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full (simulated)")
        real_write(path, content)
    monkeypatch.setattr(fix_pipeline, "_write_file", flaky_write)
    two_files = [edit("s1_correct_fix"), edit("s5_correct_fix")]
    run_failing(bug_case, "error", "edit", edits=two_files)
    assert "payments = payments_on(day)" in (sandbox / "collections_app" / "dashboard.py").read_text()   # restored


def test_syntax_error_in_fix_is_a_collection_error(bug_case):
    """pytest stops during collection when app code can't be parsed (exit code 2) -> error/test."""
    broken = [{"path": "collections_app/payments.py", "old_text": "def payments_on(day: str) -> list[dict]:",
               "new_text": "def payments_on(day: str) -> list[dict]:\n    return (]"}]
    r = run_failing(bug_case, "error", "test", edits=broken)
    assert "exited with code 2" in r["message"] and "SyntaxError" in r["test_output"]


def fake_pytest(monkeypatch, behaviour):
    """Replace only the pipeline's pytest call; git calls still go to the real runner."""
    from app.safety.runner import RunResult, run_safe as real

    def fake(program, args, timeout=None):
        if program != "pytest":
            return real(program, args, timeout)
        if isinstance(behaviour, Exception):
            raise behaviour
        return RunResult(returncode=behaviour, stdout="INTERNALERROR> simulated crash", stderr="",
                         timed_out=False, duration_ms=1)
    monkeypatch.setattr(fix_pipeline, "run_safe", fake)


@pytest.mark.parametrize("code", [2, 3, 4, 5])        # interrupted / internal error / usage error / no tests
def test_test_runner_crash_exit_codes(bug_case, monkeypatch, code):
    fake_pytest(monkeypatch, code)
    r = run_failing(bug_case, "error", "test")
    assert f"exited with code {code}" in r["message"]


def test_test_runner_cannot_start(bug_case, monkeypatch):
    fake_pytest(monkeypatch, OSError("exec format error (simulated)"))
    r = run_failing(bug_case, "error", "test")
    assert "OSError" in r["message"]


def test_test_timeout(bug_case, monkeypatch):
    monkeypatch.setattr(config, "SANDBOX_TEST_TIMEOUT", 2)
    slow = [{"path": "collections_app/dashboard.py", "old_text": "    payments = payments_on(day)\n",
             "new_text": "    import time; time.sleep(30)\n    payments = payments_on(day)\n"}]
    r = run_failing(bug_case, "error", "test", edits=slow)
    assert "timed out" in r["message"]


def test_commit_failure(bug_case, monkeypatch):
    fail_git_when(monkeypatch, ("commit",))
    run_failing(bug_case, "error", "commit")


def test_rollback_failure_marks_sandbox_dirty_and_escalates(bug_case, monkeypatch):
    case_id, ref = bug_case
    monkeypatch.setattr(fix_pipeline, "rollback", lambda plan: (False, "working tree not clean (simulated)"))
    out = fix(case_id, ref, [edit("s5_naive_fix")], hypothesis="payments_on compares the UTC date with the IST day")
    r = out["result"]
    assert (r["outcome"], r["failure_stage"], r["rolled_back"], r["escalated"]) == ("error", "rollback", False, True)
    assert rows("SELECT value FROM settings WHERE key = 'sandbox_dirty'")[0]["value"] == "true"
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "escalated"
    assert_nothing_approvable(case_id)


def test_db_failure_when_recording_success_removes_the_branch(bug_case, monkeypatch):
    case_id, ref = bug_case
    before = snapshot()

    def broken(conn, plan):
        raise sqlite3.OperationalError("database is locked (simulated)")
    monkeypatch.setattr(fix_pipeline, "_record_success", broken)
    r = fix(case_id, ref, [edit("s1_correct_fix")])["result"]
    assert (r["outcome"], r["failure_stage"], r["pr_open"]) == ("error", "record", False)
    attempt = rows("SELECT * FROM fix_attempts WHERE id = ?", r["attempt_id"])[0]
    assert (attempt["status"], attempt["failure_stage"]) == ("error", "record")
    assert_clean_main(before)                                    # branch deleted, main untouched
    assert_nothing_approvable(case_id)
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "investigating"


def test_db_failure_when_recording_failure_is_recovered_next_time(bug_case, monkeypatch):
    case_id, ref = bug_case
    before = snapshot()

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked (simulated)")
    original = fix_pipeline._record_failure
    monkeypatch.setattr(fix_pipeline, "_record_failure", broken)
    r = fix(case_id, ref, [edit("s5_naive_fix")], hypothesis="payments_on compares the UTC date with the IST day")["result"]
    assert r["rolled_back"] is True and r["notes"]                               # sandbox still restored
    assert rows("SELECT status FROM fix_attempts WHERE id = ?", r["attempt_id"])[0]["status"] == "in_progress"
    assert_clean_main(before)

    # Restore ONLY this function (monkeypatch.undo() would also undo the temp DB/sandbox paths).
    monkeypatch.setattr(fix_pipeline, "_record_failure", original)
    fix(case_id, ref, [edit("s5_correct_fix")], hypothesis="convert each timestamp to IST before taking the date")
    recovered = rows("SELECT status, failure_stage FROM fix_attempts WHERE id = ?", r["attempt_id"])[0]
    assert recovered == {"status": "error", "failure_stage": "interrupted"}
    assert_nothing_approvable_for_attempt(r["attempt_id"])


def assert_nothing_approvable_for_attempt(attempt_id):
    assert rows("SELECT pr_status FROM fix_attempts WHERE id = ?", attempt_id)[0]["pr_status"] == "none"
    assert rows("SELECT * FROM approvals WHERE approval_type = 'pr' AND target_id = ?", attempt_id) == []


def test_crash_leftover_branch_is_cleaned_by_recovery(bug_case):
    """Simulate a process crash mid-attempt: an in_progress row and a checked-out branch with edits."""
    case_id, ref = bug_case
    with get_conn() as conn:
        conn.execute("INSERT INTO fix_attempts (case_id, attempt_no, hypothesis, evidence_refs, edits_json, branch) "
                     "VALUES (?, 1, 'crashed attempt idea', '[]', '[]', ?)", (case_id, f"case-{case_id}-attempt-1"))
    run_safe("git", ["checkout", "-q", "-b", f"case-{case_id}-attempt-1"])
    p = config.sandbox_repo_dir() / "collections_app" / "dashboard.py"
    p.write_text(p.read_text() + "\n# half-written edit\n")
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert out["result"]["outcome"] == "passed" and out["result"]["attempt_no"] == 2
    assert rows("SELECT failure_stage FROM fix_attempts WHERE attempt_no = 1 AND case_id = ?", case_id)[0] == \
        {"failure_stage": "interrupted"}


# --- recovery of interrupted attempts: git failures are not ignored ----------------------
def leave_crashed_attempt(case_id, *, checkout_branch=True, leftovers=True):
    """Simulate a crash mid-attempt: an in_progress row, optionally its branch checked out with edits."""
    branch = f"case-{case_id}-attempt-1"
    with get_conn() as conn:
        attempt_id = conn.execute(
            "INSERT INTO fix_attempts (case_id, attempt_no, hypothesis, evidence_refs, edits_json, branch) "
            "VALUES (?, 1, 'crashed attempt idea', '[]', '[]', ?)", (case_id, branch)).lastrowid
    if checkout_branch:
        run_safe("git", ["checkout", "-q", "-b", branch])
    if leftovers:
        repo = config.sandbox_repo_dir()
        (repo / "collections_app" / "dashboard.py").write_text("# half-written edit\n")
        (repo / "collections_app" / "leftover.py").write_text("x = 1\n")          # untracked file
    return attempt_id


def assert_recovery_failed(out, case_id, attempt_id):
    assert out["ok"] is False and "recovery of an interrupted fix attempt failed" in out["error"], out
    attempt = rows("SELECT status, failure_stage, rolled_back FROM fix_attempts WHERE id = ?", attempt_id)[0]
    assert attempt == {"status": "error", "failure_stage": "interrupted", "rolled_back": 0}
    assert rows("SELECT value FROM settings WHERE key = 'sandbox_dirty'")[0]["value"] == "true"
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "escalated"
    assert "Recovery of interrupted fix attempt" in rows("SELECT description FROM tickets WHERE case_id = ?",
                                                         case_id)[0]["description"]
    assert rows("SELECT COUNT(*) AS n FROM fix_attempts WHERE case_id = ?", case_id)[0]["n"] == 1   # new fix not run
    assert_nothing_approvable(case_id)


@pytest.mark.parametrize("failing_command", [
    ("checkout", "-q", "-f", "main"),
    ("clean", "-fd"),
    ("branch", "-D"),
])
def test_recovery_git_failure_marks_dirty_escalates_and_blocks(bug_case, monkeypatch, failing_command):
    case_id, ref = bug_case
    attempt_id = leave_crashed_attempt(case_id)
    fail_git_when(monkeypatch, failing_command)
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert_recovery_failed(out, case_id, attempt_id)
    assert failing_command[0] in out["error"]

    # Any later fix, on any case, is blocked by the dirty flag (even with git working again).
    monkeypatch.setattr(fix_pipeline, "_git", lambda *a: run_safe("git", list(a)))
    other = make_case(requester_id=1, status="investigating")
    out2 = fix(other, classify(other), [edit("s1_correct_fix")])
    assert out2["ok"] is False and "marked dirty" in out2["error"]


def test_recovery_command_failure_counts_even_if_tree_looks_clean(bug_case, monkeypatch):
    """A failed git command is never ignored, even when the verification would pass."""
    case_id, ref = bug_case
    attempt_id = leave_crashed_attempt(case_id, checkout_branch=False, leftovers=False)
    fail_git_when(monkeypatch, ("clean", "-fd"))
    assert_recovery_failed(fix(case_id, ref, [edit("s1_correct_fix")]), case_id, attempt_id)


def test_recovery_verification_failure_is_detected(bug_case, monkeypatch):
    """git reports success but did nothing: the verification step catches it."""
    from app.safety.runner import RunResult
    case_id, ref = bug_case
    attempt_id = leave_crashed_attempt(case_id)
    real = fix_pipeline._git

    def silently_ineffective(*args):
        if args[:1] in (("checkout",), ("clean",), ("branch",)):
            return RunResult(returncode=0, stdout="", stderr="", timed_out=False, duration_ms=1)
        return real(*args)
    monkeypatch.setattr(fix_pipeline, "_git", silently_ineffective)
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert_recovery_failed(out, case_id, attempt_id)
    assert "not on main" in out["error"] and "still exists" in out["error"]


def test_successful_recovery_is_verified_and_recorded(bug_case):
    case_id, ref = bug_case
    attempt_id = leave_crashed_attempt(case_id)
    out = fix(case_id, ref, [edit("s1_correct_fix")])
    assert out["result"]["outcome"] == "passed"
    assert rows("SELECT status, failure_stage, rolled_back FROM fix_attempts WHERE id = ?", attempt_id)[0] == \
        {"status": "error", "failure_stage": "interrupted", "rolled_back": 1}
    assert rows("SELECT value FROM settings WHERE key = 'sandbox_dirty'")[0]["value"] == "false"
