"""The agent loop: one function, run_turn(), with hard limits on everything.

One turn = the agent working on one case until it calls respond_to_user, or a limit stops it.

  for each step (max MAX_STEPS_PER_TURN):
      check the token and cost budgets            -> exhausted: escalate with an explanation
      ask the model (only tools allowed in this phase are offered)
      no tool call?                               -> one correction, then the turn fails safely
      run up to MAX_TOOL_CALLS_PER_RESPONSE calls through execute_tool()
          (argument validation, agent authorization, phase gate and tracing all happen there)
      respond_to_user succeeded                   -> turn completed
      MAX_TOOL_ERRORS_IN_ROW errors / tool-call budget used up -> escalate
  steps used up                                   -> escalate with an explanation

Provider errors (after the adapter's bounded retries) end the turn as 'failed': the case and the
user's messages are untouched, agent_status='failed', and the turn can be retried.
"""
import json
import threading
import time
import uuid
from dataclasses import dataclass, field

from app import config
from app.agent.context import build_context
from app.audit import log_action
from app.db import get_conn
from app.llm.base import MALFORMED, LLMError, LLMResponse
from app.llm.providers import estimate_cost, get_provider
from app.permissions import AGENT_ACTOR
from app.tools.registry import ToolContext, execute_tool, tools_for_status
from app.trace import record_step, redact_text
from app.workflow import escalate

CORRECTION = ("[system]: Your last reply did not call a tool. You must act only through tools. "
              "To talk to the user, call respond_to_user.")


class AgentBusy(Exception):
    """Another turn is already running for this case."""


@dataclass
class TurnResult:
    status: str                       # completed | failed | escalated | skipped
    turn_id: str
    reply: str | None = None
    error: str | None = None
    steps: int = 0
    tool_calls: int = 0
    tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class _Turn:
    case_id: int
    initiator: dict
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    steps: int = 0
    tool_calls: int = 0
    tokens: int = 0
    cost: float = 0.0
    corrections: int = 0
    errors_in_row: int = 0
    tool_budget_hit: bool = False

    def result(self, status, reply=None, error=None) -> TurnResult:
        return TurnResult(status, self.turn_id, reply, error, self.steps, self.tool_calls, self.tokens, round(self.cost, 6))


