"""Conversation, memory, decision and knowledge tools for the agent.

respond_to_user  - the ONLY way to talk to the user; ends the turn
record_facts     - structured memory (prevents asking the same question twice)
classify         - evidence-backed classification; may move the case to another phase.
                   Changing an accepted 'bug' into 'config' (intended behaviour / compliance)
                   is only PROPOSED and waits for PM approval - nothing is overwritten.
escalate         - hand the case to engineering (reuses workflow.escalate)
search_knowledge - keyword search over docs, rules, past cases; outdated docs are flagged
"""
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app import config
from app.audit import log_action
from app.db import get_conn
from app.permissions import AGENT_ACTOR
from app.tools.base import Tool, ToolArgs, ToolError
from app.trace import InvalidEvidence, validate_evidence_refs
from app.workflow import escalate as workflow_escalate
from app.workflow import notify_role, transition

OPEN = frozenset({"gathering", "investigating", "defining_requirements", "awaiting_approval",
                  "in_delivery", "awaiting_validation", "escalated"})            # everything except closed
CLASSIFIABLE = frozenset({"gathering", "investigating", "defining_requirements"})

# Which phase each accepted category belongs in.
PHASE_FOR = {"bug": "investigating", "config": "investigating",
             "feature": "defining_requirements", "enhancement": "defining_requirements"}


# --- respond_to_user -----------------------------------------------------------------
class RespondArgs(ToolArgs):
    message: str = Field(min_length=1, max_length=4000, description="What to tell the user (question, update or result).")
    kind: Literal["question", "update", "resolution"]
    missing_info: list[str] = Field(default_factory=list, max_length=10,
                                    description="Information you still need from the user (empty if none).")


ACT_FIRST = ("Before asking the user, find out what you can yourself in this turn: call search_knowledge "
             "(policies, past cases, existing features) and, for data or behaviour problems, the sandbox tools "
             "(data, logs, code, config, API). Then classify with your best hypothesis and ask only for what the "
             "tools cannot tell you.")


def respond_to_user(args: RespondArgs, ctx):
    with get_conn() as conn:
        if args.kind == "question":
            # Discipline rule: an unclassified case may not end a turn with a question before the agent has
            # looked at any evidence in this turn (the live model tended to interview users instead of acting).
            case = conn.execute("SELECT category FROM cases WHERE id = ?", (ctx.case_id,)).fetchone()
            looked = conn.execute("SELECT 1 FROM agent_steps WHERE case_id = ? AND turn_id = ? AND is_evidence = 1 "
                                  "AND ok = 1", (ctx.case_id, ctx.turn_id)).fetchone()
            if case["category"] is None and looked is None:
                raise ToolError(ACT_FIRST)
        msg_id = conn.execute("INSERT INTO messages (case_id, author_type, content) VALUES (?, 'agent', ?)",
                              (ctx.case_id, args.message)).lastrowid
        conn.execute("UPDATE cases SET updated_at = datetime('now') WHERE id = ?", (ctx.case_id,))
    return {"message_id": msg_id, "kind": args.kind, "missing_info": args.missing_info}, f"{args.kind}: {args.message[:120]}"


# --- record_facts ----------------------------------------------------------------------
class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,59}$", description="snake_case name, e.g. affected_metric")
    value: str = Field(min_length=1, max_length=500)
    source: Literal["user", "tool", "doc"]


class RecordFactsArgs(ToolArgs):
    facts: list[Fact] = Field(min_length=1, max_length=10)


def record_facts(args: RecordFactsArgs, ctx):
    with get_conn() as conn:
        for f in args.facts:
            conn.execute("""INSERT INTO case_facts (case_id, key, value, source) VALUES (?, ?, ?, ?)
                            ON CONFLICT(case_id, key) DO UPDATE SET value = excluded.value, source = excluded.source,
                            created_at = datetime('now')""", (ctx.case_id, f.key, f.value, f.source))
    keys = [f.key for f in args.facts]
    return {"saved": keys}, f"saved facts: {', '.join(keys)}"


# --- search_knowledge --------------------------------------------------------------------
class SearchKnowledgeArgs(ToolArgs):
    query: str = Field(min_length=2, max_length=200, description="Plain words to search for.")


