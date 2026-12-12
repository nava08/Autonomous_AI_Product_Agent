"""The only function that writes to audit_log.

It takes the caller's open connection, so the audit row is saved in the SAME
transaction as the change it describes: either both are saved or neither is.
"""
import json


def log_action(conn, actor: str, action: str, details: dict | None = None, case_id: int | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_log (case_id, actor, action, details_json) VALUES (?, ?, ?, ?)",
        (case_id, actor, action, json.dumps(details or {})),
    )


def user_actor(user: dict) -> str:
    return f"user:{user['id']}"
