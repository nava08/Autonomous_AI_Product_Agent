"""Small helpers that insert rows directly, so guards can be tested without later-stage code."""
from app.db import get_conn
from app.trace import record_step


def make_case(requester_id: int = 1, status: str = "gathering") -> int:
    with get_conn() as conn:
        return conn.execute(
            "INSERT INTO cases (requester_id, title, status) VALUES (?, 'test case', ?)", (requester_id, status)
        ).lastrowid


def make_step(case_id: int, *, is_evidence: bool = True, ok: bool = True, kind: str = "tool") -> int:
    with get_conn() as conn:
        return record_step(conn, case_id=case_id, turn_id="t1", step_no=1, kind=kind,
                           tool_name="query_sandbox_db" if kind == "tool" else None,
                           args={"sql": "SELECT 1"}, result={"rows": [[1]]}, excerpt="1 row",
                           is_evidence=is_evidence, ok=ok, error=None if ok else "boom")


def make_attempt(case_id: int, *, status: str = "in_progress", attempt_no: int = 1) -> int:
    with get_conn() as conn:
        return conn.execute(
            """INSERT INTO fix_attempts (case_id, attempt_no, hypothesis, evidence_refs, edits_json, branch, status)
               VALUES (?, ?, 'reversed payments are counted', '[1]', '[]', ?, ?)""",
            (case_id, attempt_no, f"case-{case_id}-attempt-{attempt_no}", status),
        ).lastrowid
