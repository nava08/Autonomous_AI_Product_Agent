"""PRD rules as plain functions: storage helpers, versioning, rendering, completeness and honesty checks.

Model
  prds.sections_json      live structured content (problem, users, metrics, ...)
  requirement_items       requirements R1, R2... one ACTIVE row per key; edits/conflicts add rows (history kept)
  prd_versions            read-only markdown snapshot for every change
  prds.approved_version   the exact version a PM approved. save_version() always creates a NEW version
                          (status back to 'draft') and marks pending PRD approvals 'superseded':
                          a changed PRD can never ride on an older approval.
"""
import json
import re

from app.audit import log_action

ACTIVE = ("proposed", "agreed")
REQUIRED_TEXT = {
    "problem_statement": "problem statement",
    "business_impact": "business impact",
    "current_baseline": "current baseline (write 'unknown' and add an open question if nobody knows it)",
    "proposed_solution": "proposed solution",
}
REQUIRED_LISTS = {
    "affected_users": (1, "affected users"),
    "alternatives": (2, "alternatives considered (at least 2 options, including the chosen one)"),
    "acceptance_criteria": (1, "acceptance criteria"),
    "success_metrics": (1, "success metrics"),
    "edge_cases": (1, "edge cases"),
}


# --- storage helpers ----------------------------------------------------------------------
def get_prd(conn, case_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM prds WHERE case_id = ?", (case_id,)).fetchone()
    return dict(row) if row else None


def sections_of(prd: dict) -> dict:
    return json.loads(prd["sections_json"] or "{}")


def _key_number(key: str) -> int:
    return int(key[1:]) if key[1:].isdigit() else 0


def items(conn, prd_id: int, statuses=None) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        """SELECT i.*, u.name AS source_name FROM requirement_items i LEFT JOIN users u ON u.id = i.source_user_id
           WHERE i.prd_id = ? ORDER BY i.id""", (prd_id,)).fetchall()]
    if statuses:
        rows = [r for r in rows if r["status"] in statuses]
    return sorted(rows, key=lambda r: (_key_number(r["item_key"]), r["id"]))


def active_item(conn, prd_id: int, key: str) -> dict | None:
    row = conn.execute("SELECT * FROM requirement_items WHERE prd_id = ? AND item_key = ? AND status IN "
                       "('proposed', 'agreed')", (prd_id, key.upper())).fetchone()
    return dict(row) if row else None


def next_key(conn, prd_id: int) -> str:
    keys = [r[0] for r in conn.execute("SELECT item_key FROM requirement_items WHERE prd_id = ?", (prd_id,))]
    return f"R{max([_key_number(k) for k in keys] + [0]) + 1}"


def pending_conflicts(conn, prd_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """SELECT i.*, a.id AS approval_id FROM requirement_items i
           JOIN approvals a ON a.approval_type = 'conflict' AND a.target_id = i.id AND a.status = 'pending'
           WHERE i.prd_id = ? AND i.status = 'conflicted'""", (prd_id,)).fetchall()]


# --- versioning ------------------------------------------------------------------------------
def save_version(conn, case: dict, prd_id: int, change_summary: str, created_by: str) -> int:
    """Snapshot the PRD as a new version. Any pending PRD approval becomes 'superseded'."""
    prd = dict(conn.execute("SELECT * FROM prds WHERE id = ?", (prd_id,)).fetchone())
    version = prd["current_version"] + 1
    content = render(case, version, sections_of(prd), items(conn, prd_id), prd["approved_version"])
    conn.execute("INSERT INTO prd_versions (prd_id, version, content_md, change_summary, created_by) "
                 "VALUES (?, ?, ?, ?, ?)", (prd_id, version, content, change_summary, created_by))
    conn.execute("UPDATE prds SET current_version = ?, status = 'draft' WHERE id = ?", (version, prd_id))
    stale = conn.execute("UPDATE approvals SET status = 'superseded', decided_at = datetime('now'), "
                         "comment = ? WHERE approval_type = 'prd' AND target_id = ? AND status = 'pending'",
                         (f"superseded: PRD changed to version {version}", prd_id)).rowcount
    log_action(conn, created_by, "prd_version_saved",
               {"version": version, "summary": change_summary[:200], "approvals_superseded": stale}, case["id"])
    return version


# --- rendering -------------------------------------------------------------------------------
def _bullets(values) -> str:
    return "\n".join(f"- {v}" for v in values) if values else "_none_"


