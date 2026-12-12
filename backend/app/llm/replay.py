"""ReplayProvider: a deterministic stand-in for the LLM (the design's 'scripted provider').

It returns a fixed list of responses in order - hand-written in tests, or loaded from a
JSON recording. It proves that the loop, tools, guards and records work. It does NOT
prove that a real model makes good decisions; that is what live evaluation is for.
"""
import copy
import itertools
import json
from pathlib import Path

from app.llm.base import LLMError, LLMProvider, LLMResponse, ToolCall, Usage

_ids = itertools.count(1)


def call(name: str, arguments: dict | None = None, *, parse_error: str | None = None) -> ToolCall:
    """Build one tool call, e.g. call("read_logs", {"reason": "...", "pattern": "dialer"})."""
    return ToolCall(id=f"replay_{next(_ids)}", name=name,
                    arguments=None if parse_error else (arguments or {}), parse_error=parse_error)


def evidence_refs(messages: list[dict]) -> list[str]:
    """All evidence tags ([E12]) the tools have returned so far in this turn, oldest first."""
    import re
    return [ref for m in messages if m["role"] == "tool" for ref in re.findall(r"\[(E\d+)\]", m["content"])]


def reply(*calls: ToolCall, text: str | None = None, tokens: tuple[int, int] = (500, 50),
          cost: float | None = None) -> LLMResponse:
    """Build one model response containing the given tool calls."""
    return LLMResponse(tool_calls=list(calls), text=text, model="replay",
                       usage=Usage(input_tokens=tokens[0], output_tokens=tokens[1], cost_usd=cost))


class ReplayProvider(LLMProvider):
    name = "replay"
    model = "replay"

    def __init__(self, script: list):
        self.script = list(script)
        self.requests: list[dict] = []        # what the loop sent: lets tests check context and tool lists

    def chat(self, messages: list[dict], tools: list[dict], max_tokens: int) -> LLMResponse:
        self.requests.append({"messages": copy.deepcopy(messages), "tools": [t["name"] for t in tools],
                              "max_tokens": max_tokens})
        if not self.script:
            raise LLMError("malformed", "replay script exhausted")
        item = self.script.pop(0)
        if callable(item):                 # a step that depends on earlier tool results (e.g. cites E# ids)
            item = item(messages)
        if isinstance(item, Exception):
            raise item
        return item

    @classmethod
    def from_file(cls, path: str | Path) -> "ReplayProvider":
        """Recording format: [{"calls": [{"name": ..., "arguments": {...}}], "text": ...} | {"error": kind}, ...]"""
        script = []
        for item in json.loads(Path(path).read_text()):
            if "error" in item:
                script.append(LLMError(item["error"], item.get("message", "recorded error")))
            else:
                script.append(reply(*[call(c["name"], c.get("arguments")) for c in item.get("calls", [])],
                                    text=item.get("text")))
        return cls(script)
