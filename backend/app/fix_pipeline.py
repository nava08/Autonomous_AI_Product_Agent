"""attempt_fix: one guarded operation that branches, edits, tests and either opens a PR or rolls back.

Git and SQLite cannot share a transaction, so the pipeline uses:
  0. CHECKS        - everything is validated before the sandbox is touched;
  1. INTENT        - an 'in_progress' attempt row is committed first (crash evidence);
  2. SANDBOX WORK  - branch -> edit -> full test suite -> commit -> back to clean main;
  3a. SUCCESS      - ONE database transaction: attempt passed + PR open + engineer approval
                     + status change + notifications. If it fails, the branch is deleted;
  3b. FAILURE      - rollback, VERIFY the rollback, then record the failure. A failed
                     rollback marks the sandbox dirty and escalates.
The database independently guarantees that only a passed attempt can carry a PR or approval.

SECURITY NOTE: during the test run, agent-written code executes as the backend's OS user,
limited only by the safe runner (allow-list, minimal env, fixed cwd, timeout). This is NOT
OS-level isolation and must not be relied on to contain malicious code.
"""
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

from app import config
from app.audit import log_action
from app.db import get_conn
from app.permissions import AGENT_ACTOR
from app.safety import SandboxError
from app.safety.paths import PathNotAllowed, safe_path
from app.safety.runner import run_safe
from app.tools.base import ToolError
from app.trace import InvalidEvidence, validate_evidence_refs
from app.workflow import InvalidTransition, escalate, notify_role, transition

FIX_LOCK = threading.Lock()          # one sandbox -> one git operation sequence at a time
EDITABLE_ROOT = "collections_app"    # config/ needs humans; tests/ must not be changed by the fix they judge
EDITABLE_SUFFIXES = {".py"}
MAX_EDITS = 5
MAX_EDIT_CHARS = 5000
MAX_FILE_CHARS = 200_000
OUTPUT_TAIL = 3000


class FixRejected(ToolError):
    """A pre-check failed. Nothing was changed and no attempt was recorded."""


class StageFailed(Exception):
    def __init__(self, stage: str, status: str, message: str):
        super().__init__(message)
        self.stage, self.status = stage, status


@dataclass
class Plan:
    case_id: int
    attempt_no: int
    branch: str
    hypothesis: str
    evidence_ids: list[int]
    confidence: float | None
    edits: list[dict]
    new_contents: dict[Path, str]    # file -> full new content (computed before any write)
    base_sha: str
    requester_id: int = 0
    case_title: str = ""
    attempt_id: int = 0
    test_output: str = ""
    diff: str = ""
    notes: list[str] = field(default_factory=list)


# --- git helpers -----------------------------------------------------------------
def _git(*args: str):
    return run_safe("git", list(args))


def _git_ok(stage: str, *args: str) -> str:
    run = _git(*args)
    if run.returncode != 0 or run.timed_out:
        raise StageFailed(stage, "error", f"git {args[0]} failed: {(run.stderr or run.stdout).strip()[:300]}")
    return run.stdout


def _branch_exists(name: str) -> bool:
    return _git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}").returncode == 0


def _write_file(path: Path, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)


# --- public entry point ------------------------------------------------------------
def attempt_fix(case_id: int, hypothesis: str, edits: list[dict], evidence_refs: list) -> dict:
    if not FIX_LOCK.acquire(blocking=False):
        raise FixRejected("another fix attempt is running; try again shortly")
    try:
        plan = _precheck(case_id, hypothesis, edits, evidence_refs)
        return _run(plan)
    finally:
        FIX_LOCK.release()


