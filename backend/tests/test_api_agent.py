"""HTTP API with the agent: input is never lost, failures are visible, retry works, trace is protected."""
from app.agent import loop
from app.llm.base import LLMError
from app.llm.replay import ReplayProvider, call, reply
from tests.conftest import auth


def respond(text="Thanks - which date looks wrong?"):
    # Look first (the 'act before asking' rule), then ask - both in one model response.
    return [call("search_knowledge", {"reason": "look first", "query": "dashboard numbers"}),
            call("respond_to_user", {"reason": "ask", "message": text, "kind": "question"})]


def test_case_creation_works_without_an_llm_and_can_be_retried(client, use_provider):
    res = client.post("/api/cases", json={"message": "Dashboard numbers are wrong"}, headers=auth("riya"))
    assert res.status_code == 201
    body = res.json()
    assert body["agent"]["status"] == "failed" and body["agent"]["error"].startswith("not_configured")
    assert body["case"]["agent_status"] == "failed" and body["messages"][0]["content"] == "Dashboard numbers are wrong"
    case_id = body["case"]["id"]

    use_provider(ReplayProvider([reply(*respond())]))           # the provider comes back
    res = client.post(f"/api/cases/{case_id}/agent/retry", headers=auth("riya"))
    assert res.status_code == 200
    body = res.json()
    assert body["agent"]["status"] == "completed" and body["agent"]["reply"] == "Thanks - which date looks wrong?"
    assert body["case"]["agent_status"] == "idle"
    assert [m["author_type"] for m in body["messages"]] == ["user", "agent"]


def test_provider_outage_mid_conversation_keeps_the_message(client, use_provider):
    use_provider(ReplayProvider([reply(*respond()), LLMError("timeout", "no response")]))
    case_id = client.post("/api/cases", json={"message": "Dashboard numbers are wrong"},
                          headers=auth("riya")).json()["case"]["id"]
    res = client.post(f"/api/cases/{case_id}/messages", json={"content": "2026-12-05"}, headers=auth("riya"))
    assert res.status_code == 201
    body = res.json()
    assert body["agent"]["status"] == "failed" and body["agent"]["error"].startswith("timeout")
    assert body["messages"][-1]["content"] == "2026-12-05" and body["case"]["agent_status"] == "failed"


def test_retry_only_when_needed_and_only_for_allowed_users(client, use_provider):
    use_provider(ReplayProvider([reply(*respond())]))
    case_id = client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya")).json()["case"]["id"]
    res = client.post(f"/api/cases/{case_id}/agent/retry", headers=auth("riya"))
    assert res.status_code == 409 and "nothing to retry" in res.json()["detail"]
    assert client.post(f"/api/cases/{case_id}/agent/retry", headers=auth("kiran")).status_code == 403


def test_busy_case_saves_the_message_and_returns_202(client, use_provider):
    use_provider(ReplayProvider([reply(*respond())]))
    case_id = client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya")).json()["case"]["id"]
    lock = loop._lock_for(case_id)
    lock.acquire()
    try:
        res = client.post(f"/api/cases/{case_id}/messages", json={"content": "any update?"}, headers=auth("riya"))
        assert res.status_code == 202 and res.json()["agent"]["status"] == "busy"
        assert res.json()["messages"][-1]["content"] == "any update?"
        assert res.json()["case"]["agent_status"] == "pending"
        assert client.post(f"/api/cases/{case_id}/agent/retry", headers=auth("riya")).status_code == 409
    finally:
        lock.release()


def test_unexpected_crash_keeps_input_and_marks_failed(client, monkeypatch):
    def boom(case_id, initiator):
        raise RuntimeError("bug in the agent")
    monkeypatch.setattr("app.routes.cases.run_turn", boom)
    res = client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya"))
    assert res.status_code == 201
    assert res.json()["agent"]["status"] == "failed" and "internal error" in res.json()["agent"]["error"]
    assert res.json()["case"]["agent_status"] == "failed"


def test_trace_endpoint_is_role_protected_and_shows_evidence(client, use_provider):
    use_provider(ReplayProvider([reply(call("search_knowledge", {"reason": "rules", "query": "calling window"})),
                                 reply(respond()[1])]))          # already looked this turn: may ask
    case_id = client.post("/api/cases", json={"message": "Calls fail after 7 PM"},
                          headers=auth("riya")).json()["case"]["id"]
    assert client.get(f"/api/cases/{case_id}/trace", headers=auth("riya")).status_code == 403
    steps = client.get(f"/api/cases/{case_id}/trace", headers=auth("arjun")).json()
    kinds = [(s["kind"], s["tool_name"]) for s in steps]
    assert kinds == [("llm", None), ("tool", "search_knowledge"), ("llm", None), ("tool", "respond_to_user")]
    evidence = [s for s in steps if s["evidence_ref"]]
    assert len(evidence) == 1 and evidence[0]["result"]["results"]


def test_pm_input_runs_the_agent_with_pm_access(client, use_provider):
    use_provider(ReplayProvider([reply(*respond()), reply(*respond("Noted, PM input recorded."))]))
    case_id = client.post("/api/cases", json={"message": "We need AI for agent productivity"},
                          headers=auth("riya")).json()["case"]["id"]
    res = client.post(f"/api/cases/{case_id}/messages", json={"content": "Focus on call wrap-up time"},
                      headers=auth("arjun"))
    assert res.status_code == 201 and res.json()["agent"]["reply"] == "Noted, PM input recorded."
