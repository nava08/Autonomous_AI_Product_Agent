"""Backend RBAC: the server must enforce permissions no matter what the UI shows."""
import pytest

from tests.conftest import auth


def new_case(client, username="riya", text="Dashboard numbers look wrong"):
    return client.post("/api/cases", json={"message": text}, headers=auth(username))


def test_missing_and_invalid_token_rejected(client):
    assert client.get("/api/cases").status_code == 401
    assert client.get("/api/cases", headers={"X-User-Token": "forged"}).status_code == 401


@pytest.mark.parametrize("username, expected", [
    ("riya", 201), ("arjun", 201), ("admin", 201),
    ("dev", 403),  # engineers work on cases; they do not raise them
])
def test_who_can_create_cases(client, username, expected):
    assert new_case(client, username).status_code == expected


@pytest.mark.parametrize("username, expected", [
    ("riya", 403), ("kiran", 403), ("arjun", 200), ("dev", 200), ("admin", 200),
])
def test_who_can_read_audit(client, username, expected):
    assert client.get("/api/audit", headers=auth(username)).status_code == expected


def test_requester_sees_only_own_cases(client):
    case_id = new_case(client, "riya").json()["case"]["id"]
    new_case(client, "kiran", "WhatsApp messages not delivered")

    riya_list = client.get("/api/cases", headers=auth("riya")).json()
    assert [c["requester_id"] for c in riya_list] == [riya_list[0]["requester_id"]]
    assert len(riya_list) == 1

    assert client.get(f"/api/cases/{case_id}", headers=auth("kiran")).status_code == 403
    assert client.post(f"/api/cases/{case_id}/messages", json={"content": "hi"},
                       headers=auth("kiran")).status_code == 403


def test_stakeholders_can_read_and_comment_on_any_case(client):
    case_id = new_case(client, "riya").json()["case"]["id"]
    assert len(client.get("/api/cases", headers=auth("arjun")).json()) == 1
    res = client.post(f"/api/cases/{case_id}/messages", json={"content": "PM input"}, headers=auth("meera"))
    assert res.status_code == 201


def test_unknown_case_is_404(client):
    assert client.get("/api/cases/999", headers=auth("admin")).status_code == 404


def test_input_validation(client):
    assert client.post("/api/cases", json={"message": ""}, headers=auth("riya")).status_code == 422


def test_demo_users_endpoint_can_be_disabled(client, monkeypatch):
    assert client.get("/api/demo/users").status_code == 200
    monkeypatch.setattr("app.config.DEMO_MODE", False)
    assert client.get("/api/demo/users").status_code == 404
