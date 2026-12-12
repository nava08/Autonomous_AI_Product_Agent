"""Human decisions on approvals. Only reachable from the HTTP API by a logged-in human - never a tool.

decide() for every approval type:
  prd               approve | reject   (bound to the exact PRD version that was submitted)
  reclassification  approve | reject   (S3: bug -> config / intended behaviour)
  conflict          accept_new | keep_existing   (the author of the change may not decide it)
  pr                approve | reject   (delegated to pr_review.review_pr, which merges)

Safety:
  * reviewer is loaded from the users table: must hold approval.decide AND match approver_role (or be admin)
  * the decision runs under BEGIN IMMEDIATE: concurrent/duplicate decisions are serialised; the second
    one sees 'already decided' (409). Everything inside is one transaction: on any error nothing changes.
"""
from app.audit import log_action, user_actor
from app.db import get_conn
from app import prd as prd_rules
from app.permissions import has_permission
from app.workflow import notify_role, notify_user, transition

DECISIONS = {"prd": ("approve", "reject"), "reclassification": ("approve", "reject"),
             "conflict": ("accept_new", "keep_existing"), "pr": ("approve", "reject")}
NEEDS_COMMENT = {"reject", "keep_existing"}


class DecisionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def decide(approval_id: int, reviewer_id: int, decision: str, comment: str = "") -> dict:
    comment = (comment or "").strip()
    with get_conn(immediate=True) as conn:
        reviewer = conn.execute("SELECT * FROM users WHERE id = ?", (reviewer_id,)).fetchone()
        if reviewer is None:
            raise DecisionError(403, "only a registered human user can decide approvals")
        reviewer = dict(reviewer)
        row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise DecisionError(404, "approval not found")
        approval = dict(row)
        kind = approval["approval_type"]
        if decision not in DECISIONS[kind]:
            raise DecisionError(400, f"decision for a {kind} approval must be one of {DECISIONS[kind]}")
        if decision in NEEDS_COMMENT and len(comment) < 5:
            raise DecisionError(400, f"'{decision}' needs a comment explaining why (at least 5 characters)")
        if approval["status"] == "superseded":
            raise DecisionError(409, f"this approval is stale: {approval['comment']}")
        if approval["status"] != "pending":
            raise DecisionError(409, f"this approval was already {approval['status']}")
        if not has_permission(reviewer["role"], "approval.decide") or \
                reviewer["role"] not in (approval["approver_role"], "admin"):
            raise DecisionError(403, f"role '{reviewer['role']}' cannot decide {approval['approver_role']} approvals")

        if kind != "pr":
            handler = {"prd": _decide_prd, "reclassification": _decide_reclassification,
                       "conflict": _decide_conflict}[kind]
            result = handler(conn, approval, reviewer, decision, comment)
            status = "approved" if decision in ("approve", "accept_new") else "rejected"
            claimed = conn.execute("UPDATE approvals SET status = ?, decided_by = ?, comment = ?, "
                                   "decided_at = datetime('now') WHERE id = ? AND status = 'pending'",
                                   (status, reviewer["id"], comment or None, approval_id)).rowcount
            if claimed != 1:                     # defence in depth; BEGIN IMMEDIATE already serialises
                raise DecisionError(409, "this approval was decided concurrently")
            log_action(conn, user_actor(reviewer), "approval_decided",
                       {"approval_id": approval_id, "type": kind, "decision": decision, "comment": comment,
                        **result}, approval["case_id"])
    if kind == "pr":
        result = _decide_pr(approval, reviewer, decision, comment)
    return {"approval_id": approval_id, "type": kind, "decision": decision, "case_id": approval["case_id"], **result}


