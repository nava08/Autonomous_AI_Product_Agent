"""Backend endpoints added for the UI: notifications, demo reset, health."""
from app.db import get_conn
from tests.conftest import auth


def test_notifications_are_private_and_can_be_marked_read(client):
    with get_conn() as conn:
        mine = conn.execute("INSERT INTO notifications (to_user_id, body) VALUES (3, 'for arjun')").lastrowid
        conn.execute("INSERT INTO notifications (to_user_id, body) VALUES (4, 'for meera')")
    rows = client.get("/api/notifications", headers=auth("arjun")).json()
    assert [r["body"] for r in rows] == ["for arjun"]
    assert client.post(f"/api/notifications/{mine}/read", headers=auth("meera")).status_code == 404
    assert client.post(f"/api/notifications/{mine}/read", headers=auth("arjun")).status_code == 200
    assert client.get("/api/notifications?unread_only=true", headers=auth("arjun")).json() == []


def test_reset_demo_is_admin_only_and_restores_seed_state(client, sandbox):
    client.post("/api/cases", json={"message": "Dialer is slow"}, headers=auth("riya"))
    assert client.post("/api/admin/reset-demo", headers=auth("arjun")).status_code == 403
    assert client.post("/api/admin/reset-demo", headers=auth("admin")).json() == {"status": "reset"}
    assert client.get("/api/cases", headers=auth("admin")).json() == []
    with get_conn() as conn:
        assert conn.execute("SELECT value FROM settings WHERE key = 'sandbox_dirty'").fetchone()[0] == "false"


def test_health_reports_model_only_when_configured(client, monkeypatch):
    assert client.get("/api/health").json() == {"status": "ok", "llm_configured": False, "llm_model": None}
    for k, v in {"LLM_PROVIDER": "openrouter", "LLM_API_KEY": "sk-or-v1-x" * 3, "LLM_MODEL": "m/x"}.items():
        monkeypatch.setenv(k, v)
    body = client.get("/api/health").json()
    assert body["llm_model"] == "m/x" and "sk-or" not in str(body)
