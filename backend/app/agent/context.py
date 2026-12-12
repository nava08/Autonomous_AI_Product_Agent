"""Build what the model sees for one step - always from the database, so nothing lives only in memory.

Fixed order and fixed limits (cost control):
  system prompt -> case header -> known facts -> classifications -> pending approvals -> fix attempts
  -> last 15 agent steps (one line each, with [E#] tags) -> first-turn knowledge hits
  then the last 10 conversation messages.
"""
from app.agent.prompts import system_prompt
from app.db import get_conn
from app.tools.case_tools import search_documents
from app.trace import redact_text

MAX_MESSAGES = 10
MAX_STEP_LINES = 15
FIRST_TURN_HITS = 3


def build_context(case_id: int) -> list[dict]:
    with get_conn() as conn:
        case = dict(conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone())
        facts = conn.execute("SELECT key, value, source FROM case_facts WHERE case_id = ? ORDER BY key",
                             (case_id,)).fetchall()
        classes = conn.execute("SELECT category, status, confidence, rationale FROM classifications "
                               "WHERE case_id = ? ORDER BY id", (case_id,)).fetchall()
        approvals = conn.execute("SELECT id, approval_type, approver_role FROM approvals "
                                 "WHERE case_id = ? AND status = 'pending'", (case_id,)).fetchall()
        attempts = conn.execute("SELECT attempt_no, status, failure_stage, pr_status, hypothesis FROM fix_attempts "
                                "WHERE case_id = ? ORDER BY attempt_no", (case_id,)).fetchall()
        steps = conn.execute("SELECT id, tool_name, ok, is_evidence, result_excerpt, error FROM agent_steps "
                             "WHERE case_id = ? AND kind = 'tool' ORDER BY id DESC LIMIT ?",
                             (case_id, MAX_STEP_LINES)).fetchall()
        messages = conn.execute("""SELECT m.author_type, m.content, u.name, u.role FROM messages m
                                   LEFT JOIN users u ON u.id = m.author_id
                                   WHERE m.case_id = ? ORDER BY m.id DESC LIMIT ?""",
                                (case_id, MAX_MESSAGES)).fetchall()
        decided = conn.execute("""SELECT a.approval_type, a.status, a.comment, u.name FROM approvals a
                                  LEFT JOIN users u ON u.id = a.decided_by
                                  WHERE a.case_id = ? AND a.status IN ('approved', 'rejected')
                                  ORDER BY a.decided_at DESC LIMIT 3""", (case_id,)).fetchall()
        prd = conn.execute("SELECT * FROM prds WHERE case_id = ?", (case_id,)).fetchone()
        prd_lines = _prd_summary(conn, dict(prd)) if prd else []
        agent_has_spoken = conn.execute("SELECT 1 FROM messages WHERE case_id = ? AND author_type = 'agent'",
                                        (case_id,)).fetchone() is not None

    lines = [f"CASE #{case['id']}: {case['title']}",
             f"status={case['status']}  category={case['category'] or 'unclassified'}  "
             f"confidence={case['confidence'] if case['confidence'] is not None else '-'}"]
    lines.append("KNOWN FACTS:" + ("".join(f"\n- {f['key']} = {f['value']} ({f['source']})" for f in facts) or " none"))
    if classes:
        lines.append("CLASSIFICATIONS:" + "".join(
            f"\n- {c['category']} [{c['status']}] conf={c['confidence']}: {c['rationale'][:150]}" for c in classes))
    if approvals:
        lines.append("PENDING HUMAN APPROVALS:" + "".join(
            f"\n- #{a['id']} {a['approval_type']} (needs {a['approver_role']})" for a in approvals))
    if attempts:
        lines.append("FIX ATTEMPTS:" + "".join(
            f"\n- #{a['attempt_no']} {a['status']}{'/' + a['failure_stage'] if a['failure_stage'] else ''} "
            f"pr={a['pr_status']}: {a['hypothesis'][:150]}" for a in attempts))
    if decided:
        lines.append("RECENT HUMAN DECISIONS (newest first):" + "".join(
            f"\n- {d['approval_type']} {d['status']} by {d['name']}" + (f": {d['comment'][:200]}" if d['comment'] else "")
            for d in decided))
    lines += prd_lines
    if steps:
        lines.append("RECENT TOOL RESULTS (oldest first):" + "".join(
            f"\n- {'[E%d] ' % s['id'] if s['is_evidence'] and s['ok'] else ''}{s['tool_name']}: "
            f"{(s['result_excerpt'] if s['ok'] else 'ERROR ' + (s['error'] or ''))[:160]}" for s in reversed(steps)))
    if not agent_has_spoken and messages:
        first_user_text = " ".join(m["content"] for m in messages if m["author_type"] == "user")
        hits = search_documents(first_user_text, limit=FIRST_TURN_HITS)
        if hits:
            lines.append("POSSIBLY RELEVANT KNOWLEDGE (call search_knowledge to cite it as evidence):" + "".join(
                f"\n- [{h['type']}{', OUTDATED' if h['outdated'] else ''}] {h['title']}: {h['body'][:200]}"
                for h in hits))

    conversation = []
    for m in reversed(messages):                     # oldest first
        if m["author_type"] == "agent":
            entry = {"role": "assistant", "content": m["content"]}
        else:
            who = f"{m['name']} ({m['role']})" if m["name"] else m["author_type"]
            entry = {"role": "user", "content": f"[{who}]: {m['content']}"}
        if conversation and conversation[-1]["role"] == entry["role"]:      # merge same-role neighbours
            conversation[-1]["content"] += "\n\n" + entry["content"]
        else:
            conversation.append(entry)
    if not conversation or conversation[-1]["role"] != "user":
        conversation.append({"role": "user", "content": "[system]: Continue working on this case."})

    state = redact_text("\n\n".join(lines))
    return [{"role": "system", "content": system_prompt(state, case["status"])}] + conversation


def _prd_summary(conn, prd: dict) -> list[str]:
    """Compact PRD state: version, approval, active requirements, open conflicts, what is still missing."""
    from app import prd as prd_rules
    sections = prd_rules.sections_of(prd)
    active = prd_rules.items(conn, prd["id"], prd_rules.ACTIVE)
    conflicts = prd_rules.pending_conflicts(conn, prd["id"])
    head = (f"PRD: version {prd['current_version']}, status {prd['status']}, approved version "
            f"{prd['approved_version'] or 'none'}")
    reqs = "".join(f"\n- {i['item_key']} [{i['status']}, {i['priority']}] {i['text'][:120]} "
                   f"(by {i['source_name'] or '-'})" for i in active)
    out = [head + ("\nREQUIREMENTS:" + reqs if reqs else "")]
    if conflicts:
        out.append("OPEN REQUIREMENT CONFLICTS:" + "".join(
            f"\n- {c['item_key']}: proposed '{c['text'][:100]}' (approval #{c['approval_id']})" for c in conflicts))
    missing = prd_rules.completeness_problems(sections, active, conflicts)
    out.append("PRD STILL MISSING: " + ("; ".join(missing) if missing else "nothing - ready to submit"))
    return out