def render(case: dict, version: int, s: dict, all_items: list[dict], approved_version=None) -> str:
    lines = [f"# PRD: {case['title']}", f"_Case #{case['id']} · version {version}"
             + (f" · approved version: {approved_version}" if approved_version else " · not yet approved") + "_", ""]
    for key, title in (("problem_statement", "Problem"), ("business_impact", "Business impact"),
                       ("current_baseline", "Current baseline"), ("proposed_solution", "Proposed solution")):
        lines += [f"## {title}", s.get(key) or "_missing_", ""]
    lines += ["## Affected users", _bullets(s.get("affected_users")), "",
              "## Goals", _bullets(s.get("goals")), "", "## Non-goals", _bullets(s.get("non_goals")), ""]
    lines += ["## Alternatives considered", "| Option | Pros | Cons | Decision |", "|---|---|---|---|"]
    lines += [f"| {a['option']} | {a['pros']} | {a['cons']} | {a['decision']} |" for a in s.get("alternatives", [])]
    lines += ["", "## Requirements", "| Key | Priority | Requirement | Status | Requested by |", "|---|---|---|---|---|"]
    for i in all_items:
        if i["status"] in ACTIVE or i["status"] == "conflicted":
            label = i["status"] + (" (pending decision)" if i["status"] == "conflicted" else "")
            lines.append(f"| {i['item_key']} | {i['priority']} | {i['text']} | {label} | {i['source_name'] or '-'} |")
    lines += ["", "## Acceptance criteria"]
    lines += [f"- **{ac['id']}**: Given {ac['given']}, when {ac['when']}, then {ac['then']}"
              for ac in s.get("acceptance_criteria", [])] or ["_none_"]
    lines += ["", "## Success metrics", "| Metric | Baseline | Target | Target source | Measurement |",
              "|---|---|---|---|---|"]
    lines += [f"| {m['name']} | {m['baseline']} | {m['target']} | {m['target_source']} | {m['measurement']} |"
              for m in s.get("success_metrics", [])]
    for key, title in (("existing_capabilities", "Existing capabilities"), ("dependencies", "Dependencies"),
                       ("edge_cases", "Edge cases"), ("assumptions", "Assumptions"), ("risks", "Risks"),
                       ("open_questions", "Open questions")):
        lines += ["", f"## {title}", _bullets(s.get(key))]
    return "\n".join(lines) + "\n"


# --- checks before submission ------------------------------------------------------------------
def completeness_problems(s: dict, active: list[dict], conflicts: list[dict]) -> list[str]:
    problems = [f"missing {label}" for key, label in REQUIRED_TEXT.items() if not (s.get(key) or "").strip()]
    problems += [f"need {label}" for key, (n, label) in REQUIRED_LISTS.items() if len(s.get(key) or []) < n]
    if not active:
        problems.append("need at least one requirement")
    if conflicts:
        problems.append(f"{len(conflicts)} requirement conflict(s) still await a PM decision")
    unknown = any(m.get("target_source") == "tbd" for m in s.get("success_metrics", []))
    if unknown and not s.get("open_questions"):
        problems.append("metrics with target 'tbd' need a matching open question")
    return problems


def honesty_problems(conn, case_id: int, s: dict) -> list[str]:
    """A metric target marked 'stakeholder' must actually have been said by a user (message or user fact).
    Everything else must be marked 'assumption' or 'tbd'. This blocks invented numbers."""
    said = " ".join(r[0] for r in conn.execute(
        "SELECT content FROM messages WHERE case_id = ? AND author_type = 'user'", (case_id,)))
    said += " " + " ".join(r[0] for r in conn.execute(
        "SELECT value FROM case_facts WHERE case_id = ? AND source = 'user'", (case_id,)))
    said = said.lower()
    problems = []
    for m in s.get("success_metrics", []):
        if m.get("target_source") != "stakeholder":
            continue
        numbers = re.findall(r"\d+(?:\.\d+)?", m["target"])
        missing = [n for n in numbers if n not in said] if numbers else (
            [m["target"]] if m["target"].lower() not in said else [])
        if missing:
            problems.append(f"metric '{m['name']}': target '{m['target']}' is marked as stated by a stakeholder, but "
                            f"{', '.join(missing)} was never said; mark it 'assumption' or 'tbd'")
    return problems
