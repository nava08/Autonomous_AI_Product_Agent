"""Human PR review: separate from the agent, role-checked, consistent between git and the DB."""
import json
import sqlite3

import pytest

from app import pr_review
from app.db import get_conn
from app.permissions import AGENT_PERMISSIONS
from app.pr_review import ReviewError, review_pr
from app.safety.runner import run_safe
from app.tools.registry import TOOLS
from tests.test_fix_pipeline import bug_case, cli_total, edit, fix, git, rows  # noqa: F401  (fixture reuse)

DEV, ARJUN, RIYA, ADMIN = 5, 3, 1, 6


@pytest.fixture
def open_pr(bug_case):
    case_id, ref = bug_case
    r = fix(case_id, ref, [edit("s1_correct_fix")])["result"]
    assert r["pr_open"]
    return case_id, r["approval_id"], r["branch"]


def test_engineer_approval_merges_into_main(open_pr):
    case_id, approval_id, branch = open_pr
    before = git("rev-parse", "HEAD")
    assert review_pr(approval_id, DEV, "approve", "looks right")["status"] == "merged"
    assert git("rev-parse", "HEAD") != before and git("status", "--porcelain") == ""
    assert branch not in git("branch", "--list")
    assert cli_total() == 10200                                         # fix is live on main
    approval = rows("SELECT * FROM approvals WHERE id = ?", approval_id)[0]
    assert (approval["status"], approval["decided_by"]) == ("approved", DEV)
    assert rows("SELECT pr_status, reviewed_by FROM fix_attempts WHERE case_id = ?", case_id)[0] == \
        {"pr_status": "merged", "reviewed_by": DEV}
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "awaiting_validation"
    assert rows("SELECT COUNT(*) AS n FROM notifications WHERE to_user_id = ? AND case_id = ?", RIYA, case_id)[0]["n"] == 1


def test_engineer_rejection_closes_pr_and_returns_to_investigating(open_pr):
    case_id, approval_id, branch = open_pr
    before = git("rev-parse", "HEAD")
    assert review_pr(approval_id, DEV, "reject", "edge cases missing")["status"] == "rejected"
    assert git("rev-parse", "HEAD") == before and branch not in git("branch", "--list")
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "investigating"
    assert cli_total() == 12900


@pytest.mark.parametrize("reviewer, message", [
    (RIYA, "cannot decide"),        # requester
    (ARJUN, "cannot decide"),       # PM may decide approvals, but not engineer approvals
    (999, "registered human"),      # not a user (e.g. the agent)
])
def test_only_engineers_or_admins_can_review(open_pr, reviewer, message):
    case_id, approval_id, _ = open_pr
    with pytest.raises(ReviewError, match=message):
        review_pr(approval_id, reviewer, "approve")
    assert rows("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] == "pending"


def test_admin_can_review_and_double_decision_is_refused(open_pr):
    _, approval_id, _ = open_pr
    review_pr(approval_id, ADMIN, "approve")
    with pytest.raises(ReviewError, match="already been decided"):
        review_pr(approval_id, DEV, "approve")


def test_db_failure_after_merge_undoes_the_merge(open_pr, monkeypatch):
    case_id, approval_id, _ = open_pr
    before = git("rev-parse", "HEAD")

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked (simulated)")
    monkeypatch.setattr(pr_review, "notify_user", broken)
    with pytest.raises(sqlite3.OperationalError):
        review_pr(approval_id, DEV, "approve")
    assert git("rev-parse", "HEAD") == before and cli_total() == 12900       # merge undone
    assert rows("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] == "pending"


def test_agent_has_no_way_to_approve_or_merge():
    assert not {"approve", "merge", "review_pr", "approve_pr", "merge_pr"} & set(TOOLS)
    assert "approval.decide" not in AGENT_PERMISSIONS


def test_rejection_with_branch_deletion_failure_records_nothing(open_pr, monkeypatch):
    from app.safety.runner import RunResult
    case_id, approval_id, branch = open_pr
    real = pr_review._git

    def fail_delete(*args):
        if args[:2] == ("branch", "-D"):
            return RunResult(returncode=1, stdout="", stderr="cannot lock ref (simulated)", timed_out=False, duration_ms=1)
        return real(*args)
    monkeypatch.setattr(pr_review, "_git", fail_delete)
    with pytest.raises(ReviewError, match="could not delete PR branch.*NOT recorded"):
        review_pr(approval_id, DEV, "reject", "wrong approach")
    # Database and git still agree: PR open, branch present, approval pending.
    assert rows("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] == "pending"
    assert rows("SELECT pr_status FROM fix_attempts WHERE case_id = ?", case_id)[0]["pr_status"] == "open"
    assert rows("SELECT status FROM cases WHERE id = ?", case_id)[0]["status"] == "awaiting_approval"
    assert branch in git("branch", "--list")
    assert "pr_rejected" not in [r["action"] for r in rows("SELECT action FROM audit_log WHERE case_id = ?", case_id)]


def test_rejection_db_failure_restores_the_branch(open_pr, monkeypatch):
    case_id, approval_id, branch = open_pr
    sha = git("rev-parse", branch)

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked (simulated)")
    monkeypatch.setattr(pr_review, "transition", broken)
    with pytest.raises(sqlite3.OperationalError):
        review_pr(approval_id, DEV, "reject")
    assert git("rev-parse", branch) == sha                                   # recreated at the same commit
    assert rows("SELECT pr_status FROM fix_attempts WHERE case_id = ?", case_id)[0]["pr_status"] == "open"
    assert rows("SELECT status FROM approvals WHERE id = ?", approval_id)[0]["status"] == "pending"
