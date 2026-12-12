"""Product-management tools. All business rules live in app/prd.py and app/approvals.py.

update_prd               incremental, versioned PRD edits (agreed requirements are locked)
submit_prd_for_approval  completeness + honesty checks, then a PM approval for THIS exact version
"""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app import prd as prd_rules
from app.audit import log_action
from app.db import get_conn
from app.permissions import AGENT_ACTOR
from app.tools.base import Tool, ToolArgs, ToolError
from app.workflow import notify_role, transition

Short = Field(min_length=1, max_length=300)
TextList = Field(default=None, max_length=10)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Alternative(_Strict):
    option: str = Short
    pros: str = Field(max_length=300)
    cons: str = Field(max_length=300)
    decision: Literal["chosen", "rejected", "deferred"]


class AcceptanceCriterion(_Strict):
    id: str = Field(pattern=r"^AC\d{1,2}$", description="AC1, AC2, ...")
    given: str = Short
    when: str = Short
    then: str = Short


class Metric(_Strict):
    name: str = Short
    baseline: str = Field(min_length=1, max_length=200, description="Current value, or 'unknown'.")
    target: str = Field(min_length=1, max_length=200)
    target_source: Literal["stakeholder", "assumption", "tbd"] = Field(
        description="'stakeholder' ONLY if a user stated this target; otherwise 'assumption' or 'tbd'.")
    measurement: str = Short


class Sections(_Strict):
    """Every field is optional: only the fields you send are replaced; the rest are kept."""
    problem_statement: str | None = Field(default=None, max_length=1500)
    business_impact: str | None = Field(default=None, max_length=1000)
    current_baseline: str | None = Field(default=None, max_length=1000)
    proposed_solution: str | None = Field(default=None, max_length=1500)
    affected_users: list[str] | None = TextList
    goals: list[str] | None = TextList
    non_goals: list[str] | None = TextList
    alternatives: list[Alternative] | None = Field(default=None, max_length=6)
    existing_capabilities: list[str] | None = TextList
    dependencies: list[str] | None = TextList
    acceptance_criteria: list[AcceptanceCriterion] | None = Field(default=None, max_length=15)
    success_metrics: list[Metric] | None = Field(default=None, max_length=8)
    edge_cases: list[str] | None = TextList
    open_questions: list[str] | None = TextList
    assumptions: list[str] | None = TextList
    risks: list[str] | None = TextList


class NewRequirement(_Strict):
    text: str = Field(min_length=5, max_length=500)
    priority: Literal["must", "should", "could"]
    rationale: str = Field(min_length=5, max_length=500, description="Why the stakeholder needs it.")


class RequirementEdit(_Strict):
    item_ref: str = Field(pattern=r"^[Rr]\d{1,3}$")
    new_text: str = Field(min_length=5, max_length=500)
    rationale: str = Field(min_length=5, max_length=500)


class UpdatePrdArgs(ToolArgs):
    change_summary: str = Field(min_length=5, max_length=300)
    sections: Sections | None = None
    new_requirements: list[NewRequirement] = Field(default_factory=list, max_length=10)
    edits: list[RequirementEdit] = Field(default_factory=list, max_length=10,
                                         description="Edit PROPOSED requirements only. Agreed ones are locked.")
    withdraw: list[str] = Field(default_factory=list, max_length=10, description="Proposed requirement keys to drop.")


