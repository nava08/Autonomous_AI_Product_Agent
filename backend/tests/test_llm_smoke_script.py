"""The live smoke-test script, exercised against fake HTTP responses (no network, no real key)."""
import json

import httpx
import pytest

from scripts import llm_smoke_test

FAKE_KEY = "sk-or-v1-FAKEKEYFORTESTS0123456789abcdef"
MODEL = "vendor/tool-model"


@pytest.fixture
def configured(monkeypatch):
    for k, v in {"LLM_PROVIDER": "openrouter", "LLM_API_KEY": FAKE_KEY, "LLM_MODEL": MODEL}.items():
        monkeypatch.setenv(k, v)


def fake_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def happy(request: httpx.Request) -> httpx.Response:
    assert request.headers["Authorization"] == f"Bearer {FAKE_KEY}"
    if request.url.path.endswith("/key"):
        return httpx.Response(200, json={"data": {"label": "x"}})
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": MODEL, "supported_parameters": ["tools", "tool_choice"]}]})
    body = json.loads(request.content)
    assert body["tool_choice"] == "required" and body["tools"][0]["function"]["name"] == "get_dashboard_total"
    return httpx.Response(200, json={"model": MODEL, "usage": {"prompt_tokens": 80, "completion_tokens": 20},
                                     "choices": [{"message": {"tool_calls": [{"id": "c1", "type": "function",
                                     "function": {"name": "get_dashboard_total", "arguments": '{"date": "2026-12-05"}'}}]}}]})


def test_pass_path_and_key_never_printed(configured, capsys):
    assert llm_smoke_test.run(fake_client(happy)) == 0
    out = capsys.readouterr().out
    assert "RESULT: PASS" in out and FAKE_KEY not in out


def test_rejected_key_error_body_is_redacted(configured, capsys):
    def reject(request):
        return httpx.Response(401, text=f'{{"error": "invalid key {FAKE_KEY}", "auth": "Bearer {FAKE_KEY}"}}')
    assert llm_smoke_test.run(fake_client(reject)) == 1
    out = capsys.readouterr().out
    assert "key was rejected" in out and FAKE_KEY not in out


@pytest.mark.parametrize("variant, message", [
    ("missing_model", "model id not available"),
    ("no_tool_call", "without calling the tool"),
    ("bad_json", "malformed tool arguments"),
])
def test_failure_modes(configured, capsys, variant, message):
    def handler(request):
        if request.url.path.endswith("/models") and variant == "missing_model":
            return httpx.Response(200, json={"data": []})
        if request.url.path.endswith("/chat/completions") and variant != "missing_model":
            msg = ({"content": "The total was 12900."} if variant == "no_tool_call" else
                   {"tool_calls": [{"id": "c", "function": {"name": "get_dashboard_total", "arguments": "{date:"}}]})
            return httpx.Response(200, json={"choices": [{"message": msg}]})
        return happy(request)
    assert llm_smoke_test.run(fake_client(handler)) == 1
    assert message in capsys.readouterr().out


def test_incomplete_configuration_stops_before_any_request(capsys):
    def boom(request):
        raise AssertionError("no request should be made")
    assert llm_smoke_test.run(fake_client(boom)) == 2


# --- scripts/llm_verify.py: the 4-probe check through the real adapter (fake HTTP) ----------
def _verify_handler(second_reply):
    replies = [
        {"tool_calls": [{"id": "a", "type": "function",
                         "function": {"name": "get_dashboard_total", "arguments": '{"date": "2026-12-05"}'}}]},
        second_reply,
    ]

    def handler(request):
        assert FAKE_KEY in request.headers["Authorization"]
        return httpx.Response(200, json={"model": MODEL, "choices": [{"message": replies.pop(0)}],
                                         "usage": {"prompt_tokens": 50, "completion_tokens": 10}})
    return handler


def _verify_provider(handler):
    from app import config
    from app.llm.openai_compat import OpenAICompatibleProvider
    return OpenAICompatibleProvider(config.llm_settings(), client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_verify_passes_on_a_two_step_round_trip(configured, capsys):
    from scripts import llm_verify
    second = {"tool_calls": [{"id": "b", "type": "function",
                              "function": {"name": "get_settlement_total", "arguments": '{"date": "2026-12-05"}'}}]}
    assert llm_verify.run(_verify_provider(_verify_handler(second))) == 0
    out = capsys.readouterr().out
    assert "RESULT: PASS" in out and FAKE_KEY not in out


def test_verify_fails_when_the_model_stops_using_tools(configured, capsys):
    from scripts import llm_verify
    assert llm_verify.run(_verify_provider(_verify_handler({"content": "The totals differ."}))) == 1
    assert "RESULT: FAIL" in capsys.readouterr().out
