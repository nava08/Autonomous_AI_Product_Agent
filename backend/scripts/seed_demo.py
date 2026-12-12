"""Reset and fill the demo database with the five scenarios, mid-flow, for a UI walkthrough.

Run from backend/:   python -m scripts.seed_demo
Model decisions are SCRIPTED (replay) so the demo works without an API key; every case title starts
with "[Replay demo]" so nobody mistakes it for live AI output. New cases you create in the UI use the
real model if LLM_* is configured.
State after seeding:
  S1 bug fixed on a branch -> PR waits for an engineer (log in as Dev)
  S2 PRD v2 waits for PM approval (Arjun or Meera)
  S3 'bug -> intended behaviour' waits for PM approval
  S4 PRD approved, ticket created, Meera's PDF request waits as a conflict (Arjun decides; Meera can't)
  S5 first fix failed and was rolled back, second fix -> PR waits for an engineer
"""
import sys

from app.sandbox_ops import reset_sandbox
from app.seed import reset_database
from eval.runner import run_scenario
from eval.scenarios import SCENARIOS

PREFIX = "[Replay demo] "


def main() -> int:
    reset_database()
    reset_sandbox()
    for scenario in SCENARIOS:
        result = run_scenario(scenario, mode="replay", demo=True, title_prefix=PREFIX)
        print(f"{scenario.id}: case #{result['case_id']} -> {result['metrics'].get('final_status')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