# --- PRD ---------------------------------------------------------------------------------------
def _decide_prd(conn, approval, reviewer, decision, comment) -> dict:
    prd = dict(conn.execute("SELECT * FROM prds WHERE id = ?", (approval["target_id"],)).fetchone())
    case = dict(conn.execute("SELECT * FROM cases WHERE id = ?", (approval["case_id"],)).fetchone())
    version = approval["target_version"]
    if version != prd["current_version"] or prd["status"] != "in_review":
        raise DecisionError(409, f"stale approval: it is for version {version}, the PRD is now version "
                                 f"{prd['current_version']} ({prd['status']})")
    if decision == "reject":
        conn.execute("UPDATE prds SET status = 'draft' WHERE id = ?", (prd["id"],))
        if case["status"] in ("awaiting_approval", "in_delivery"):
            transition(conn, case["id"], "defining_requirements", f"PRD v{version} rejected: {comment}",
                       user_actor(reviewer))
        return {"prd_version": version}

    if prd_rules.pending_conflicts(conn, prd["id"]):
        raise DecisionError(409, "resolve the open requirement conflicts before approving the PRD")
    conn.execute("UPDATE requirement_items SET status = 'agreed', agreed_by = ?, updated_at = datetime('now') "
                 "WHERE prd_id = ? AND status = 'proposed'", (reviewer["id"], prd["id"]))
    conn.execute("UPDATE prds SET status = 'approved', approved_version = ? WHERE id = ?", (version, prd["id"]))
    _publish_to_knowledge(conn, case, prd["id"], version, reviewer)
    if case["status"] == "awaiting_approval":
        transition(conn, case["id"], "in_delivery", f"PRD v{version} approved", user_actor(reviewer))
    notify_user(conn, case["requester_id"], case["id"], f"The requirement document (v{version}) was approved; "
                                                         "engineering tickets will follow.")
    return {"prd_version": version}


def _publish_to_knowledge(conn, case, prd_id, version, reviewer):
    """Approved PRDs become searchable history for future cases (assignment §2F)."""
    content = conn.execute("SELECT content_md FROM prd_versions WHERE prd_id = ? AND version = ?",
                           (prd_id, version)).fetchone()[0]
    doc_id = conn.execute("INSERT INTO knowledge_docs (doc_type, title, body, case_id, created_by) "
                          "VALUES ('prd', ?, ?, ?, ?)", (f"PRD (approved v{version}): {case['title']}",
                                                         content[:6000], case["id"], user_actor(reviewer))).lastrowid
    conn.execute("UPDATE knowledge_docs SET superseded_by = ? WHERE doc_type = 'prd' AND case_id = ? AND id != ? "
                 "AND superseded_by IS NULL", (doc_id, case["id"], doc_id))


# --- reclassification (S3) ---------------------------------------------------------------------
def _decide_reclassification(conn, approval, reviewer, decision, comment) -> dict:
    cls = conn.execute("SELECT * FROM classifications WHERE id = ?", (approval["target_id"],)).fetchone()
    if cls is None or cls["status"] != "proposed":
        raise DecisionError(409, "the proposed classification is no longer pending")
    case = dict(conn.execute("SELECT * FROM cases WHERE id = ?", (approval["case_id"],)).fetchone())
    if decision == "approve":
        conn.execute("UPDATE classifications SET status = 'accepted' WHERE id = ?", (cls["id"],))
        conn.execute("UPDATE cases SET category = ?, confidence = ? WHERE id = ?",
                     (cls["category"], cls["confidence"], case["id"]))
        if case["status"] == "awaiting_approval":
            transition(conn, case["id"], "awaiting_validation",
                       "PM confirmed intended behaviour; requester to confirm the explanation", user_actor(reviewer))
        notify_user(conn, case["requester_id"], case["id"],
                    "A PM confirmed this is intended behaviour. Please confirm the explanation resolves your question.")
    else:
        conn.execute("UPDATE classifications SET status = 'rejected' WHERE id = ?", (cls["id"],))
        if case["status"] == "awaiting_approval":
            transition(conn, case["id"], "investigating", f"PM rejected the reclassification: {comment}",
                       user_actor(reviewer))
    return {"classification_id": cls["id"], "category": cls["category"]}


