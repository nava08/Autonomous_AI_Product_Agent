"""Safe subprocess runner: allow-list, no shell, fixed cwd, minimal env, timeouts."""
import json

import pytest

from app.safety import SandboxError
from app.safety.runner import CommandNotAllowed, run_safe


def test_allowed_cli_command(sandbox):
    run = run_safe("sandbox_cli", ["can-call", "--time", "10:00"])
    assert run.returncode == 0 and json.loads(run.stdout)["allowed"] is True


def test_sandbox_test_suite_runs_green_at_seed(sandbox):
    run = run_safe("pytest", [], timeout=60)
    assert run.returncode == 0, run.stdout
    assert "11 passed" in run.stdout


@pytest.mark.parametrize("program, args", [
    ("bash", ["-c", "id"]),
    ("sh", []),
    ("python", ["-c", "print(1)"]),
    ("rm", ["-rf", "/"]),
    ("curl", ["https://example.com"]),
])
def test_programs_outside_the_allow_list_rejected(sandbox, program, args):
    with pytest.raises(CommandNotAllowed, match="program not allowed"):
        run_safe(program, args)


@pytest.mark.parametrize("args", [
    ["push", "origin", "main"],
    ["clone", "https://example.com/repo"],
    ["config", "core.hooksPath", "/tmp"],
    ["-c", "core.pager=sh", "log"],
    ["log", "--output=/tmp/x"],
    ["status", "--git-dir=/etc"],
    [],
])
def test_git_restricted_to_safe_subcommands_and_options(sandbox, args):
    with pytest.raises(CommandNotAllowed):
        run_safe("git", args)


@pytest.mark.parametrize("args", [
    ["delete-all"],
    ["dashboard; rm -rf /"],
    [],
])
def test_cli_restricted_to_known_commands(sandbox, args):
    with pytest.raises(CommandNotAllowed, match="sandbox command not allowed"):
        run_safe("sandbox_cli", args)


def test_shell_metacharacters_are_inert(sandbox, tmp_path):
    """With shell=False the text below is passed as one literal argument; nothing is executed."""
    marker = tmp_path / "pwned"
    run = run_safe("sandbox_cli", ["can-call", "--time", f"10:00; touch {marker}"])
    assert not marker.exists()                                  # no shell ever ran 'touch'
    assert json.loads(run.stdout)["time"] == f"10:00; touch {marker}"   # received as one literal string
    # (the tool layer rejects such malformed times before they reach the app: see test_investigate_tools)


@pytest.mark.parametrize("args", [["../../backend/tests"], ["/etc"], ["--rootdir=/"], ["-p", "evil_plugin"],
                                  ["tests/does_not_exist.py"]])
def test_pytest_arguments_restricted(sandbox, args):
    with pytest.raises(CommandNotAllowed):
        run_safe("pytest", args)


def test_timeout_kills_the_process(sandbox):
    (sandbox / "tests" / "test_slow.py").write_text("import time\n\ndef test_slow():\n    time.sleep(30)\n")
    run = run_safe("pytest", ["tests/test_slow.py"], timeout=2)
    assert run.timed_out is True
    assert run.duration_ms < 10_000


def test_cwd_is_sandbox_and_environment_is_minimal(sandbox, monkeypatch):
    """Secrets in the backend's environment must not reach sandbox processes."""
    monkeypatch.setenv("LLM_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("APP_DB_PATH", "/should/not/leak.db")
    (sandbox / "tests" / "test_env_probe.py").write_text(
        "import os, pathlib\n"
        "def test_probe():\n"
        f"    assert pathlib.Path.cwd() == pathlib.Path({str(sandbox)!r})\n"
        "    assert 'LLM_API_KEY' not in os.environ\n"
        "    assert 'APP_DB_PATH' not in os.environ\n"
        "    assert os.environ['PATH'] == '/usr/bin:/bin'\n"
        "    assert os.environ['HOME'].endswith('sandbox_home')\n"
        "    assert 'SANDBOX_DB' in os.environ\n")   # the sandbox's own conftest swaps in a per-test copy
    run = run_safe("pytest", ["tests/test_env_probe.py"])
    assert run.returncode == 0, run.stdout


def test_output_is_truncated(sandbox):
    (sandbox / "tests" / "test_noisy.py").write_text("def test_noisy():\n    print('x' * 50000)\n    assert False\n")
    run = run_safe("pytest", ["tests/test_noisy.py"])
    assert len(run.stdout) <= 20_100 and "truncated" in run.stdout


def test_missing_sandbox_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_REPO_DIR", str(tmp_path / "nothing" / "sandbox_repo"))
    with pytest.raises(SandboxError, match="not found"):
        run_safe("sandbox_cli", ["can-call", "--time", "10:00"])