# --- 0. checks (nothing in the sandbox is modified here) -------------------------
def _precheck(case_id, hypothesis, edits, evidence_refs) -> Plan:
    if not hypothesis or len(hypothesis.strip()) < 10:
        raise FixRejected("a root-cause hypothesis (at least 10 characters) is required")
    with get_conn() as conn:                     # own transaction: committed even if we reject below
        recovery_problems = _recover_interrupted(conn)
    if recovery_problems:
        raise FixRejected("recovery of an interrupted fix attempt failed; the sandbox is marked dirty and "
                          f"an admin must reset it ({recovery_problems})")
    with get_conn() as conn:
        case = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
        if case is None:
            raise FixRejected(f"case {case_id} does not exist")
        if case["status"] != "investigating":
            raise FixRejected(f"fixes are only allowed while investigating (case is '{case['status']}')")
        latest = conn.execute(
            "SELECT category, confidence FROM classifications WHERE case_id = ? AND status = 'accepted' "
            "ORDER BY id DESC LIMIT 1", (case_id,)).fetchone()
        if latest is None or latest["category"] != "bug":
            raise FixRejected("the case must be classified as a bug (with evidence) before a fix")
        if conn.execute("SELECT 1 FROM classifications WHERE case_id = ? AND status = 'proposed'", (case_id,)).fetchone():
            raise FixRejected("a reclassification is awaiting PM approval; no fixes until it is decided")
        try:
            evidence_ids = validate_evidence_refs(conn, case_id, evidence_refs)
        except InvalidEvidence as exc:
            raise FixRejected(f"invalid evidence: {exc}") from None
        used = conn.execute("SELECT COUNT(*) FROM fix_attempts WHERE case_id = ?", (case_id,)).fetchone()[0]
        if used >= config.MAX_FIX_ATTEMPTS:
            raise FixRejected("fix attempt limit reached; escalate to an engineer")
        if conn.execute("SELECT 1 FROM fix_attempts WHERE case_id = ? AND pr_status = 'open'", (case_id,)).fetchone():
            raise FixRejected("a pull request for this case is already awaiting review")
        dirty = conn.execute("SELECT value FROM settings WHERE key = 'sandbox_dirty'").fetchone()
        if dirty and dirty["value"] == "true":
            raise FixRejected("the sandbox is marked dirty after a failed rollback; an admin must reset it")

    new_contents = _plan_edits(edits)
    base_sha = _check_clean_main()
    attempt_no = used + 1
    return Plan(case_id=case_id, attempt_no=attempt_no, branch=f"case-{case_id}-attempt-{attempt_no}",
                hypothesis=hypothesis.strip(), evidence_ids=evidence_ids, confidence=latest["confidence"],
                edits=edits, new_contents=new_contents, base_sha=base_sha,
                requester_id=case["requester_id"], case_title=case["title"])


def _plan_edits(edits: list[dict]) -> dict[Path, str]:
    """Validate every edit and compute the final file contents IN MEMORY."""
    if not edits or len(edits) > MAX_EDITS:
        raise FixRejected(f"between 1 and {MAX_EDITS} edits are required")
    contents: dict[Path, str] = {}
    for i, edit in enumerate(edits, start=1):
        path, old, new = edit.get("path", ""), edit.get("old_text", ""), edit.get("new_text", "")
        if not old.strip():
            raise FixRejected(f"edit {i}: old_text must not be empty")
        if old == new:
            raise FixRejected(f"edit {i}: old_text and new_text are identical")
        if len(old) > MAX_EDIT_CHARS or len(new) > MAX_EDIT_CHARS:
            raise FixRejected(f"edit {i}: text longer than {MAX_EDIT_CHARS} characters")
        try:
            real = safe_path(path)
        except PathNotAllowed as exc:
            raise FixRejected(f"edit {i}: {exc}") from None
        rel = real.relative_to(config.sandbox_repo_dir())
        if rel.parts[0] != EDITABLE_ROOT or real.suffix not in EDITABLE_SUFFIXES:
            raise FixRejected(f"edit {i}: only {EDITABLE_ROOT}/*.py may be changed by a fix "
                              "(tests and config are protected; config changes need a human)")
        if not real.is_file():
            raise FixRejected(f"edit {i}: '{path}' does not exist")
        current = contents.get(real) or real.read_text(encoding="utf-8")
        count = current.count(old)
        if count != 1:
            hint = (" - copy old_text verbatim from read_file (exact spaces, no line numbers)" if count == 0
                    else " - include more surrounding text so it is unique")
            raise FixRejected(f"edit {i}: old_text must match exactly once in {rel} (found {count}){hint}")
        updated = current.replace(old, new)
        if len(updated) > MAX_FILE_CHARS:
            raise FixRejected(f"edit {i}: resulting file is too large")
        contents[real] = updated
    return contents


