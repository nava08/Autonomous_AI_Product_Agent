from tests.conftest import auth


def actions(client, case_id=None):
    params = {"case_id": case_id} if case_id else {}
    return [row["action"] for row in client.get("/api/audit", params=params, headers=auth("admin")).json()]


def test_case_creation_and_messages_are_audited(client):
    case_id = client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya")).json()["case"]["id"]
    client.post(f"/api/cases/{case_id}/messages", json={"content": "Since Monday"}, headers=auth("riya"))
    logged = actions(client, case_id)                                        # newest first
    assert [a for a in logged if a in ("message_posted", "case_created")] == ["message_posted", "case_created"]
    assert logged.count("agent_turn_failed") == 2          # each agent attempt is audited too (no LLM configured here)


def test_permission_denials_are_audited(client):
    client.get("/api/audit", headers=auth("riya"))  # requester may not read audit -> 403
    assert "permission_denied" in actions(client)


def test_agent_is_not_faked(client):
    """Without a configured LLM the API must report the failure, never invent a reply."""
    case_id = client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya")).json()["case"]["id"]
    res = client.post(f"/api/cases/{case_id}/messages", json={"content": "hello"}, headers=auth("riya")).json()
    assert res["agent"]["reply"] is None
    assert res["agent"]["status"] == "failed" and res["agent"]["error"].startswith("not_configured")
    assert [m["author_type"] for m in res["messages"]] == ["user", "user"]
