"""Rule-based follow-ups. No LLM, no scheduler: an admin runs them (POST /api/admin/run-followups).

Rules (thresholds in config.py):
  1. pending approval older than FOLLOWUP_APPROVAL_HOURS   -> remind the approver role
  2. ticket blocked longer than FOLLOWUP_BLOCKED_HOURS     -> tell PMs (and the assignee)
  3. open / in-progress ticket untouched FOLLOWUP_TICKET_STALE_DAYS -> remind assignee (or all engineers)
  4. case awaiting validation longer than FOLLOWUP_VALIDATION_HOURS -> remind the requester
  5. in-delivery case whose tickets are all done           -> move to awaiting_validation + ask the requester
De-duplication: each reminder is logged ('followup_sent' with a key and time); the same thing is not
reminded again within FOLLOWUP_REMIND_EVERY_HOURS, so running this twice does not spam anyone.
`now` can be passed (UTC 'YYYY-MM-DD HH:MM:SS') to simulate the passage of time in demos and tests.
"""
import json

from app import config
from app.audit import log_action
from app.db import get_conn
from app.workflow import notify_user, transition


def run_followups(actor: str, now: str | None = None) -> dict:
    report = {"checked_at": None, "actions": [], "skipped_recently_reminded": 0}
    with get_conn(immediate=True) as conn:
        now = now or conn.execute("SELECT datetime('now')").fetchone()[0]
        report["checked_at"] = now

        def older_than(hours: float) -> str:
            return conn.execute("SELECT datetime(?, ?)", (now, f"-{hours} hours")).fetchone()[0]

        def remind(key: str, rule: str, case_id: int, user_ids: set, body: str) -> None:
            recent = conn.execute(
                "SELECT 1 FROM audit_log WHERE action = 'followup_sent' AND json_extract(details_json, '$.key') = ? "
                "AND json_extract(details_json, '$.at') > ?", (key, older_than(config.FOLLOWUP_REMIND_EVERY_HOURS))
            ).fetchone()
            if recent:
                report["skipped_recently_reminded"] += 1
                return
            for uid in sorted(user_ids):
                notify_user(conn, uid, case_id, body)
            log_action(conn, actor, "followup_sent", {"key": key, "rule": rule, "at": now, "notified": sorted(user_ids)},
                       case_id)
            report["actions"].append({"rule": rule, "key": key, "case_id": case_id, "notified": sorted(user_ids)})

        def users_with_role(role: str) -> set:
            return {r[0] for r in conn.execute("SELECT id FROM users WHERE role = ?", (role,))}

        for a in conn.execute("SELECT * FROM approvals WHERE status = 'pending' AND created_at <= ?",
                              (older_than(config.FOLLOWUP_APPROVAL_HOURS),)).fetchall():
            remind(f"approval:{a['id']}", "pending_approval", a["case_id"], users_with_role(a["approver_role"]),
                   f"Reminder: {a['approval_type']} approval #{a['id']} for case {a['case_id']} is waiting for you.")

        for t in conn.execute("SELECT * FROM tickets WHERE status = 'blocked' AND updated_at <= ?",
                              (older_than(config.FOLLOWUP_BLOCKED_HOURS),)).fetchall():
            remind(f"blocked:{t['id']}", "blocked_ticket", t["case_id"],
                   users_with_role("pm") | ({t["assignee_id"]} if t["assignee_id"] else set()),
                   f"Ticket {t['id']} ('{t['title']}') has been blocked since {t['updated_at']}.")

        for t in conn.execute("SELECT * FROM tickets WHERE status IN ('open', 'in_progress', 'reopened') "
                              "AND updated_at <= ?", (older_than(config.FOLLOWUP_TICKET_STALE_DAYS * 24),)).fetchall():
            remind(f"overdue:{t['id']}", "overdue_ticket", t["case_id"],
                   {t["assignee_id"]} if t["assignee_id"] else users_with_role("engineer"),
                   f"Ticket {t['id']} ('{t['title']}') has had no update since {t['updated_at']}.")

        for c in conn.execute("SELECT * FROM cases WHERE status = 'awaiting_validation' AND updated_at <= ?",
                              (older_than(config.FOLLOWUP_VALIDATION_HOURS),)).fetchall():
            remind(f"validation:{c['id']}", "awaiting_validation", c["id"], {c["requester_id"]},
                   f"Please confirm whether case #{c['id']} ('{c['title']}') solved your problem, or tell us what is "
                   "still wrong.")

        for c in conn.execute("""SELECT c.* FROM cases c WHERE c.status = 'in_delivery'
                                 AND EXISTS (SELECT 1 FROM tickets t WHERE t.case_id = c.id)
                                 AND NOT EXISTS (SELECT 1 FROM tickets t WHERE t.case_id = c.id AND t.status != 'done')""").fetchall():
            transition(conn, c["id"], "awaiting_validation", "all tickets done (follow-up check)", actor)
            remind(f"ready:{c['id']}", "ready_for_validation", c["id"], {c["requester_id"]},
                   f"All work for case #{c['id']} is done. Please confirm it solves the original problem.")
    return report