def search_documents(text: str, limit: int = 5) -> list[dict]:
    """Keyword (FTS5) search. Words are extracted and quoted, so user text can't inject FTS syntax."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", text.lower()) if len(w) > 2][:12]
    if not words:
        return []
    match = " OR ".join(f'"{w}"' for w in words)
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT d.id, d.doc_type, d.title, d.body, d.superseded_by, d.valid_from, n.title AS newer_title
               FROM knowledge_fts f JOIN knowledge_docs d ON d.id = f.rowid
               LEFT JOIN knowledge_docs n ON n.id = d.superseded_by
               WHERE knowledge_fts MATCH ? ORDER BY rank LIMIT ?""", (match, limit)).fetchall()
    return [{"doc_id": r["id"], "type": r["doc_type"], "title": r["title"], "body": r["body"][:800],
             "valid_from": r["valid_from"],
             "outdated": r["superseded_by"] is not None,
             **({"superseded_by": r["newer_title"]} if r["superseded_by"] else {})} for r in rows]


def search_knowledge(args: SearchKnowledgeArgs, ctx):
    hits = search_documents(args.query)
    return {"query": args.query, "results": hits}, f"{len(hits)} document(s) for '{args.query}'"


# --- classify ----------------------------------------------------------------------------
class ClassifyArgs(ToolArgs):
    category: Literal["bug", "feature", "enhancement", "config", "duplicate"]
    rationale: str = Field(min_length=10, max_length=1000)
    confidence: float = Field(ge=0, le=1)
    evidence_refs: list[str | int] = Field(default_factory=list, max_length=10)
    duplicate_of_case_id: int | None = Field(default=None, description="Required when category is 'duplicate'.")
    intended_behaviour: bool = Field(default=False, description=(
        "For category 'config' only: true when the reported behaviour is BY DESIGN (a business or compliance "
        "rule), so nothing should be fixed. This is only proposed and needs PM approval. Leave false for a "
        "misconfiguration that needs a config change."))


def classify(args: ClassifyArgs, ctx):
    with get_conn() as conn:
        case = dict(conn.execute("SELECT * FROM cases WHERE id = ?", (ctx.case_id,)).fetchone())
        needs_evidence = args.category in ("bug", "config") and case["status"] != "gathering"
        try:
            refs = validate_evidence_refs(conn, ctx.case_id, args.evidence_refs, required=needs_evidence)
        except InvalidEvidence as exc:
            raise ToolError(f"invalid evidence: {exc}") from None
        if conn.execute("SELECT 1 FROM classifications WHERE case_id = ? AND status = 'proposed'",
                        (ctx.case_id,)).fetchone():
            raise ToolError("a reclassification is already awaiting PM approval")

        previous = conn.execute("SELECT COUNT(*) FROM classifications WHERE case_id = ?", (ctx.case_id,)).fetchone()[0]
        if previous > config.MAX_RECLASSIFICATIONS:            # 1 initial + N changes already used
            workflow_escalate(conn, ctx.case_id, f"Classification changed too often ({previous} times); "
                              f"last proposal: {args.category} - {args.rationale[:200]}", "system")
            return {"escalated": True}, "too many reclassifications: escalated"

        # "This is intended behaviour / a compliance rule" must be confirmed by a human - whether the agent
        # first called it a bug (bug -> config) or recognises it directly (intended_behaviour=true).
        if args.category == "config" and (case["category"] == "bug" or args.intended_behaviour):
            return _propose_reclassification(conn, ctx, case, args, refs)

        if args.category == "duplicate":
            return _mark_duplicate(conn, ctx, case, args, refs)

        conn.execute("INSERT INTO classifications (case_id, category, rationale, confidence, evidence_refs) "
                     "VALUES (?, ?, ?, ?, ?)", (ctx.case_id, args.category, args.rationale, args.confidence,
                                               json.dumps(refs)))
        conn.execute("UPDATE cases SET category = ?, confidence = ? WHERE id = ?",
                     (args.category, args.confidence, ctx.case_id))
        target = PHASE_FOR[args.category]
        if case["status"] != target:
            transition(conn, ctx.case_id, target, f"classified as {args.category}", AGENT_ACTOR)
        log_action(conn, AGENT_ACTOR, "case_classified",
                   {"category": args.category, "confidence": args.confidence, "evidence": refs}, ctx.case_id)
    return ({"category": args.category, "status": "accepted", "phase": target},
            f"classified {args.category} ({args.confidence:.2f}) -> {target}")


