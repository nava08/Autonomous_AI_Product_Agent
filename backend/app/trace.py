"""Agent execution trace (agent_steps) and evidence validation.

Every LLM call and tool call is stored as one step. Tool results are stored twice:
  * result_json    - structured, sanitized and size-bounded, so a reviewer can
                     independently check what the tool really returned;
  * result_excerpt - a short readable summary for the UI.
Evidence = successful 'read' tool steps (is_evidence = 1). Decisions must cite them.
"""
import json
import re

from app import config

# Key names are normalised (lower case, '-' -> '_') before matching, so
# "Access-Token", "access_token" and "ACCESS_TOKEN" are all caught.
SECRET_KEYS = {
    "api_key", "apikey", "x_api_key", "token", "api_token", "access_token", "refresh_token", "id_token",
    "password", "passwd", "secret", "client_secret", "private_key",
    "authorization", "proxy_authorization", "cookie", "set_cookie", "session", "session_id",
}
SECRET_KEY_SUFFIXES = ("_token", "_secret", "_password")   # e.g. x_user_token, db_password
SECRET_VALUE = re.compile(r"\b(sk-[A-Za-z0-9_\-]{8,}|tok-[A-Za-z0-9_\-]+)")
# "Bearer abc.def" / "Basic dXNlcjpwYXNz" inside free text, e.g. a logged HTTP header.
AUTH_SCHEME_VALUE = re.compile(r"\b(Bearer|Basic|Token)\s+[A-Za-z0-9._~+/=\-]+", re.IGNORECASE)


def _is_secret_key(key: str) -> bool:
    k = key.lower().replace("-", "_")
    return k in SECRET_KEYS or k.endswith(SECRET_KEY_SUFFIXES)


def redact_text(text: str) -> str:
    """Public: hide secrets in free text (used for anything shown to the model or stored)."""
    return _redact_text(text)


def _redact_text(text: str) -> str:
    text = AUTH_SCHEME_VALUE.sub(lambda m: f"{m.group(1)} [redacted]", text)
    return SECRET_VALUE.sub("[redacted]", text)


def sanitize(value, depth: int = 0):
    """Return a JSON-safe copy of value with secrets redacted and sizes bounded."""
    if depth >= config.TRACE_MAX_DEPTH:
        return "[truncated: too deep]"
    if isinstance(value, dict):
        out = {}
        for i, (key, val) in enumerate(value.items()):
            if i >= config.TRACE_MAX_ITEMS:
                out["_truncated_keys"] = len(value) - config.TRACE_MAX_ITEMS
                break
            key = str(key)
            out[key] = "[redacted]" if _is_secret_key(key) else sanitize(val, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        items = [sanitize(v, depth + 1) for v in value[: config.TRACE_MAX_ITEMS]]
        if len(value) > config.TRACE_MAX_ITEMS:
            items.append(f"[truncated: {len(value) - config.TRACE_MAX_ITEMS} more items]")
        return items
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = _redact_text(str(value))
    if len(text) > config.TRACE_MAX_STRING:
        text = text[: config.TRACE_MAX_STRING] + f"...[truncated {len(text) - config.TRACE_MAX_STRING} chars]"
    return text


def _excerpt(text: str | None) -> str | None:
    if text is None:
        return None
    text = _redact_text(text)
    limit = config.TRACE_EXCERPT_CHARS
    return text if len(text) <= limit else text[:limit] + "..."


def record_step(conn, *, case_id: int, turn_id: str, step_no: int, kind: str,
                tool_name: str | None = None, reason: str | None = None,
                args=None, result=None, excerpt: str | None = None,
                is_evidence: bool = False, ok: bool = True, error: str | None = None,
                provider: str | None = None, model: str | None = None,
                input_tokens: int | None = None, output_tokens: int | None = None,
                cost_usd: float | None = None, latency_ms: int | None = None) -> int:
    """Append one step to the trace and return its id (the evidence reference)."""
    cur = conn.execute(
        """INSERT INTO agent_steps
           (case_id, turn_id, step_no, kind, tool_name, reason, args_json, result_json, result_excerpt,
            is_evidence, ok, error, provider, model, input_tokens, output_tokens, cost_usd, latency_ms)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (case_id, turn_id, step_no, kind, tool_name, _excerpt(reason),
         json.dumps(sanitize(args)) if args is not None else None,
         json.dumps(sanitize(result)) if result is not None else None,
         _excerpt(excerpt),
         int(is_evidence and ok), int(ok), _excerpt(error),
         provider, model, input_tokens, output_tokens, cost_usd, latency_ms),
    )
    return cur.lastrowid


class InvalidEvidence(Exception):
    """Raised when a decision cites evidence that does not exist or is not usable."""


def parse_ref(ref) -> int:
    """Accept 12 or 'E12' (the tag shown to the LLM) and return 12."""
    text = str(ref).strip().upper().removeprefix("E")
    if not text.isdigit():
        raise InvalidEvidence(f"'{ref}' is not an evidence reference (expected e.g. E12)")
    return int(text)


def validate_evidence_refs(conn, case_id: int, refs, *, required: bool = True) -> list[int]:
    """Check that every cited reference is a successful evidence step OF THIS CASE.

    Returns the cleaned list of step ids, or raises InvalidEvidence explaining what is wrong.
    """
    ids = sorted({parse_ref(r) for r in (refs or [])})
    if required and not ids:
        raise InvalidEvidence("at least one evidence reference is required")
    problems = []
    for step_id in ids:
        row = conn.execute(
            "SELECT case_id, is_evidence, ok FROM agent_steps WHERE id = ?", (step_id,)
        ).fetchone()
        if row is None:
            problems.append(f"E{step_id} does not exist")
        elif row["case_id"] != case_id:
            problems.append(f"E{step_id} belongs to another case")
        elif not row["ok"]:
            problems.append(f"E{step_id} is a failed step")
        elif not row["is_evidence"]:
            problems.append(f"E{step_id} is not an evidence step")
    if problems:
        raise InvalidEvidence("; ".join(problems))
    return ids