def update_prd(args: UpdatePrdArgs, ctx):
    changed_sections = args.sections.model_dump(exclude_none=True) if args.sections else {}
    if not (changed_sections or args.new_requirements or args.edits or args.withdraw):
        raise ToolError("nothing to change")
    with get_conn() as conn:
        case = dict(conn.execute("SELECT * FROM cases WHERE id = ?", (ctx.case_id,)).fetchone())
        prd = prd_rules.get_prd(conn, ctx.case_id)
        if prd is None:
            prd_id = conn.execute("INSERT INTO prds (case_id) VALUES (?)", (ctx.case_id,)).lastrowid
            prd = prd_rules.get_prd(conn, ctx.case_id)
        prd_id = prd["id"]
        sections = {**prd_rules.sections_of(prd), **changed_sections}
        conn.execute("UPDATE prds SET sections_json = ? WHERE id = ?", (json.dumps(sections), prd_id))

        for edit in args.edits:
            current = prd_rules.active_item(conn, prd_id, edit.item_ref)
            if current is None:
                raise ToolError(f"{edit.item_ref.upper()} is not an active requirement")
            if current["status"] == "agreed":
                raise ToolError(f"{current['item_key']} is agreed and locked; use raise_requirement_conflict to "
                                "propose a change for a PM to decide")
            conn.execute("UPDATE requirement_items SET status = 'superseded', updated_at = datetime('now') "
                         "WHERE id = ?", (current["id"],))
            conn.execute("INSERT INTO requirement_items (prd_id, item_key, text, priority, rationale, source_user_id) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (prd_id, current["item_key"], edit.new_text, current["priority"],
                                                       edit.rationale, ctx.initiator["id"]))
        for key in args.withdraw:
            current = prd_rules.active_item(conn, prd_id, key)
            if current is None or current["status"] != "proposed":
                raise ToolError(f"{key.upper()} is not a proposed requirement (agreed ones need a conflict decision)")
            conn.execute("UPDATE requirement_items SET status = 'rejected', updated_at = datetime('now') WHERE id = ?",
                         (current["id"],))
        added = []
        for req in args.new_requirements:
            key = prd_rules.next_key(conn, prd_id)
            # the stakeholder is the human who started this turn - set by code, never by the model
            conn.execute("INSERT INTO requirement_items (prd_id, item_key, text, priority, rationale, source_user_id) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (prd_id, key, req.text, req.priority, req.rationale,
                                                       ctx.initiator["id"]))
            added.append(key)
        version = prd_rules.save_version(conn, case, prd_id, args.change_summary, AGENT_ACTOR)
        missing = prd_rules.completeness_problems(sections, prd_rules.items(conn, prd_id, prd_rules.ACTIVE),
                                                  prd_rules.pending_conflicts(conn, prd_id))
    return ({"version": version, "added_requirements": added, "sections_updated": sorted(changed_sections),
             "still_missing_for_submission": missing},
            f"PRD v{version}: {args.change_summary[:100]}")


class SubmitPrdArgs(ToolArgs):
    summary: str = Field(min_length=10, max_length=500, description="What the PM should look at.")


def submit_prd_for_approval(args: SubmitPrdArgs, ctx):
    with get_conn() as conn:
        prd = prd_rules.get_prd(conn, ctx.case_id)
        if prd is None or prd["current_version"] == 0:
            raise ToolError("there is no PRD yet; create it with update_prd")
        if prd["status"] != "draft":
            raise ToolError(f"PRD version {prd['current_version']} is already '{prd['status']}'")
        sections = prd_rules.sections_of(prd)
        problems = prd_rules.completeness_problems(sections, prd_rules.items(conn, prd["id"], prd_rules.ACTIVE),
                                                   prd_rules.pending_conflicts(conn, prd["id"]))
        problems += prd_rules.honesty_problems(conn, ctx.case_id, sections)
        if problems:
            raise ToolError("PRD not ready: " + "; ".join(problems))
        version = prd["current_version"]
        conn.execute("UPDATE prds SET status = 'in_review' WHERE id = ?", (prd["id"],))
        approval_id = conn.execute(
            "INSERT INTO approvals (case_id, approval_type, target_id, target_version, approver_role) "
            "VALUES (?, 'prd', ?, ?, 'pm')", (ctx.case_id, prd["id"], version)).lastrowid
        transition(conn, ctx.case_id, "awaiting_approval", f"PRD version {version} submitted for PM approval",
                   AGENT_ACTOR)
        notify_role(conn, "pm", ctx.case_id, f"PRD v{version} for case {ctx.case_id} awaits approval "
                                             f"(#{approval_id}): {args.summary[:200]}")
        log_action(conn, AGENT_ACTOR, "prd_submitted", {"version": version, "approval_id": approval_id}, ctx.case_id)
    return {"version": version, "approval_id": approval_id}, f"PRD v{version} submitted; PM approval #{approval_id}"


DEFINING = frozenset({"defining_requirements"})
TOOLS = [
    Tool("update_prd", "Create or update the PRD incrementally. Only the sections you send are replaced. Add "
         "requirements, edit or withdraw PROPOSED ones. Every call saves a new PRD version. Mark a metric target "
         "'stakeholder' only if a user actually stated it.",
         UpdatePrdArgs, update_prd, "prd.draft", DEFINING, "write"),
    Tool("submit_prd_for_approval", "Submit the current PRD version for PM approval. Fails with a list of what is "
         "missing (sections, alternatives, acceptance criteria, metrics, edge cases, honest targets, open conflicts).",
         SubmitPrdArgs, submit_prd_for_approval, "approval.request", DEFINING, "write"),
]