# --- one turn per case at a time --------------------------------------------------------
_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(case_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(case_id, threading.Lock())


def run_turn(case_id: int, initiator: dict) -> TurnResult:
    lock = _lock_for(case_id)
    if not lock.acquire(blocking=False):
        raise AgentBusy(f"the agent is already working on case {case_id}")
    try:
        return _run(_Turn(case_id, initiator))
    finally:
        lock.release()


# --- the loop ------------------------------------------------------------------------------
def _run(turn: _Turn) -> TurnResult:
    with get_conn() as conn:
        case = conn.execute("SELECT status FROM cases WHERE id = ?", (turn.case_id,)).fetchone()
        if case is None:
            raise ValueError(f"case {turn.case_id} does not exist")
        if case["status"] == "closed":
            conn.execute("UPDATE cases SET agent_status = 'idle' WHERE id = ?", (turn.case_id,))
            return turn.result("skipped", error="case is closed")
        conn.execute("UPDATE cases SET agent_status = 'running', agent_error = NULL WHERE id = ?", (turn.case_id,))
        used = conn.execute("SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM agent_steps "
                            "WHERE case_id = ? AND kind = 'llm'", (turn.case_id,)).fetchone()[0]
    if used >= config.MAX_TOKENS_PER_CASE:
        return _escalate(turn, f"the case has used its total token budget ({config.MAX_TOKENS_PER_CASE:,} tokens)")

    provider = get_provider()
    settings = config.llm_settings()
    this_turn: list[dict] = []                     # assistant + tool messages produced during this turn

    for step_no in range(1, config.MAX_STEPS_PER_TURN + 1):
        remaining = config.MAX_TOKENS_PER_TURN - turn.tokens
        if remaining <= 0:
            return _escalate(turn, f"this turn used its token budget ({config.MAX_TOKENS_PER_TURN:,} tokens)")
        if turn.cost >= config.MAX_COST_PER_TURN_USD:
            return _escalate(turn, f"this turn used its cost budget (${config.MAX_COST_PER_TURN_USD})")

        with get_conn() as conn:
            status = conn.execute("SELECT status FROM cases WHERE id = ?", (turn.case_id,)).fetchone()["status"]
        tools = tools_for_status(status)
        turn.steps = step_no

        started = time.monotonic()
        try:
            response = provider.chat(build_context(turn.case_id) + this_turn, [t.schema() for t in tools],
                                     max_tokens=min(settings.max_output_tokens, remaining))
        except LLMError as exc:
            _record_llm(turn, step_no, provider, tools, None, started, error=f"{exc.kind}: {exc.message}")
            return _fail(turn, exc.kind, exc.message)
        _record_llm(turn, step_no, provider, tools, response, started)

        if not response.tool_calls:                # the model must act through tools
            turn.corrections += 1
            if turn.corrections > config.MAX_FORMAT_CORRECTIONS:
                return _fail(turn, MALFORMED, "the model repeatedly replied without calling a tool")
            this_turn += [{"role": "assistant", "content": response.text or ""},
                          {"role": "user", "content": CORRECTION}]
            continue

        this_turn.append({"role": "assistant", "content": response.text or "", "tool_calls": response.tool_calls})
        reply = None
        for index, call in enumerate(response.tool_calls):
            outcome = _handle_call(turn, step_no, index, call, done=reply is not None)
            this_turn.append({"role": "tool", "tool_call_id": call.id, "content": outcome["content"]})
            if outcome.get("reply") is not None:
                reply = outcome["reply"]

        if reply is not None:
            return _complete(turn, reply)
        if turn.errors_in_row >= config.MAX_TOOL_ERRORS_IN_ROW:
            return _escalate(turn, f"{config.MAX_TOOL_ERRORS_IN_ROW} tool errors in a row")
        if turn.tool_budget_hit:
            return _escalate(turn, f"this turn used its tool-call budget ({config.MAX_TOOL_CALLS_PER_TURN} calls)")

    return _escalate(turn, f"the investigation needed more than {config.MAX_STEPS_PER_TURN} steps in one turn")


def _handle_call(turn: _Turn, step_no: int, index: int, call, done: bool) -> dict:
    """Run (or refuse) one tool call. Every call gets an answer, so the model's history stays valid."""
    if done:
        return {"content": _as_text({"ok": False, "error": "skipped: the turn already ended with respond_to_user"})}
    if index >= config.MAX_TOOL_CALLS_PER_RESPONSE:
        return {"content": _as_text({"ok": False, "error": f"refused: at most {config.MAX_TOOL_CALLS_PER_RESPONSE} "
                                                           "tool calls per reply"})}
    if turn.tool_calls >= config.MAX_TOOL_CALLS_PER_TURN:
        turn.tool_budget_hit = True
        return {"content": _as_text({"ok": False, "error": "refused: tool-call budget for this turn is used up"})}

    turn.tool_calls += 1
    if call.parse_error:                           # malformed JSON from the model: never executed
        error = f"malformed arguments for '{call.name}': {call.parse_error}"
        with get_conn() as conn:
            record_step(conn, case_id=turn.case_id, turn_id=turn.turn_id, step_no=step_no, kind="tool",
                        tool_name=call.name or "unknown", ok=False, error=error)
        turn.errors_in_row += 1
        return {"content": _as_text({"ok": False, "error": error})}

    result = execute_tool(ToolContext(turn.case_id, turn.turn_id, step_no, turn.initiator), call.name, call.arguments)
    turn.errors_in_row = 0 if result.get("ok") else turn.errors_in_row + 1
    outcome = {"content": _as_text(result)}
    if result.get("ok") and call.name == "respond_to_user":
        outcome["reply"] = call.arguments.get("message", "")
    return outcome


def _as_text(result: dict) -> str:
    """Tool result as shown to the model: evidence tag first, then compact JSON, redacted and length-limited."""
    payload = {k: result[k] for k in ("ok", "result", "error") if k in result}
    text = json.dumps(payload, default=str, ensure_ascii=False)
    if result.get("evidence_ref"):
        text = f"[{result['evidence_ref']}] " + text
    text = redact_text(text)
    limit = config.TOOL_RESULT_CHARS
    return text if len(text) <= limit else text[:limit] + " ...[truncated]"


# --- recording and endings ----------------------------------------------------------------
def _record_llm(turn: _Turn, step_no, provider, tools, response: LLMResponse | None, started, error=None):
    latency = int((time.monotonic() - started) * 1000)
    tokens_in = response.usage.input_tokens if response else 0
    tokens_out = response.usage.output_tokens if response else 0
    cost = 0.0
    if response:
        cost = response.usage.cost_usd if response.usage.cost_usd is not None else estimate_cost(tokens_in, tokens_out)
    turn.tokens += tokens_in + tokens_out
    turn.cost += cost
    summary = None
    if response:
        names = [c.name for c in response.tool_calls]
        summary = f"called {', '.join(names)}" if names else "no tool call"
    with get_conn() as conn:
        record_step(conn, case_id=turn.case_id, turn_id=turn.turn_id, step_no=step_no, kind="llm",
                    args={"tools_offered": [t.name for t in tools]},
                    result={"tool_calls": [{"name": c.name, "arguments": c.arguments, "parse_error": c.parse_error}
                                           for c in response.tool_calls],
                            "text": (response.text or "")[:500], "finish_reason": response.finish_reason}
                    if response else None,
                    excerpt=summary, ok=response is not None, error=error,
                    provider=provider.name, model=(response.model if response and response.model else provider.model),
                    input_tokens=tokens_in, output_tokens=tokens_out, cost_usd=cost, latency_ms=latency)


def _stats(turn: _Turn) -> dict:
    return {"turn_id": turn.turn_id, "steps": turn.steps, "tool_calls": turn.tool_calls,
            "tokens": turn.tokens, "cost_usd": round(turn.cost, 6)}


def _complete(turn: _Turn, reply: str) -> TurnResult:
    with get_conn() as conn:
        conn.execute("UPDATE cases SET agent_status = 'idle', agent_error = NULL WHERE id = ?", (turn.case_id,))
        log_action(conn, AGENT_ACTOR, "agent_turn_completed", _stats(turn), turn.case_id)
    return turn.result("completed", reply=reply)


def _fail(turn: _Turn, kind: str, message: str) -> TurnResult:
    """Provider or format failure: keep everything, mark the turn failed so it can be retried."""
    error = redact_text(f"{kind}: {message}")[:500]
    with get_conn() as conn:
        conn.execute("UPDATE cases SET agent_status = 'failed', agent_error = ? WHERE id = ?", (error, turn.case_id))
        log_action(conn, AGENT_ACTOR, "agent_turn_failed", {**_stats(turn), "error": error}, turn.case_id)
    return turn.result("failed", error=error)


def _escalate(turn: _Turn, reason: str) -> TurnResult:
    """A limit was reached: hand the case to an engineer and tell the user clearly why."""
    with get_conn() as conn:
        case = conn.execute("SELECT status FROM cases WHERE id = ?", (turn.case_id,)).fetchone()
        evidence = [f"E{r['id']}" for r in conn.execute(
            "SELECT id FROM agent_steps WHERE case_id = ? AND is_evidence = 1 ORDER BY id DESC LIMIT 10",
            (turn.case_id,)).fetchall()]
        ticket_note = ""
        if case["status"] not in ("escalated", "closed"):
            ticket_id = escalate(conn, turn.case_id,
                                 f"Agent stopped automatically: {reason}. Turn stats: {_stats(turn)}. "
                                 f"Recent evidence: {', '.join(evidence) or 'none'}.", "system")
            ticket_note = f" (ticket #{ticket_id})"
        message = (f"I couldn't finish this automatically: {reason}. I've handed the case to an engineer"
                   f"{ticket_note} together with everything I found so far, so nothing is lost. "
                   "You'll be notified about progress.")
        conn.execute("INSERT INTO messages (case_id, author_type, content) VALUES (?, 'agent', ?)",
                     (turn.case_id, message))
        conn.execute("UPDATE cases SET agent_status = 'idle', agent_error = NULL WHERE id = ?", (turn.case_id,))
        log_action(conn, "system", "agent_turn_escalated", {**_stats(turn), "reason": reason}, turn.case_id)
    return turn.result("escalated", reply=message, error=reason)
