"""Trace storage and evidence ownership."""
import json
import sqlite3

import pytest

from app.db import get_conn
from app.trace import InvalidEvidence, sanitize, validate_evidence_refs
from tests.helpers import make_case, make_step


def test_evidence_from_own_case_is_accepted(client):
    case_id = make_case()
    step = make_step(case_id)
    with get_conn() as conn:
        assert validate_evidence_refs(conn, case_id, [f"E{step}", step]) == [step]  # 'E12' and 12 both work


def test_evidence_from_another_case_is_rejected(client):
    mine, other = make_case(), make_case(requester_id=2)
    foreign_step = make_step(other)
    with get_conn() as conn, pytest.raises(InvalidEvidence, match="belongs to another case"):
        validate_evidence_refs(conn, mine, [foreign_step])


@pytest.mark.parametrize("kwargs, message", [
    ({"ok": False}, "failed step"),
    ({"is_evidence": False}, "not an evidence step"),
    ({"kind": "llm", "is_evidence": False}, "not an evidence step"),
])
def test_unusable_steps_are_rejected(client, kwargs, message):
    case_id = make_case()
    step = make_step(case_id, **kwargs)
    with get_conn() as conn, pytest.raises(InvalidEvidence, match=message):
        validate_evidence_refs(conn, case_id, [step])


def test_missing_or_malformed_refs_are_rejected(client):
    case_id = make_case()
    with get_conn() as conn:
        with pytest.raises(InvalidEvidence, match="does not exist"):
            validate_evidence_refs(conn, case_id, ["E999"])
        with pytest.raises(InvalidEvidence, match="not an evidence reference"):
            validate_evidence_refs(conn, case_id, ["drop table"])
        with pytest.raises(InvalidEvidence, match="at least one"):
            validate_evidence_refs(conn, case_id, [])
        assert validate_evidence_refs(conn, case_id, [], required=False) == []


def test_structured_result_and_excerpt_are_both_stored(client):
    case_id = make_case()
    step = make_step(case_id)
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM agent_steps WHERE id = ?", (step,)).fetchone()
    assert json.loads(row["result_json"]) == {"rows": [[1]]}
    assert row["result_excerpt"] == "1 row"


def test_sanitize_redacts_secrets_and_bounds_size():
    clean = sanitize({
        "api_key": "abc",
        "note": "token is tok-riya and key sk-ABCDEFGHIJKL",
        "big": "x" * 5000,
        "rows": list(range(500)),
        "deep": {"a": {"b": {"c": {"d": 1}}}},
    })
    assert clean["api_key"] == "[redacted]"
    assert "tok-riya" not in clean["note"] and "sk-ABC" not in clean["note"]
    assert len(clean["big"]) < 2100
    assert len(clean["rows"]) == 51 and "more items" in clean["rows"][-1]
    assert "too deep" in json.dumps(clean["deep"])
    json.dumps(clean)  # always JSON-serialisable


def test_trace_is_append_only(client):
    step = make_step(make_case())
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with get_conn() as conn:
            conn.execute("UPDATE agent_steps SET ok = 0 WHERE id = ?", (step,))
