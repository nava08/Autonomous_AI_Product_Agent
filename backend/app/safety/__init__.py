"""Safety layer: the ONLY code allowed to touch the sandbox's files, database and processes."""


class SandboxError(Exception):
    """An expected, explainable refusal or failure. The message is safe to show to the LLM."""
