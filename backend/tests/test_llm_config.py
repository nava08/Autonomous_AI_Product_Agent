"""LLM configuration: correct loading, validation, and the API key never leaking."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import config
from app.trace import sanitize

FAKE_KEY = "sk-or-v1-FAKEKEYFORTESTS0123456789abcdef"
BACKEND = Path(__file__).resolve().parents[1]


def configure(monkeypatch, **overrides):
    values = {"LLM_PROVIDER": "openrouter", "LLM_API_KEY": FAKE_KEY, "LLM_MODEL": "vendor/some-model", **overrides}
    for k, v in values.items():
        monkeypatch.setenv(k, v)


def test_not_configured_by_default():
    s = config.llm_settings()
    assert not s.is_configured()
    assert "LLM_PROVIDER is not set" in s.problems()


def test_openrouter_defaults(monkeypatch):
    configure(monkeypatch)
    s = config.llm_settings()
    assert s.is_configured()
    assert s.base_url == "https://openrouter.ai/api/v1"
    assert (s.tool_choice_required, s.timeout_seconds, s.max_output_tokens) == (True, 60.0, 1500)


@pytest.mark.parametrize("overrides, problem", [
    ({"LLM_API_KEY": ""}, "LLM_API_KEY is empty"),
    ({"LLM_MODEL": ""}, "LLM_MODEL is empty"),
    ({"LLM_PROVIDER": "mystery"}, "unknown LLM_PROVIDER"),
    ({"LLM_PROVIDER": "openai_compat"}, "LLM_BASE_URL must start with https://"),
    ({"LLM_BASE_URL": "http://insecure.example"}, "must start with https://"),
])
def test_invalid_configurations_are_reported(monkeypatch, overrides, problem):
    configure(monkeypatch, **overrides)
    s = config.llm_settings()
    assert not s.is_configured()
    assert any(problem in p for p in s.problems())


def test_options_and_bad_numbers(monkeypatch):
    configure(monkeypatch, LLM_TOOL_CHOICE_REQUIRED="false", LLM_TIMEOUT_SECONDS="abc", LLM_MAX_OUTPUT_TOKENS="800")
    s = config.llm_settings()
    assert (s.tool_choice_required, s.timeout_seconds, s.max_output_tokens) == (False, 60.0, 800)


# --- the key never leaks ----------------------------------------------------------
def test_key_hidden_from_repr_str_and_describe(monkeypatch):
    configure(monkeypatch)
    s = config.llm_settings()
    assert s.api_key == FAKE_KEY                       # available to the code that needs it...
    for text in (repr(s), str(s), str(s.describe())):  # ...but never in printable forms
        assert FAKE_KEY not in text
    assert s.describe()["api_key"] == "set"


def test_config_check_command_does_not_print_key():
    env = {**os.environ, "LLM_PROVIDER": "openrouter", "LLM_API_KEY": FAKE_KEY, "LLM_MODEL": "vendor/some-model"}
    out = subprocess.run([sys.executable, "-m", "app.config"], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0
    assert FAKE_KEY not in out.stdout + out.stderr
    assert '"api_key": "set"' in out.stdout and '"configured": true' in out.stdout


def test_health_endpoint_never_exposes_key(client, monkeypatch):
    configure(monkeypatch)
    res = client.get("/api/health")
    assert res.json()["llm_configured"] is True
    assert FAKE_KEY not in res.text


@pytest.mark.parametrize("value", [
    {"api_key": FAKE_KEY},
    {"headers": {"Authorization": f"Bearer {FAKE_KEY}"}},
    {"error": f"401 from provider: invalid key {FAKE_KEY}"},
    {"log": f"Authorization: Bearer {FAKE_KEY}"},
])
def test_trace_redacts_openrouter_keys(value):
    assert FAKE_KEY not in str(sanitize(value))


def test_sandbox_processes_never_receive_the_key(sandbox, monkeypatch):
    configure(monkeypatch)
    (sandbox / "tests" / "test_key_probe.py").write_text(
        "import os\n\ndef test_probe():\n"
        "    assert not any(k.startswith('LLM_') for k in os.environ)\n")
    from app.safety.runner import run_safe
    assert run_safe("pytest", ["tests/test_key_probe.py"]).returncode == 0


# --- .env loading ------------------------------------------------------------------
def test_env_file_loads_but_never_overrides_real_environment(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_MODEL=from-file\nLLM_APP_TITLE=from-file\n")
    monkeypatch.setenv("LLM_MODEL", "from-real-environment")
    monkeypatch.delenv("LLM_APP_TITLE", raising=False)
    assert config.load_env_file(env_file) is True
    assert os.environ["LLM_MODEL"] == "from-real-environment"
    assert os.environ["LLM_APP_TITLE"] == "from-file"
    monkeypatch.delenv("LLM_APP_TITLE")


def test_missing_env_file_is_fine(tmp_path):
    assert config.load_env_file(tmp_path / "nope.env") is False


def test_env_files_are_ignored_by_git():
    root = config.PROJECT_ROOT
    if not (root / ".git").exists():
        pytest.skip("not a git checkout")
    for name in (".env", "backend/.env", ".env.local"):
        assert subprocess.run(["git", "check-ignore", "-q", name], cwd=root).returncode == 0, name
    assert subprocess.run(["git", "check-ignore", "-q", ".env.example"], cwd=root).returncode == 1
