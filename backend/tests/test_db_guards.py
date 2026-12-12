"""Database-level guarantees for failed fixes and agreed requirements.

The git side of a failed fix (deleting the branch, restoring the working tree) is
sandbox code built in Stage 3 and will get its own tests there. Here we prove the
part that must hold no matter what that code does: a failed attempt can NEVER
become an approvable PR.
"""
import sqlite3

import pytest

from app.db import get_conn
from tests.helpers import make_attempt, make_case


def test_failed_attempt_cannot_get_a_pr(client):
    attempt = make_attempt(make_case(), status="failed")
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        with get_conn() as conn:
            conn.execute("UPDATE fix_attempts SET pr_status = 'open' WHERE id = ?", (attempt,))


def test_failed_attempt_cannot_be_flipped_to_passed(client):
    attempt = make_attempt(make_case(), status="failed")
    with pytest.raises(sqlite3.IntegrityError, match="final"):
        with get_conn() as conn:
            conn.execute("UPDATE fix_attempts SET status = 'passed' WHERE id = ?", (attempt,))


@pytest.mark.parametrize("status", ["failed", "error", "in_progress"])
def test_pr_approval_rejected_for_unfinished_or_failed_attempts(client, status):
    case_id = make_case()
    attempt = make_attempt(case_id, status=status)
    with pytest.raises(sqlite3.IntegrityError, match="passed fix attempt"):
        with get_conn() as conn:
            conn.execute("INSERT INTO approvals (case_id, approval_type, target_id, approver_role) "
                         "VALUES (?, 'pr', ?, 'engineer')", (case_id, attempt))


def test_failure_mid_pipeline_leaves_no_pr_and_no_approval(client):
    """Simulates Stage 3's rollback path at the DB level: the attempt is recorded as
    failed at the test stage inside one transaction that then raises; nothing approvable remains."""
    case_id = make_case()
    attempt = make_attempt(case_id)
    with pytest.raises(RuntimeError):
        with get_conn() as conn:
            conn.execute("UPDATE fix_attempts SET status = 'passed', pr_status = 'open' WHERE id = ?", (attempt,))
            raise RuntimeError("test runner crashed before commit")
    with get_conn() as conn:  # the half-done 'passed + open PR' was rolled back
        row = conn.execute("SELECT status, pr_status FROM fix_attempts WHERE id = ?", (attempt,)).fetchone()
        assert (row["status"], row["pr_status"]) == ("in_progress", "none")
        conn.execute("UPDATE fix_attempts SET status = 'failed', failure_stage = 'test', rolled_back = 1 "
                     "WHERE id = ?", (attempt,))
    with pytest.raises(sqlite3.IntegrityError):
        with get_conn() as conn:
            conn.execute("INSERT INTO approvals (case_id, approval_type, target_id, approver_role) "
                         "VALUES (?, 'pr', ?, 'engineer')", (case_id, attempt))


def test_passed_attempt_with_open_pr_can_be_approved_on_its_own_case_only(client):
    case_id, other_case = make_case(), make_case()
    attempt = make_attempt(case_id, status="passed")
    with get_conn() as conn:
        conn.execute("UPDATE fix_attempts SET pr_status = 'open' WHERE id = ?", (attempt,))
        conn.execute("INSERT INTO approvals (case_id, approval_type, target_id, approver_role) "
                     "VALUES (?, 'pr', ?, 'engineer')", (case_id, attempt))  # allowed
    with pytest.raises(sqlite3.IntegrityError):
        with get_conn() as conn:
            conn.execute("INSERT INTO approvals (case_id, approval_type, target_id, approver_role) "
                         "VALUES (?, 'pr', ?, 'engineer')", (other_case, attempt))


def test_fix_attempt_requires_a_hypothesis(client):
    case_id = make_case()
    with pytest.raises(sqlite3.IntegrityError):
        with get_conn() as conn:
            conn.execute("INSERT INTO fix_attempts (case_id, attempt_no, hypothesis, evidence_refs, edits_json, branch) "
                         "VALUES (?, 1, '   ', '[1]', '[]', 'b')", (case_id,))


def test_agreed_requirement_text_is_locked(client):
    case_id = make_case()
    with get_conn() as conn:
        prd = conn.execute("INSERT INTO prds (case_id) VALUES (?)", (case_id,)).lastrowid
        item = conn.execute("INSERT INTO requirement_items (prd_id, item_key, text, status, agreed_by) "
                            "VALUES (?, 'R1', 'Format: CSV', 'agreed', 3)", (prd,)).lastrowid
    with pytest.raises(sqlite3.IntegrityError, match="locked"):
        with get_conn() as conn:
            conn.execute("UPDATE requirement_items SET text = 'Format: PDF' WHERE id = ?", (item,))
    with pytest.raises(sqlite3.IntegrityError):  # a conflict must point at what it contradicts
        with get_conn() as conn:
            conn.execute("INSERT INTO requirement_items (prd_id, item_key, text, status) "
                         "VALUES (?, 'R1', 'PDF', 'conflicted')", (prd,))
