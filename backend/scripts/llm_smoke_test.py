"""Minimal live check of the LLM configuration (NOT the Stage 4 adapter).

Run from backend/:   python -m scripts.llm_smoke_test

It makes at most three small requests:
  1. GET  /key               -> is the API key accepted? (OpenRouter key-info endpoint)
  2. GET  /models            -> is the configured model listed and does it accept tools?
  3. POST /chat/completions  -> one tiny request with one tool; did the model call it with valid JSON?
The API key is read from configuration and never printed: every line of output
goes through the same redaction used for the agent trace.
"""
import json
import sys

import httpx

from app import config
from app.trace import sanitize

PROBE_TOOL = {
    "type": "function",
    "function": {
        "name": "get_dashboard_total",
        "description": "Get the dashboard's total collected amount for a date.",
        "parameters": {
            "type": "object",
            "properties": {"date": {"type": "string", "description": "Date as YYYY-MM-DD"}},
            "required": ["date"],
            "additionalProperties": False,
        },
    },
}


def say(line: str) -> None:
    print(sanitize({"l": line})["l"])          # redaction applies to everything printed


def _headers(s: config.LLMSettings) -> dict:
    h = {"Authorization": f"Bearer {s.api_key}", "Content-Type": "application/json"}
    if s.app_title:
        h["X-OpenRouter-Title"] = s.app_title
    if s.app_url:
        h["HTTP-Referer"] = s.app_url
    return h


def run(client: httpx.Client | None = None) -> int:
    s = config.llm_settings()
    say(f"config: {json.dumps(s.describe())}")
    if not s.is_configured():
        say("RESULT: FAIL - configuration incomplete (see problems above)")
        return 2
    client = client or httpx.Client(timeout=s.timeout_seconds)
    try:
        # 1. authentication
        r = client.get(f"{s.base_url}/key", headers=_headers(s))
        say(f"[1] auth check: HTTP {r.status_code}")
        if r.status_code in (401, 403):
            say(f"    error: {r.text[:300]}")
            say("RESULT: FAIL - the API key was rejected")
            return 1

        # 2. model availability
        r = client.get(f"{s.base_url}/models", headers=_headers(s))
        models = {m.get("id"): m for m in r.json().get("data", [])} if r.status_code == 200 else {}
        model = models.get(s.model)
        tools_ok = bool(model) and "tools" in (model.get("supported_parameters") or [])
        say(f"[2] model '{s.model}': {'listed' if model else 'NOT FOUND'}"
            f"{', supports tools' if tools_ok else ''} (HTTP {r.status_code})")
        if not model:
            say("RESULT: FAIL - model id not available on this provider")
            return 1

        # 3. one real tool call
        body = {
            "model": s.model, "temperature": 0, "max_tokens": 200,
            "messages": [{"role": "user", "content": "What was the dashboard total on 2026-12-05? Use the tool."}],
            "tools": [PROBE_TOOL],
        }
        if s.tool_choice_required:
            body["tool_choice"] = "required"
        r = client.post(f"{s.base_url}/chat/completions", headers=_headers(s), json=body)
        say(f"[3] chat completion with tool: HTTP {r.status_code}")
        if r.status_code != 200:
            say(f"    error: {r.text[:400]}")
            say("RESULT: FAIL - completion request failed"
                + (" (try LLM_TOOL_CHOICE_REQUIRED=false)" if "tool_choice" in r.text else ""))
            return 1
        data = r.json()
        message = (data.get("choices") or [{}])[0].get("message") or {}
        calls = message.get("tool_calls") or []
        usage = data.get("usage") or {}
        say(f"    served model: {data.get('model')}  tokens in/out: "
            f"{usage.get('prompt_tokens')}/{usage.get('completion_tokens')}")
        if not calls:
            say(f"    no tool call; text reply: {(message.get('content') or '')[:200]!r}")
            say("RESULT: FAIL - model answered without calling the tool")
            return 1
        fn = calls[0].get("function", {})
        raw_args = fn.get("arguments")
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except json.JSONDecodeError:
            say(f"    tool call with INVALID JSON arguments: {raw_args!r}")
            say("RESULT: FAIL - malformed tool arguments")
            return 1
        say(f"    tool call: {fn.get('name')}({json.dumps(args)})  id={calls[0].get('id')}")
        ok = fn.get("name") == "get_dashboard_total" and isinstance(args, dict) and args.get("date") == "2026-12-05"
        say("RESULT: PASS - key accepted, model available, valid tool call returned" if ok
            else "RESULT: FAIL - unexpected tool call")
        return 0 if ok else 1
    except httpx.HTTPError as exc:
        say(f"RESULT: FAIL - network error: {type(exc).__name__}: {exc}")
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(run())
