"""The provider-neutral language the agent loop speaks. Adapters translate to and from it.

Messages are plain dicts:
    {"role": "system" | "user" | "assistant" | "tool", "content": str,
     "tool_calls": [ToolCall, ...]   (assistant only),
     "tool_call_id": str             (tool only)}
Tools are the dicts produced by Tool.schema(): {"name", "description", "parameters"}.
"""
from dataclasses import dataclass, field

# Error kinds the loop knows how to handle.
NOT_CONFIGURED = "not_configured"   # no key/model: fail clearly, never fake an answer
AUTH = "auth"                       # 401/403: key rejected
QUOTA = "quota"                     # 402: no credits left
RATE_LIMITED = "rate_limited"       # 429 (retried)
TIMEOUT = "timeout"                 # (retried)
SERVER = "server"                   # 5xx / network error (retried)
UNSUPPORTED = "unsupported"         # model/endpoint can't do tool calling
BAD_REQUEST = "bad_request"         # other 4xx
MALFORMED = "malformed"             # response we could not understand


class LLMError(Exception):
    def __init__(self, kind: str, message: str, retryable: bool = False):
        super().__init__(f"{kind}: {message}")
        self.kind, self.message, self.retryable = kind, message, retryable


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict | None              # None when the model sent arguments we could not parse
    parse_error: str | None = None      # why parsing failed (shown back to the model)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None       # reported by the provider, if it does


@dataclass
class LLMResponse:
    tool_calls: list[ToolCall] = field(default_factory=list)
    text: str | None = None
    usage: Usage = field(default_factory=Usage)
    model: str | None = None
    finish_reason: str | None = None


class LLMProvider:
    """Every provider implements chat(). The loop never knows which one it is talking to."""
    name = "base"
    model = ""

    def chat(self, messages: list[dict], tools: list[dict], max_tokens: int) -> LLMResponse:
        raise NotImplementedError
