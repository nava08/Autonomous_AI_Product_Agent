"""OpenAI-compatible adapter against fake HTTP responses: parsing, errors, retries, secrecy."""
import json

import httpx
import pytest

from app import config
from app.llm.base import LLMError
from app.llm.openai_compat import OpenAICompatibleProvider
from app.llm.providers import NotConfiguredProvider, get_provider
from app.llm.replay import ReplayProvider, call, reply

FAKE_KEY = "sk-or-v1-FAKEKEYFORTESTS0123456789abcdef"
TOOLS = [{"name": "read_logs", "description": "d", "parameters": {"type": "object", "properties": {}}}]
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]


def settings(**over):
    base = dict(provider="openrouter", model="anthropic/claude-haiku-5.5", base_url="https://openrouter.ai/api/v1",
                api_key=FAKE_KEY, tool_choice_required=True, timeout_seconds=5, max_output_tokens=1500)
    return config.LLMSettings(**{**base, **over})


def provider(handler, sleeps=None, **over):
    return OpenAICompatibleProvider(settings(**over), client=httpx.Client(transport=httpx.MockTransport(handler)),
                                    sleep=(sleeps.append if sleeps is not None else lambda s: None))


def ok(message, usage=None, model="anthropic/claude-haiku-5.5"):
    return httpx.Response(200, json={"model": model, "choices": [{"message": message, "finish_reason": "tool_calls"}],
                                     **({"usage": usage} if usage else {})})


def tool_message(arguments, call_id="c1", name="read_logs"):
    return {"tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]}


# --- request shape ------------------------------------------------------------------
def test_request_body_and_headers():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["Authorization"]
        return ok(tool_message('{"pattern": "x"}'))
    provider(handler).chat(MESSAGES, TOOLS, max_tokens=99999)
    body = seen["body"]
    assert seen["auth"] == f"Bearer {FAKE_KEY}"
    assert body["tool_choice"] == "required" and body["temperature"] == 0
    assert body["max_tokens"] == 1500                                   # capped by configuration
    assert body["tools"][0] == {"type": "function", "function": TOOLS[0]}


def test_tool_choice_can_be_disabled_and_history_is_converted():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return ok(tool_message("{}"))
    history = MESSAGES + [{"role": "assistant", "content": "", "tool_calls": [call("read_logs", {"pattern": "a"})]},
                          {"role": "tool", "tool_call_id": "replay_x", "content": "result"}]
    provider(handler, tool_choice_required=False).chat(history, TOOLS, 100)
    wire = seen["body"]["messages"]
    assert "tool_choice" not in seen["body"]
    assert json.loads(wire[2]["tool_calls"][0]["function"]["arguments"]) == {"pattern": "a"}
    assert wire[3] == {"role": "tool", "tool_call_id": "replay_x", "content": "result"}


# --- parsing variants -------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected, problem", [
    ('{"pattern": "dialer"}', {"pattern": "dialer"}, None),         # JSON string (standard)
    ({"pattern": "dialer"}, {"pattern": "dialer"}, None),           # already an object
    ("", {}, None),                                                 # empty
    (None, {}, None),
    ('{"pattern": ', None, "not valid JSON"),                       # truncated JSON
    ('["a", "b"]', None, "must be a JSON object"),
])
def test_argument_parsing(raw, expected, problem):
    r = provider(lambda req: ok(tool_message(raw))).chat(MESSAGES, TOOLS, 100)
    c = r.tool_calls[0]
    assert c.arguments == expected
    assert (problem in c.parse_error) if problem else c.parse_error is None


def test_missing_ids_usage_and_text_parts():
    msg = {"content": [{"type": "text", "text": "thinking "}, {"type": "text", "text": "aloud"}],
           "tool_calls": [{"function": {"name": "read_logs", "arguments": "{}"}}]}
    r = provider(lambda req: ok(msg)).chat(MESSAGES, TOOLS, 100)
    assert r.tool_calls[0].id.startswith("call_0_")                 # id generated
    assert r.text == "thinking aloud"
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.cost_usd) == (0, 0, None)


