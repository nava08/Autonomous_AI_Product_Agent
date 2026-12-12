from tests.conftest import auth


def actions(client, case_id=None):
    params = {"case_id": case_id} if case_id else {}
    return [row["action"] for row in client.get("/api/audit", params=params, headers=auth("admin")).json()]


def test_case_creation_and_messages_are_audited(client):
    case_id = client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya")).json()["case"]["id"]
    client.post(f"/api/cases/{case_id}/messages", json={"content": "Since Monday"}, headers=auth("riya"))
    assert actions(client, case_id) == ["message_posted", "case_created"]  # newest first


def test_permission_denials_are_audited(client):
    client.get("/api/audit", headers=auth("riya"))  # requester may not read audit -> 403
    assert "permission_denied" in actions(client)


def test_agent_is_not_faked(client):
    """Until Stage 4 the API must say the agent is not connected, never invent a reply."""
    case_id = client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya")).json()["case"]["id"]
    res = client.post(f"/api/cases/{case_id}/messages", json={"content": "hello"}, headers=auth("riya")).json()
    assert res["agent_reply"] is None
    assert res["agent_status"] == "not_connected"