def _propose_reclassification(conn, ctx, case, args, refs):
    if not refs:
        raise ToolError("classifying reported behaviour as intended (config) needs evidence references")
    cid = conn.execute("INSERT INTO classifications (case_id, category, rationale, confidence, evidence_refs, status) "
                       "VALUES (?, 'config', ?, ?, ?, 'proposed')",
                       (ctx.case_id, args.rationale, args.confidence, json.dumps(refs))).lastrowid
    approval_id = conn.execute("INSERT INTO approvals (case_id, approval_type, target_id, approver_role) "
                               "VALUES (?, 'reclassification', ?, 'pm')", (ctx.case_id, cid)).lastrowid
    transition(conn, ctx.case_id, "awaiting_approval",
               "proposed classification: intended behaviour (config); PM approval required", AGENT_ACTOR)
    notify_role(conn, "pm", ctx.case_id, f"Case {ctx.case_id}: agent proposes that the reported behaviour is intended "
                                         f"(config). Please review approval #{approval_id}.")
    log_action(conn, AGENT_ACTOR, "reclassification_proposed",
               {"from": case["category"], "to": "config", "classification_id": cid, "approval_id": approval_id},
               ctx.case_id)
    current = case["category"] or "unclassified"
    return ({"category": "config", "status": "proposed", "approval_id": approval_id, "current_category": current},
            f"proposed {current} -> config (intended behaviour); PM approval #{approval_id} pending")


def _mark_duplicate(conn, ctx, case, args, refs):
    other = args.duplicate_of_case_id
    if not other or other == ctx.case_id or not conn.execute("SELECT 1 FROM cases WHERE id = ?", (other,)).fetchone():
        raise ToolError("duplicate_of_case_id must name another existing case")
    if case["status"] not in ("gathering", "defining_requirements"):
        raise ToolError("only cases still being understood can be closed as duplicates")
    conn.execute("INSERT INTO classifications (case_id, category, rationale, confidence, evidence_refs) "
                 "VALUES (?, 'duplicate', ?, ?, ?)", (ctx.case_id, args.rationale, args.confidence, json.dumps(refs)))
    conn.execute("UPDATE cases SET category = 'duplicate', confidence = ?, duplicate_of = ? WHERE id = ?",
                 (args.confidence, other, ctx.case_id))
    transition(conn, ctx.case_id, "closed", f"duplicate of case {other}", AGENT_ACTOR)
    return {"category": "duplicate", "duplicate_of": other, "status": "accepted"}, f"duplicate of case {other}: closed"


# --- escalate ----------------------------------------------------------------------------
class EscalateArgs(ToolArgs):
    summary: str = Field(min_length=10, max_length=2000, description="What is known, what was tried, what is needed.")
    evidence_refs: list[str | int] = Field(default_factory=list, max_length=10)


def escalate(args: EscalateArgs, ctx):
    with get_conn() as conn:
        try:
            refs = validate_evidence_refs(conn, ctx.case_id, args.evidence_refs, required=False)
        except InvalidEvidence as exc:
            raise ToolError(f"invalid evidence: {exc}") from None
        evidence = f" Evidence: {', '.join(f'E{r}' for r in refs)}." if refs else ""
        ticket_id = workflow_escalate(conn, ctx.case_id, args.summary + evidence, AGENT_ACTOR)
    return {"ticket_id": ticket_id}, f"escalated: ticket {ticket_id}"


TOOLS = [
    Tool("respond_to_user", "Send a message to the user (question, progress update or result). This ENDS your turn. "
         "Ask only for information that is not already in the known facts.",
         RespondArgs, respond_to_user, "case.reply", OPEN, "end_turn"),
    Tool("record_facts", "Save facts learned about this case (from the user, tools or documents) so they are never asked again.",
         RecordFactsArgs, record_facts, "facts.write", OPEN, "write"),
    Tool("search_knowledge", "Search product docs, business rules, past resolved cases and lessons. Outdated documents are flagged.",
         SearchKnowledgeArgs, search_knowledge, "knowledge.read", OPEN, "read", evidence=True),
    Tool("classify", "Classify the case (bug, feature, enhancement, config, duplicate) with rationale, confidence and evidence "
         "refs (E#) as soon as evidence supports a category - missing optional details are not a reason to wait. "
         "Bug/config need evidence once past information gathering. 'Intended behaviour' (config with "
         "intended_behaviour=true, or bug -> config) is only proposed and needs PM approval.",
         ClassifyArgs, classify, "case.classify", CLASSIFIABLE, "write"),
    Tool("escalate", "Hand the case to an engineer with a summary of findings, attempts and evidence.",
         EscalateArgs, escalate, "case.escalate", OPEN - {"escalated"}, "write"),
]
