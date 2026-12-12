"""In-app notifications (the simulated email/Slack channel). Users only ever see their own."""
from fastapi import APIRouter, Depends, HTTPException

from app.auth import require
from app.db import get_conn, to_dicts

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
def my_notifications(unread_only: bool = False, user: dict = Depends(require("notification.read"))):
    sql = "SELECT * FROM notifications WHERE to_user_id = ?" + (" AND is_read = 0" if unread_only else "")
    with get_conn() as conn:
        return to_dicts(conn.execute(sql + " ORDER BY id DESC LIMIT 100", (user["id"],)).fetchall())


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, user: dict = Depends(require("notification.read"))):
    with get_conn() as conn:
        updated = conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND to_user_id = ?",
                               (notification_id, user["id"])).rowcount
    if not updated:
        raise HTTPException(404, "notification not found")
    return {"id": notification_id, "is_read": True}
