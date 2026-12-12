"""All five mandatory scenarios pass in replay mode (deterministic regression of the whole platform)."""
import pytest

from eval.runner import run_scenario
from eval.scenarios import SCENARIOS


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.id for s in SCENARIOS])
def test_scenario_passes_in_replay_mode(client, sandbox, scenario):
    result = run_scenario(scenario, mode="replay")
    failed = [(c["name"], c["detail"]) for c in result["checks"] if not c["passed"]]
    assert result["passed"], failed
    assert result["metrics"]["model_calls"] > 0 and result["metrics"]["tool_calls"] > 0


from eval.scenarios import EXTRA


@pytest.mark.parametrize("scenario", EXTRA, ids=[s.id for s in EXTRA])
def test_extra_robustness_cases_pass_in_replay_mode(client, sandbox, scenario):
    result = run_scenario(scenario, mode="replay")
    assert result["passed"], [(c["name"], c["detail"]) for c in result["checks"] if not c["passed"]]
