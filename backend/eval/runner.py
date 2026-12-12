"""Execute a Scenario through the same service functions the API uses, then score its checks."""
import time
from dataclasses import dataclass, field

from app.agent.loop import run_turn
from app.approvals import DecisionError, decide
from app.db import get_conn
from app.llm import providers
from app.llm.replay import ReplayProvider
from eval.scenarios import Decide, Say, Scenario

USERS = {"riya": 1, "kiran": 2, "arjun": 3, "meera": 4, "dev": 5, "admin": 6}
ROLES = {1: "requester", 2: "requester", 3: "pm", 4: "pm", 5: "engineer", 6: "admin"}


@dataclass
class RunContext:
    case_id: int | None = None
    turns: list = field(default_factory=list)       # results of agent turns
    actions: list = field(default_factory=list)     # one record per scenario action

    @staticmethod
    def q(sql, *params):
        with get_conn() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _use(script, mode):
    providers._override = ReplayProvider(list(script)) if mode == "replay" else None


def run_scenario(scenario: Scenario, mode: str = "replay", demo: bool = False, title_prefix: str = "") -> dict:
    ctx = RunContext()
    started = time.monotonic()
    try:
        for action in scenario.actions:
            if demo and not action.demo:
                continue
            if isinstance(action, Say):
                ctx.actions.append(_say(ctx, action, mode, title_prefix))
            elif isinstance(action, Decide):
                ctx.actions.append(_decide(ctx, action, mode))
    finally:
        providers._override = None
    checks = []
    if not demo:
        for name, fn in scenario.checks:
            try:
                passed, detail = fn(ctx)
            except Exception as exc:                        # a broken check is a failed check, not a crash
                passed, detail = False, f"check error: {type(exc).__name__}: {exc}"
            checks.append({"name": name, "passed": bool(passed), "detail": detail})
    return {"scenario": scenario.id, "title": scenario.title, "mode": mode, "case_id": ctx.case_id,
            "checks": checks, "passed": all(c["passed"] for c in checks) if checks else None,
            "actions": ctx.actions, "metrics": _metrics(ctx), "wall_seconds": round(time.monotonic() - started, 2)}


def _say(ctx, action: Say, mode, title_prefix):
    uid = USERS[action.user]
    with get_conn() as conn:
        if ctx.case_id is None:
            ctx.case_id = conn.execute("INSERT INTO cases (requester_id, title, agent_status) VALUES (?, ?, 'pending')",
                                       (uid, (title_prefix + action.text)[:80])).lastrowid
        conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', ?, ?)",
                     (ctx.case_id, uid, action.text))
    _use(action.replay, mode)
    result = run_turn(ctx.case_id, {"id": uid, "role": ROLES[uid]})
    record = {"action": "say", "user": action.user, "turn": result.status, "reply": result.reply, "error": result.error,
              "steps": result.steps, "tokens": result.tokens}
    ctx.turns.append({"status": result.status, "steps": result.steps})
    return record


def _decide(ctx, action: Decide, mode):
    pending = ctx.q("SELECT id FROM approvals WHERE case_id = ? AND approval_type = ? AND status = 'pending' "
                    "ORDER BY id DESC", ctx.case_id, action.approval_type)
    if not pending:
        return {"action": "decide", "type": action.approval_type, "status": None,
                "error": f"no pending {action.approval_type} approval (the agent did not create one)"}
    uid = USERS[action.user]
    try:
        decide(pending[0]["id"], uid, action.decision, action.comment)
        status = 200
    except DecisionError as exc:
        return {"action": "decide", "type": action.approval_type, "user": action.user, "status": exc.status,
                "error": str(exc)}
    record = {"action": "decide", "type": action.approval_type, "user": action.user, "status": status}
    if mode == "live" or action.replay:
        _use(action.replay or [], mode)
        result = run_turn(ctx.case_id, {"id": uid, "role": ROLES[uid]})
        record["turn"] = result.status
        ctx.turns.append({"status": result.status, "steps": result.steps})
    return record


def _metrics(ctx):
    if ctx.case_id is None:
        return {}
    llm = ctx.q("SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens + output_tokens), 0) AS tokens, "
                "COALESCE(SUM(cost_usd), 0) AS cost, COALESCE(SUM(latency_ms), 0) AS latency, "
                "SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS llm_errors FROM agent_steps "
                "WHERE case_id = ? AND kind = 'llm'", ctx.case_id)[0]
    tools = ctx.q("SELECT COUNT(*) AS calls, SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS rejected, "
                  "SUM(is_evidence) AS evidence FROM agent_steps WHERE case_id = ? AND kind = 'tool'", ctx.case_id)[0]
    case = ctx.q("SELECT status, category FROM cases WHERE id = ?", ctx.case_id)[0]
    return {"final_status": case["status"], "final_category": case["category"], "turns": len(ctx.turns),
            "model_calls": llm["calls"], "tool_calls": tools["calls"], "tool_calls_rejected": tools["rejected"] or 0,
            "evidence_steps": tools["evidence"] or 0, "tokens": llm["tokens"], "cost_usd": round(llm["cost"], 5),
            "model_latency_ms": llm["latency"], "escalated": case["status"] == "escalated"}