def _check_clean_main() -> str:
    head = _git("rev-parse", "--abbrev-ref", "HEAD")
    status = _git("status", "--porcelain")
    if head.returncode != 0 or head.stdout.strip() != "main":
        raise FixRejected("sandbox is not on the main branch; an admin must reset it")
    if status.returncode != 0 or status.stdout.strip():
        raise FixRejected("sandbox working tree is not clean; an admin must reset it")
    return _git("rev-parse", "HEAD").stdout.strip()


def _recover_interrupted(conn) -> str:
    """Close attempts left 'in_progress' by an earlier crash. Safe because FIX_LOCK guarantees
    no attempt is running now.

    Every git step is checked, and the result is VERIFIED (on main, clean tree, branch gone).
    Success: attempt -> error/interrupted, rolled_back = 1.
    Failure: attempt -> error/interrupted, rolled_back = 0; sandbox_dirty = true; that case is
    escalated; the problems are returned so the caller rejects the new fix.
    Returns '' when everything is recovered (or nothing needed recovery).
    """
    all_problems = []
    for row in conn.execute("SELECT id, case_id, branch FROM fix_attempts WHERE status = 'in_progress'").fetchall():
        problems = _restore_clean_main(row["branch"])
        conn.execute("UPDATE fix_attempts SET status = 'error', failure_stage = 'interrupted', rolled_back = ?, "
                     "updated_at = datetime('now') WHERE id = ?", (int(not problems), row["id"]))
        if not problems:
            log_action(conn, "system", "fix_attempt_recovered", {"attempt_id": row["id"]}, row["case_id"])
            continue
        detail = "; ".join(problems)
        all_problems.append(f"attempt {row['id']}: {detail}")
        conn.execute("UPDATE settings SET value = 'true' WHERE key = 'sandbox_dirty'")
        log_action(conn, "system", "fix_attempt_recovery_failed", {"attempt_id": row["id"], "problems": detail},
                   row["case_id"])
        try:
            escalate(conn, row["case_id"], f"Recovery of interrupted fix attempt {row['id']} failed: {detail}", "system")
        except InvalidTransition as exc:       # e.g. the case was already closed; the dirty flag still blocks fixes
            log_action(conn, "system", "escalation_skipped", {"reason": str(exc)}, row["case_id"])
    return " | ".join(all_problems)


def _restore_clean_main(branch: str) -> list[str]:
    """Return the sandbox to a clean main without the given branch. Returns a list of problems."""
    problems = []

    def step(*args):
        try:
            run = _git(*args)
        except SandboxError as exc:
            problems.append(f"git {args[0]}: {exc}")
            return
        if run.timed_out:
            problems.append(f"git {' '.join(args[:2])} timed out")
        elif run.returncode != 0:
            problems.append(f"git {' '.join(args[:2])} failed: {(run.stderr or run.stdout).strip()[:200]}")

    step("checkout", "-q", "-f", "main")
    step("clean", "-fd")
    try:
        if _branch_exists(branch):
            step("branch", "-D", branch)
        # verification, independent of the step results above
        if _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main":
            problems.append("not on main")
        if _git("status", "--porcelain").stdout.strip():
            problems.append("working tree not clean")
        if _branch_exists(branch):
            problems.append(f"branch {branch} still exists")
    except SandboxError as exc:
        problems.append(f"verification failed: {exc}")
    return problems