# --- requirement conflict (S4) -----------------------------------------------------------------
def _decide_conflict(conn, approval, reviewer, decision, comment) -> dict:
    proposed = conn.execute("SELECT * FROM requirement_items WHERE id = ?", (approval["target_id"],)).fetchone()
    if proposed is None or proposed["status"] != "conflicted":
        raise DecisionError(409, "this conflict is no longer open")
    proposed = dict(proposed)
    if proposed["source_user_id"] == reviewer["id"]:
        raise DecisionError(403, "the author of a proposed change cannot approve or reject it")
    original = dict(conn.execute("SELECT * FROM requirement_items WHERE id = ?",
                                 (proposed["conflicts_with_id"],)).fetchone())
    case = dict(conn.execute("SELECT * FROM cases WHERE id = ?", (approval["case_id"],)).fetchone())
    prd = dict(conn.execute("SELECT * FROM prds WHERE id = ?", (proposed["prd_id"],)).fetchone())
    result = {"item_key": proposed["item_key"], "original_id": original["id"], "proposed_id": proposed["id"]}

    if decision == "keep_existing":
        conn.execute("UPDATE requirement_items SET status = 'rejected', updated_at = datetime('now') WHERE id = ?",
                     (proposed["id"],))
        result["kept"] = "original"
    else:
        # order matters: retire the original first (only one active row per key)
        conn.execute("UPDATE requirement_items SET status = 'superseded', updated_at = datetime('now') WHERE id = ?",
                     (original["id"],))
        if original["status"] == "agreed":
            conn.execute("UPDATE requirement_items SET status = 'agreed', agreed_by = ?, updated_at = datetime('now') "
                         "WHERE id = ?", (reviewer["id"], proposed["id"]))
        else:
            conn.execute("UPDATE requirement_items SET status = 'proposed', updated_at = datetime('now') WHERE id = ?",
                         (proposed["id"],))
        was_reviewed = prd["status"] in ("approved", "in_review")
        version = prd_rules.save_version(conn, case, prd["id"], f"{proposed['item_key']} changed by PM decision on a "
                                         f"stakeholder conflict: {comment or 'accepted'}"[:300], user_actor(reviewer))
        result.update(kept="replacement", new_version=version)
        if was_reviewed:     # the content changed, so the new version needs its own approval
            conn.execute("UPDATE prds SET status = 'in_review' WHERE id = ?", (prd["id"],))
            reapproval = conn.execute(
                "INSERT INTO approvals (case_id, approval_type, target_id, target_version, approver_role) "
                "VALUES (?, 'prd', ?, ?, 'pm')", (case["id"], prd["id"], version)).lastrowid
            notify_role(conn, "pm", case["id"], f"PRD for case {case['id']} changed to v{version} after a conflict "
                                                f"decision; re-approval #{reapproval} needed.")
            result["reapproval_id"] = reapproval
    for uid in {original["source_user_id"], proposed["source_user_id"]} - {None}:
        notify_user(conn, uid, case["id"], f"Decision on requirement {proposed['item_key']}: kept the "
                                           f"{result['kept']}. {comment}".strip())
    return result


def conflict_record(conn, proposed_item_id: int) -> dict:
    """Everything about one conflict: original, replacement, both rationales, and the final decision."""
    p = dict(conn.execute("SELECT i.*, u.name AS source_name FROM requirement_items i LEFT JOIN users u "
                          "ON u.id = i.source_user_id WHERE i.id = ?", (proposed_item_id,)).fetchone())
    o = dict(conn.execute("SELECT i.*, u.name AS source_name FROM requirement_items i LEFT JOIN users u "
                          "ON u.id = i.source_user_id WHERE i.id = ?", (p["conflicts_with_id"],)).fetchone())
    a = conn.execute("SELECT a.*, u.name AS decided_by_name FROM approvals a LEFT JOIN users u ON u.id = a.decided_by "
                     "WHERE a.approval_type = 'conflict' AND a.target_id = ?", (proposed_item_id,)).fetchone()
    side = lambda i: {"id": i["id"], "text": i["text"], "status": i["status"], "requested_by": i["source_name"],
                      "rationale": i["rationale"]}
    return {"item_key": p["item_key"], "original": side(o), "proposed": side(p),
            "decision": ({"approval_id": a["id"], "status": a["status"], "decided_by": a["decided_by_name"],
                          "comment": a["comment"], "decided_at": a["decided_at"]} if a else None)}


# --- PR (delegated) ------------------------------------------------------------------------------
def _decide_pr(approval, reviewer, decision, comment) -> dict:
    from app.pr_review import ReviewError, review_pr
    try:
        return review_pr(approval["id"], reviewer["id"], decision, comment)
    except ReviewError as exc:
        raise DecisionError(409, str(exc)) from None
