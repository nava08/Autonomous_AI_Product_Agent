"""The tool registry and the ONE executor every agent tool call goes through.

execute_tool() order of checks:
  1. the tool exists                 -> unknown names are rejected
  2. arguments are valid             -> Pydantic model (types, ranges, no extra fields)
  3. agent authorization             -> capability + same case + initiator's case access
  4. phase gate                      -> tool allowed in the case's current status
  5. run the handler                 -> which only uses the safety layer
  6. record the step in agent_steps  -> always, success or failure
Successful calls of evidence tools (all read tools, and attempt_fix) are returned to the LLM as 'E<step id>'.
"""
from dataclasses import dataclass

from pydantic import ValidationError

from app.audit import log_action
from app.db import get_conn
from app.permissions import AGENT_ACTOR, AgentNotAuthorized, authorize_agent
from app.safety import SandboxError
from app.tools import case_tools, fix_tools, investigate_tools, prd_tools
from app.tools.base import Tool, ToolError
from app.trace import record_step

TOOLS: dict[str, Tool] = {t.name: t for t in case_tools.TOOLS + investigate_tools.TOOLS + fix_tools.TOOLS + prd_tools.TOOLS}


def tools_for_status(status: str) -> list[Tool]:
    """Only the tools allowed in this phase are shown to the LLM."""
    return [t for t in TOOLS.values() if status in t.allowed_statuses]


@dataclass
class ToolContext:
    case_id: int        # the case this agent turn is working on
    turn_id: str
    step_no: int
    initiator: dict     # the human whose event started the turn: {"id", "role"}


def execute_tool(ctx: ToolContext, name: str, raw_args: dict) -> dict:
    """Validate, authorize and run one tool call; always leave a trace step."""
    with get_conn() as conn:
        case = conn.execute("SELECT * FROM cases WHERE id = ?", (ctx.case_id,)).fetchone()
        if case is None:
            return {"ok": False, "error": f"case {ctx.case_id} does not exist"}
        case = dict(case)

        tool = TOOLS.get(name)
        reason = raw_args.get("reason") if isinstance(raw_args, dict) else None
        try:
            if tool is None:
                raise ToolError(f"unknown tool '{name}'")
            args = tool.args_model.model_validate(raw_args)
            authorize_agent(tool.permission, case, ctx.case_id, ctx.initiator)
            if case["status"] not in tool.allowed_statuses:
                raise ToolError(f"'{name}' is not available while the case is '{case['status']}'")
            result, summary = tool.handler(args, ctx)
        except (ValidationError, AgentNotAuthorized, ToolError, SandboxError) as exc:
            error = _short_error(exc)
            if isinstance(exc, AgentNotAuthorized):
                log_action(conn, AGENT_ACTOR, "agent_action_denied", {"tool": name, "error": error}, ctx.case_id)
            step_id = _record(conn, ctx, name, reason, raw_args, ok=False, error=error)
            return {"ok": False, "step_id": step_id, "error": error}
        except Exception as exc:  # unexpected bug: keep the agent alive, hide internals from the LLM
            step_id = _record(conn, ctx, name, reason, raw_args, ok=False,
                              error=f"internal error ({type(exc).__name__})")
            return {"ok": False, "step_id": step_id, "error": "internal tool error"}

        is_evidence = tool.evidence
        step_id = _record(conn, ctx, name, args.reason, args.model_dump(), ok=True,
                          result=result, excerpt=summary, is_evidence=is_evidence)
        return {"ok": True, "step_id": step_id,
                "evidence_ref": f"E{step_id}" if is_evidence else None, "result": result}


def _record(conn, ctx, name, reason, args, *, ok, error=None, result=None, excerpt=None, is_evidence=False):
    return record_step(conn, case_id=ctx.case_id, turn_id=ctx.turn_id, step_no=ctx.step_no, kind="tool",
                       tool_name=name or "unknown", reason=reason, args=args, result=result,
                       excerpt=excerpt, is_evidence=is_evidence, ok=ok, error=error)


def _short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in exc.errors()[:5]]
        return "invalid arguments: " + "; ".join(parts)
    return str(exc)