# --- 1-3. run ---------------------------------------------------------------------
def _run(plan: Plan) -> dict:
    with get_conn() as conn:                                   # 1. durable intent
        plan.attempt_id = conn.execute(
            """INSERT INTO fix_attempts (case_id, attempt_no, hypothesis, evidence_refs, confidence, edits_json, branch)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (plan.case_id, plan.attempt_no, plan.hypothesis, json.dumps(plan.evidence_ids), plan.confidence,
             json.dumps(plan.edits), plan.branch)).lastrowid
        log_action(conn, AGENT_ACTOR, "fix_attempt_started",
                   {"attempt_id": plan.attempt_id, "branch": plan.branch}, plan.case_id)

    stage = "branch"
    try:                                                       # 2. sandbox work
        _git_ok("branch", "checkout", "-q", "-b", plan.branch)
        stage = "edit"
        for path, content in plan.new_contents.items():
            _write_file(path, content)
        plan.diff = _git("diff").stdout
        stage = "test"
        run = run_safe("pytest", [], timeout=config.SANDBOX_TEST_TIMEOUT)
        plan.test_output = (run.stdout + run.stderr)[-OUTPUT_TAIL:]
        if run.timed_out:
            raise StageFailed("test", "error", f"test run timed out after {config.SANDBOX_TEST_TIMEOUT}s")
        if run.returncode == 1:
            raise StageFailed("test", "failed", "tests failed")
        if run.returncode != 0:
            raise StageFailed("test", "error", f"test runner exited with code {run.returncode} (crash or collection error)")
        stage = "commit"
        paths = [str(p.relative_to(config.sandbox_repo_dir())) for p in plan.new_contents]
        _git_ok("commit", "add", "--", *paths)
        _git_ok("commit", "commit", "-q", "-m", f"case {plan.case_id} attempt {plan.attempt_no}: {plan.hypothesis[:60]}")
        plan.diff = _git("diff", plan.base_sha, plan.branch).stdout
        _git_ok("commit", "checkout", "-q", "main")
        _git_ok("commit", "clean", "-fd")
    except StageFailed as exc:
        return _handle_failure(plan, exc.stage, exc.status, str(exc))
    except (SandboxError, OSError) as exc:
        return _handle_failure(plan, stage, "error", f"{type(exc).__name__}: {exc}")

    try:                                                       # 3a. success, one transaction
        with get_conn() as conn:
            approval_id = _record_success(conn, plan)
    except Exception as exc:
        deleted = _delete_branch_after_success(plan.branch)
        try:
            with get_conn() as conn:
                conn.execute("UPDATE fix_attempts SET status = 'error', failure_stage = 'record', rolled_back = ?, "
                             "test_output = ?, diff_text = ?, updated_at = datetime('now') WHERE id = ?",
                             (int(deleted), plan.test_output, plan.diff, plan.attempt_id))
                log_action(conn, AGENT_ACTOR, "fix_attempt_record_failed",
                           {"attempt_id": plan.attempt_id, "error": type(exc).__name__}, plan.case_id)
        except Exception:
            pass   # row stays in_progress; _recover_interrupted() closes it next time
        return _result(plan, "error", "record", rolled_back=deleted,
                       message="tests passed but the result could not be recorded; branch removed, no PR created")
    return _result(plan, "passed", None, rolled_back=False, approval_id=approval_id,
                   message="all sandbox tests passed; PR opened and engineer approval requested")


def _record_success(conn, plan: Plan) -> int:
    conn.execute("""UPDATE fix_attempts SET status = 'passed', pr_status = 'open', pr_summary = ?, test_output = ?,
                    diff_text = ?, updated_at = datetime('now') WHERE id = ?""",
                 (f"Fix for case {plan.case_id}: {plan.hypothesis[:200]}", plan.test_output, plan.diff, plan.attempt_id))
    approval_id = conn.execute(
        "INSERT INTO approvals (case_id, approval_type, target_id, approver_role) VALUES (?, 'pr', ?, 'engineer')",
        (plan.case_id, plan.attempt_id)).lastrowid
    transition(conn, plan.case_id, "awaiting_approval", f"fix attempt {plan.attempt_no} passed; PR awaiting review",
               AGENT_ACTOR)
    notify_role(conn, "engineer", plan.case_id, f"PR for case {plan.case_id} (branch {plan.branch}) awaits your review.")
    log_action(conn, AGENT_ACTOR, "pr_opened",
               {"attempt_id": plan.attempt_id, "approval_id": approval_id, "branch": plan.branch}, plan.case_id)
    return approval_id


def _delete_branch_after_success(branch: str) -> bool:
    _git("checkout", "-q", "-f", "main")
    if _branch_exists(branch):
        _git("branch", "-D", branch)
    return not _branch_exists(branch)


# --- 3b. failure -----------------------------------------------------------------
def rollback(plan: Plan) -> tuple[bool, str]:
    """Restore main at the starting commit, clean, with the attempt branch deleted. Then VERIFY."""
    _git("checkout", "-q", "-f", "main")
    _git("reset", "-q", "--hard", plan.base_sha)
    _git("clean", "-fd")
    if _branch_exists(plan.branch):
        _git("branch", "-D", plan.branch)
    problems = []
    if _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main":
        problems.append("not on main")
    if _git("rev-parse", "HEAD").stdout.strip() != plan.base_sha:
        problems.append("main moved")
    if _git("status", "--porcelain").stdout.strip():
        problems.append("working tree not clean")
    if _branch_exists(plan.branch):
        problems.append("branch still exists")
    return (not problems, "; ".join(problems))


def _handle_failure(plan: Plan, stage: str, status: str, message: str) -> dict:
    rolled_back, problems = rollback(plan)
    if not rolled_back:
        status, stage = "error", "rollback"
        message = f"{message}; ROLLBACK FAILED: {problems}"
    escalated = False
    try:
        with get_conn() as conn:
            escalated = _record_failure(conn, plan, stage, status, message, rolled_back)
    except Exception:
        plan.notes.append("failure could not be recorded; it will be marked 'interrupted' on the next attempt")
    return _result(plan, status, stage, rolled_back=rolled_back, escalated=escalated, message=message)


def _record_failure(conn, plan: Plan, stage, status, message, rolled_back) -> bool:
    conn.execute("""UPDATE fix_attempts SET status = ?, failure_stage = ?, rolled_back = ?, test_output = ?,
                    diff_text = ?, updated_at = datetime('now') WHERE id = ?""",
                 (status, stage, int(rolled_back), plan.test_output or message, plan.diff, plan.attempt_id))
    log_action(conn, AGENT_ACTOR, "fix_attempt_failed",
               {"attempt_id": plan.attempt_id, "stage": stage, "status": status, "message": message[:300]}, plan.case_id)
    if not rolled_back:
        conn.execute("UPDATE settings SET value = 'true' WHERE key = 'sandbox_dirty'")
        escalate(conn, plan.case_id, f"Sandbox rollback failed during fix attempt {plan.attempt_no}: {message}", "system")
        return True
    if plan.attempt_no >= config.MAX_FIX_ATTEMPTS:
        attempts = conn.execute("SELECT attempt_no, hypothesis, status, failure_stage FROM fix_attempts "
                                "WHERE case_id = ? ORDER BY attempt_no", (plan.case_id,)).fetchall()
        summary = "Automatic fix attempts exhausted. " + " | ".join(
            f"#{a['attempt_no']} {a['status']}/{a['failure_stage']}: {a['hypothesis'][:120]}" for a in attempts)
        escalate(conn, plan.case_id, summary, "system")
        return True
    return False


def _result(plan: Plan, outcome, stage, *, rolled_back, approval_id=None, escalated=False, message="") -> dict:
    return {
        "attempt_id": plan.attempt_id, "attempt_no": plan.attempt_no, "branch": plan.branch,
        "outcome": outcome, "failure_stage": stage, "rolled_back": rolled_back,
        "pr_open": outcome == "passed", "approval_id": approval_id, "escalated": escalated,
        "attempts_remaining": max(0, config.MAX_FIX_ATTEMPTS - plan.attempt_no),
        "message": message, "test_output": plan.test_output, "diff": plan.diff, "notes": plan.notes,
    }