def test_usage_and_cost_reported():
    r = provider(lambda req: ok(tool_message("{}"), usage={"prompt_tokens": 120, "completion_tokens": 30,
                                                           "cost": 0.0002})).chat(MESSAGES, TOOLS, 100)
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.cost_usd) == (120, 30, 0.0002)


def test_text_only_reply_has_no_tool_calls():
    r = provider(lambda req: ok({"content": "Here is my answer."})).chat(MESSAGES, TOOLS, 100)
    assert r.tool_calls == [] and r.text == "Here is my answer."


@pytest.mark.parametrize("response, kind", [
    (httpx.Response(200, text="<html>oops</html>"), "malformed"),
    (httpx.Response(200, json={"choices": []}), "malformed"),
    (httpx.Response(200, json=["not", "an", "object"]), "malformed"),
    (httpx.Response(200, json={"error": {"code": 402, "message": "Insufficient credits"}}), "quota"),
])
def test_malformed_and_error_bodies(response, kind):
    with pytest.raises(LLMError) as err:
        provider(lambda req: response).chat(MESSAGES, TOOLS, 100)
    assert err.value.kind == kind


# --- errors and retries -------------------------------------------------------------------
@pytest.mark.parametrize("status, body, kind", [
    (401, f'{{"error": "bad key {FAKE_KEY}"}}', "auth"),
    (403, "forbidden", "auth"),
    (402, "insufficient credits", "quota"),
    (400, "No endpoints found that support tool use", "unsupported"),
    (404, "model not found", "unsupported"),
    (400, "max_tokens too large", "bad_request"),
])
def test_non_retryable_errors_fail_immediately(status, body, kind):
    attempts = []

    def handler(request):
        attempts.append(1)
        return httpx.Response(status, text=body)
    with pytest.raises(LLMError) as err:
        provider(handler).chat(MESSAGES, TOOLS, 100)
    assert err.value.kind == kind and len(attempts) == 1
    assert FAKE_KEY not in str(err.value)                              # key never echoed


@pytest.mark.parametrize("failure", ["429", "503", "timeout", "network"])
def test_retryable_errors_are_retried_with_bounded_backoff(failure):
    attempts, sleeps = [], []

    def handler(request):
        attempts.append(1)
        if failure == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if failure == "network":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(int(failure), text="busy")
    with pytest.raises(LLMError) as err:
        provider(handler, sleeps=sleeps).chat(MESSAGES, TOOLS, 100)
    assert len(attempts) == 1 + config.LLM_MAX_RETRIES == 3
    assert sleeps == list(config.LLM_RETRY_BACKOFF_SECONDS)
    assert err.value.retryable


def test_retry_then_success():
    responses = [httpx.Response(503, text="busy"), ok(tool_message("{}"))]
    r = provider(lambda req: responses.pop(0)).chat(MESSAGES, TOOLS, 100)
    assert r.tool_calls[0].name == "read_logs"


# --- provider selection ---------------------------------------------------------------------
def test_not_configured_provider_fails_clearly():
    p = get_provider()
    assert isinstance(p, NotConfiguredProvider)
    with pytest.raises(LLMError) as err:
        p.chat(MESSAGES, TOOLS, 100)
    assert err.value.kind == "not_configured" and "LLM_PROVIDER is not set" in err.value.message


def test_configured_settings_give_the_openrouter_adapter(monkeypatch):
    for k, v in {"LLM_PROVIDER": "openrouter", "LLM_API_KEY": FAKE_KEY, "LLM_MODEL": "m/x"}.items():
        monkeypatch.setenv(k, v)
    p = get_provider()
    assert isinstance(p, OpenAICompatibleProvider) and p.model == "m/x"
    assert FAKE_KEY not in repr(vars(p)["settings"])


def test_replay_provider_is_deterministic_and_records_requests(use_provider):
    p = use_provider(ReplayProvider([reply(call("read_logs", {"pattern": "x"})), LLMError("timeout", "t")]))
    assert get_provider() is p
    assert p.chat(MESSAGES, TOOLS, 10).tool_calls[0].name == "read_logs"
    with pytest.raises(LLMError):
        p.chat(MESSAGES, TOOLS, 10)
    with pytest.raises(LLMError, match="exhausted"):
        p.chat(MESSAGES, TOOLS, 10)
    assert p.requests[0]["tools"] == ["read_logs"]
