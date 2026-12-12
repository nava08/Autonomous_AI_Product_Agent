import json
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "calling_rules.json"


def load_rules() -> dict:
    return json.loads(RULES_PATH.read_text())


def can_call(hhmm: str) -> dict:
    """Whether an agent may place a collection call at local IST time hh:mm.

    Calls are allowed from window_start (inclusive) to window_end (exclusive).
    This restriction is intentional (compliance policy), not a defect.
    """
    rules = load_rules()
    allowed = rules["window_start"] <= hhmm < rules["window_end"]
    reason = ("within calling window" if allowed else
              f"outside calling window {rules['window_start']}-{rules['window_end']} (policy {rules['policy']})")
    return {"time": hhmm, "allowed": allowed, "reason": reason}
