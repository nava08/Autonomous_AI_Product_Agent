"""Verify that the configured model supports what the agent loop needs - through the REAL adapter.

Run from backend/:   python -m scripts.llm_verify
Probes (each a tiny request; total cost well under $0.01 on claude-haiku-5.5):
  A. single tool call with valid JSON arguments
  B. tool_choice="required" accepted (if LLM_TOOL_CHOICE_REQUIRED=true)
  C. two-step round trip: send a tool result back (tool_call_id) -> the model makes a DIFFERENT next call
  D. several tool calls in one reply (informational: the loop runs at most 3 per reply either way)
Output is redacted; the API key is never printed. Exit code 0 only if A-C pass.
"""
import json
import sys

from app import config
from app.llm.base import LLMError
from app.llm.openai_compat import OpenAICompatibleProvider
from app.trace import redact_text

TOOLS = [
    {"name": "get_dashboard_total", "description": "Total shown on the dashboard for a date.",
     "parameters": {"type": "object", "properties": {"date": {"type": "string"}}, "required": ["date"],
                    "additionalProperties": False}},
    {"name": "get_settlement_total", "description": "Bank settlement total for a date.",
     "parameters": {"type": "object", "properties": {"date": {"type": "string"}}, "required": ["date"],
                    "additionalProperties": False}},
    {"name": "answer", "description": "Give the final answer to the user.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"],
                    "additionalProperties": False}},
]
SYSTEM = {"role": "system", "content": "You are a careful analyst. Act only by calling tools."}


def say(line: str) -> None:
    print(redact_text(line))


def run(provider: OpenAICompatibleProvider | None = None) -> int:
    s = config.llm_settings()
    say(f"model: {s.model}  provider: {s.provider}  tool_choice_required: {s.tool_choice_required}")
    if not s.is_configured():
        say(f"RESULT: FAIL - configuration incomplete: {s.problems()}")
        return 2
    p = provider or OpenAICompatibleProvider(s)
    results = {}
    try:
        user = {"role": "user", "content": "Compare the dashboard total with the bank settlement for 2026-12-05."}
        r1 = p.chat([SYSTEM, user], TOOLS, 300)
        c1 = r1.tool_calls[0] if r1.tool_calls else None
        results["A"] = bool(c1 and c1.arguments and not c1.parse_error and c1.name.startswith("get_"))
        results["B"] = results["A"] or not s.tool_choice_required        # an accepted request with tools
        say(f"[A] first call: {c1.name if c1 else None}({json.dumps(c1.arguments) if c1 else ''})  "
            f"-> {'PASS' if results['A'] else 'FAIL'}")
        say(f"[B] tool_choice='required' accepted -> {'PASS' if results['B'] else 'FAIL'}")
        say(f"[D] tool calls in first reply: {len(r1.tool_calls)} (informational)")
        if not results["A"]:
            raise LLMError("unsupported", "no usable first tool call")

        history = [SYSTEM, user, {"role": "assistant", "content": r1.text or "", "tool_calls": r1.tool_calls}]
        for c in r1.tool_calls:
            value = 12900 if c.name == "get_dashboard_total" else 10200
            history.append({"role": "tool", "tool_call_id": c.id, "content": json.dumps({"total": value})})
        r2 = p.chat(history, TOOLS, 300)
        c2 = r2.tool_calls[0] if r2.tool_calls else None
        first_names = {c.name for c in r1.tool_calls}
        results["C"] = bool(c2 and not c2.parse_error and (c2.name not in first_names or c2.name == "answer"))
        say(f"[C] after tool result: {c2.name if c2 else None}({json.dumps(c2.arguments) if c2 else ''})  "
            f"-> {'PASS' if results['C'] else 'FAIL'}")
        tokens = r1.usage.input_tokens + r1.usage.output_tokens + r2.usage.input_tokens + r2.usage.output_tokens
        say(f"tokens used: {tokens}  served model: {r2.model or r1.model}")
    except LLMError as exc:
        say(f"provider error: {exc.kind}: {exc.message}")
        if exc.kind == "unsupported" and s.tool_choice_required:
            say("hint: try LLM_TOOL_CHOICE_REQUIRED=false, or the fallback model anthropic/claude-sonnet-5.5")
    ok = all(results.get(k) for k in "ABC")
    say("RESULT: PASS - model is suitable for the agent loop" if ok else f"RESULT: FAIL - {results}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
