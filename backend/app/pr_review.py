"""Human review of agent PRs. Deliberately NOT a tool: the agent cannot call this.

The reviewer is loaded from the users table by id, so it must be a real person whose
role may decide approvals AND matches the approval's approver_role (admins may also decide).
"""
from app.audit import log_action, user_actor
from app.db import get_conn
from app.fix_pipeline import FIX_LOCK
from app.permissions import has_permission
from app.safety.runner import run_safe
from app.workflow import notify_user, transition


class ReviewError(Exception):
    pass


def _git(*args):
    return run_safe("git", list(args))


def review_pr(approval_id: int, reviewer_id: int, decision: str, comment: str = "") -> dict:
    if decision not in ("approve", "reject"):
        raise ReviewError("decision must be 'approve' or 'reject'")
    if not FIX_LOCK.acquire(timeout=30):
        raise ReviewError("sandbox busy; try again")
    try:
        with get_conn() as conn:
            reviewer = conn.execute("SELECT * FROM users WHERE id = ?", (reviewer_id,)).fetchone()
            approval = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            if reviewer is None:
                raise ReviewError("only a registered human user can review")
            if approval is None or approval["approval_type"] != "pr":
                raise ReviewError("PR approval not found")
            if approval["status"] != "pending":
                raise ReviewError("this approval has already been decided")
            if not has_permission(reviewer["role"], "approval.decide") or \
                    reviewer["role"] not in (approval["approver_role"], "admin"):
                raise ReviewError(f"role '{reviewer['role']}' cannot decide {approval['approver_role']} approvals")
            attempt = conn.execute("SELECT * FROM fix_attempts WHERE id = ?", (approval["target_id"],)).fetchone()
            if attempt is None or attempt["status"] != "passed" or attempt["pr_status"] != "open":
                raise ReviewError("PR is not open")
            case = conn.execute("SELECT * FROM cases WHERE id = ?", (approval["case_id"],)).fetchone()

        if decision == "approve":
            return _approve(dict(approval), dict(attempt), dict(case), dict(reviewer), comment)
        return _reject(dict(approval), dict(attempt), dict(reviewer), comment)
    finally:
        FIX_LOCK.release()


def _approve(approval, attempt, case, reviewer, comment) -> dict:
    if _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main" or _git("status", "--porcelain").stdout.strip():
        raise ReviewError("sandbox is not on a clean main branch; reset it before merging")
    before = _git("rev-parse", "HEAD").stdout.strip()
    merge = _git("merge", "--no-ff", "-q", "-m",
                 f"Merge {attempt['branch']} (approved by {reviewer['username']})", attempt["branch"])
    if merge.returncode != 0:
        _git("merge", "--abort")
        raise ReviewError(f"merge failed, nothing changed: {(merge.stderr or merge.stdout).strip()[:300]}")
    try:
        with get_conn() as conn:
            conn.execute("UPDATE approvals SET status = 'approved', decided_by = ?, comment = ?, "
                         "decided_at = datetime('now') WHERE id = ?", (reviewer["id"], comment, approval["id"]))
            conn.execute("UPDATE fix_attempts SET pr_status = 'merged', reviewed_by = ?, updated_at = datetime('now') "
                         "WHERE id = ?", (reviewer["id"], attempt["id"]))
            transition(conn, case["id"], "awaiting_validation", "PR approved and merged", user_actor(reviewer))
            notify_user(conn, case["requester_id"], case["id"],
                        "A fix has been merged. Please check whether the problem is solved.")
            log_action(conn, user_actor(reviewer), "pr_merged",
                       {"attempt_id": attempt["id"], "branch": attempt["branch"]}, case["id"])
    except Exception:
        _git("reset", "-q", "--hard", before)      # undo the merge: git and DB stay consistent
        raise
    _git("branch", "-d", attempt["branch"])
    return {"status": "merged", "branch": attempt["branch"]}


def _reject(approval, attempt, reviewer, comment) -> dict:
    """Delete the PR branch FIRST (checked and verified), then record the rejection in one transaction.
    - Branch deletion fails -> ReviewError; nothing recorded; the PR stays open and consistent.
    - Recording fails      -> the branch is recreated at its old commit; the PR stays open.
    So the database never shows a rejected PR whose branch still exists (or the reverse)."""
    branch = attempt["branch"]
    sha = _git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").stdout.strip()
    if not sha:
        raise ReviewError(f"PR branch {branch} is missing; the sandbox is inconsistent and needs an admin reset")
    delete = _git("branch", "-D", branch)
    still_there = _git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0
    if delete.returncode != 0 or delete.timed_out or still_there:
        raise ReviewError(f"could not delete PR branch {branch}; rejection NOT recorded and the PR remains open "
                          f"({(delete.stderr or delete.stdout).strip()[:200]})")
    try:
        with get_conn() as conn:
            conn.execute("UPDATE approvals SET status = 'rejected', decided_by = ?, comment = ?, "
                         "decided_at = datetime('now') WHERE id = ?", (reviewer["id"], comment, approval["id"]))
            conn.execute("UPDATE fix_attempts SET pr_status = 'rejected', reviewed_by = ?, "
                         "updated_at = datetime('now') WHERE id = ?", (reviewer["id"], attempt["id"]))
            transition(conn, approval["case_id"], "investigating", f"PR rejected: {comment or 'no comment'}",
                       user_actor(reviewer))
            log_action(conn, user_actor(reviewer), "pr_rejected", {"attempt_id": attempt["id"]}, approval["case_id"])
    except Exception:
        _git("branch", branch, sha)               # restore the branch so the still-open PR has its code
        raise
    return {"status": "rejected", "branch": branch}
