"""Choose the provider. The agent loop only ever calls get_provider()."""
from app import config
from app.llm.base import NOT_CONFIGURED, LLMError, LLMProvider, LLMResponse
from app.llm.openai_compat import OpenAICompatibleProvider

_override: LLMProvider | None = None      # set by tests (ReplayProvider); never by API requests


class NotConfiguredProvider(LLMProvider):
    name = "not_configured"

    def __init__(self, problems: list[str]):
        self.problems = problems

    def chat(self, messages, tools, max_tokens) -> LLMResponse:
        raise LLMError(NOT_CONFIGURED, "; ".join(self.problems) or "LLM provider not configured")


def get_provider() -> LLMProvider:
    if _override is not None:
        return _override
    settings = config.llm_settings()
    if not settings.is_configured():
        return NotConfiguredProvider(settings.problems())
    return OpenAICompatibleProvider(settings)


def estimate_cost(input_tokens: int, output_tokens: int) -> float:
    """Used when the provider does not report cost: configured price x tokens."""
    s = config.llm_settings()
    return (input_tokens * s.input_cost_per_m + output_tokens * s.output_cost_per_m) / 1_000_000
