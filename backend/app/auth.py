"""Authentication (who are you?) and authorization (are you allowed?).

Every protected route declares:  user = Depends(require("some.permission"))
The browser's choice of user does not matter: the server looks up the token itself.
"""
from fastapi import Depends, Header, HTTPException

from app.audit import log_action, user_actor
from app.db import get_conn
from app.permissions import has_permission


def get_current_user(x_user_token: str | None = Header(default=None)) -> dict:
    if not x_user_token:
        raise HTTPException(status_code=401, detail="Missing X-User-Token header")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, username, name, role FROM users WHERE api_token = ?", (x_user_token,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid token")
    return dict(row)


def require(permission: str):
    """Build a FastAPI dependency that allows the request only if the user's role has `permission`."""

    def checker(user: dict = Depends(get_current_user)) -> dict:
        if not has_permission(user["role"], permission):
            with get_conn() as conn:  # denied attempts are audited too
                log_action(conn, user_actor(user), "permission_denied", {"permission": permission})
            raise HTTPException(status_code=403, detail=f"Role '{user['role']}' lacks permission '{permission}'")
        return user

    return checker
