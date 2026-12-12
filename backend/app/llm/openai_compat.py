"""OpenAI-compatible chat-completions adapter (used for OpenRouter).

Defensive by design - compatible servers do not all behave the same:
  * arguments may arrive as a JSON string, an object, empty, or invalid JSON;
  * tool-call ids may be missing; usage/cost may be missing;
  * errors may come as HTTP status codes OR as a 200 response with an "error" body.
Retries (bounded): rate limits, server errors, timeouts - LLM_MAX_RETRIES times with backoff.
The API key is only placed in the Authorization header; headers are never logged, and
every error message is redacted before it leaves this module.
"""
import json
import time
import uuid

import httpx

from app import config
from app.llm.base import (AUTH, BAD_REQUEST, MALFORMED, QUOTA, RATE_LIMITED, SERVER, TIMEOUT, UNSUPPORTED,
                          LLMError, LLMProvider, LLMResponse, ToolCall, Usage)
from app.trace import sanitize


def _clean(text: str, limit: int = 300) -> str:
    return sanitize({"t": (text or "")[:limit]})["t"]


class OpenAICompatibleProvider(LLMProvider):
    def __init__(self, settings: config.LLMSettings, client: httpx.Client | None = None, sleep=time.sleep):
        self.settings = settings
        self.name = settings.provider
        self.model = settings.model
        self._client = client or httpx.Client(timeout=settings.timeout_seconds)
        self._sleep = sleep

    # --- request -------------------------------------------------------------------
    def chat(self, messages: list[dict], tools: list[dict], max_tokens: int) -> LLMResponse:
        body = {
            "model": self.settings.model,
            "temperature": 0,
            "max_tokens": max(1, min(max_tokens, self.settings.max_output_tokens)),
            "messages": [self._to_wire(m) for m in messages],
        }
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
            if self.settings.tool_choice_required:
                body["tool_choice"] = "required"

        last_error = None
        for attempt in range(config.LLM_MAX_RETRIES + 1):
            try:
                response = self._client.post(f"{self.settings.base_url}/chat/completions",
                                             headers=self._headers(), json=body)
            except httpx.TimeoutException:
                last_error = LLMError(TIMEOUT, f"no response within {self.settings.timeout_seconds}s", retryable=True)
            except httpx.HTTPError as exc:
                last_error = LLMError(SERVER, f"network error ({type(exc).__name__})", retryable=True)
            else:
                if response.status_code == 200:
                    return self._parse(response)        # may raise a non-retryable LLMError
                last_error = self._http_error(response.status_code, response.text)
            if not last_error.retryable or attempt == config.LLM_MAX_RETRIES:
                raise last_error
            backoff = config.LLM_RETRY_BACKOFF_SECONDS
            self._sleep(backoff[min(attempt, len(backoff) - 1)])
        raise last_error  # pragma: no cover

    def _headers(self) -> dict:
        h = {"Authorization": f"Bearer {self.settings.api_key}", "Content-Type": "application/json"}
        if self.settings.app_title:
            h["X-OpenRouter-Title"] = self.settings.app_title
        if self.settings.app_url:
            h["HTTP-Referer"] = self.settings.app_url
        return h

    @staticmethod
    def _to_wire(m: dict) -> dict:
        if m["role"] == "assistant" and m.get("tool_calls"):
            return {"role": "assistant", "content": m.get("content") or "",
                    "tool_calls": [{"id": c.id, "type": "function",
                                    "function": {"name": c.name, "arguments": json.dumps(c.arguments or {})}}
                                   for c in m["tool_calls"]]}
        if m["role"] == "tool":
            return {"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]}
        return {"role": m["role"], "content": m["content"]}

    # --- errors --------------------------------------------------------------------
    @staticmethod
    def _http_error(status: int, text: str) -> LLMError:
        detail = _clean(text)
        lowered = (text or "").lower()
        if status in (401, 403):
            return LLMError(AUTH, f"API key rejected (HTTP {status})")      # never echo the body: it may quote the key
        if status == 402:
            return LLMError(QUOTA, "no credits left on the provider account (HTTP 402)")
        if status == 429:
            return LLMError(RATE_LIMITED, "rate limited (HTTP 429)", retryable=True)
        if status in (408,) or status >= 500:
            return LLMError(SERVER, f"provider error (HTTP {status}): {detail}", retryable=True)
        if "tool" in lowered and status in (400, 404):
            return LLMError(UNSUPPORTED, f"model/endpoint does not support this tool request (HTTP {status}): {detail}")
        if status == 404:
            return LLMError(UNSUPPORTED, f"model not found (HTTP 404): {detail}")
        return LLMError(BAD_REQUEST, f"request rejected (HTTP {status}): {detail}")

    # --- response ------------------------------------------------------------------
    def _parse(self, response: httpx.Response) -> LLMResponse:
        try:
            data = response.json()
        except ValueError:
            raise LLMError(MALFORMED, "response is not JSON") from None
        if not isinstance(data, dict):
            raise LLMError(MALFORMED, "response is not a JSON object")
        if data.get("error"):                         # some servers report errors with HTTP 200
            err = data["error"] if isinstance(data["error"], dict) else {"message": str(data["error"])}
            code = err.get("code") if isinstance(err.get("code"), int) else 500
            raise self._http_error(code, str(err.get("message", "")))
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMError(MALFORMED, "response has no choices")
        message = choices[0].get("message") or {}

        calls = []
        for i, raw in enumerate(message.get("tool_calls") or []):
            fn = (raw or {}).get("function") or {}
            name = fn.get("name") or ""
            args, problem = self._parse_arguments(fn.get("arguments"))
            calls.append(ToolCall(id=raw.get("id") or f"call_{i}_{uuid.uuid4().hex[:8]}",
                                  name=name, arguments=args, parse_error=problem))

        usage = data.get("usage") or {}
        return LLMResponse(
            tool_calls=calls,
            text=self._text(message.get("content")),
            usage=Usage(input_tokens=int(usage.get("prompt_tokens") or 0),
                        output_tokens=int(usage.get("completion_tokens") or 0),
                        cost_usd=usage.get("cost") if isinstance(usage.get("cost"), (int, float)) else None),
            model=data.get("model"),
            finish_reason=choices[0].get("finish_reason"),
        )

    @staticmethod
    def _parse_arguments(raw) -> tuple[dict | None, str | None]:
        if raw is None or raw == "":
            return {}, None
        if isinstance(raw, dict):
            return raw, None
        if isinstance(raw, str):
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                return None, f"arguments are not valid JSON ({exc.msg})"
            if isinstance(value, dict):
                return value, None
            return None, "arguments must be a JSON object"
        return None, f"unexpected arguments type {type(raw).__name__}"

    @staticmethod
    def _text(content) -> str | None:
        if isinstance(content, str):
            return content or None
        if isinstance(content, list):                 # some servers return content parts
            parts = [p.get("text", "") for p in content if isinstance(p, dict)]
            return "".join(parts) or None
        return None
