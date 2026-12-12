"""Safe subprocess runner: the ONLY way the backend starts a process in the sandbox.

Protections:
  * allow-list of programs (pytest, git, the sandbox CLI) - nothing else can run;
  * argument list + shell=False - text is never interpreted by a shell, so
    '; rm -rf /' is just a harmless argument;
  * per-program argument checks (git subcommands, CLI commands, pytest paths);
  * fixed working directory = sandbox root;
  * minimal environment - no API keys, no app database path, an empty HOME;
  * timeout - the whole process group is killed when it runs too long;
  * output size limit.
"""
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass

from app import config
from app.safety import SandboxError
from app.safety.paths import PathNotAllowed, safe_path

GIT = shutil.which("git") or "/usr/bin/git"

PROGRAMS = {
    "pytest": [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
    "git": [GIT],
    "sandbox_cli": [sys.executable, "-m", "collections_app.cli"],
}
GIT_SUBCOMMANDS = {"init", "add", "commit", "status", "diff", "log", "rev-parse",
                   "checkout", "branch", "clean", "reset", "merge"}   # args always built by our code, never by the LLM
GIT_FORBIDDEN_PREFIXES = ("-c", "-C", "--git-dir", "--work-tree", "--exec-path", "--upload-pack",
                          "--receive-pack", "--config", "--output")
CLI_COMMANDS = {"dashboard", "payments-on", "can-call"}
PYTEST_FLAGS = {"-x", "--tb=short", "--tb=line", "--no-header", "-rN"}
MAX_OUTPUT_CHARS = 20_000
MAX_ARGS = 20


class CommandNotAllowed(SandboxError):
    pass


@dataclass
class RunResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int


def _check_args(program: str, args: list[str]) -> None:
    if not isinstance(args, list) or len(args) > MAX_ARGS:
        raise CommandNotAllowed("arguments must be a short list")
    for a in args:
        if not isinstance(a, str) or "\x00" in a or len(a) > 500:
            raise CommandNotAllowed("invalid argument")

    if program == "git":
        if not args or args[0] not in GIT_SUBCOMMANDS:
            raise CommandNotAllowed(f"git subcommand not allowed: {args[:1]}")
        if any(a.startswith(GIT_FORBIDDEN_PREFIXES) for a in args):
            raise CommandNotAllowed("git option not allowed")
    elif program == "sandbox_cli":
        if not args or args[0] not in CLI_COMMANDS:
            raise CommandNotAllowed(f"sandbox command not allowed: {args[:1]}")
    elif program == "pytest":
        for a in args:
            if a in PYTEST_FLAGS:
                continue
            target = a.split("::", 1)[0]          # allow tests/test_x.py::test_name
            try:
                if not safe_path(target).exists():
                    raise CommandNotAllowed(f"pytest target does not exist: {a}")
            except PathNotAllowed as exc:
                raise CommandNotAllowed(f"pytest argument not allowed: {exc}") from None


def _minimal_env() -> dict:
    home = config.sandbox_home_dir()
    home.mkdir(parents=True, exist_ok=True)
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",     # keep the git working tree clean
        "PYTHONHASHSEED": "0",
        "SANDBOX_DB": str(config.sandbox_db_path()),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": "CredResolve Agent", "GIT_AUTHOR_EMAIL": "agent@sandbox.local",
        "GIT_COMMITTER_NAME": "CredResolve Agent", "GIT_COMMITTER_EMAIL": "agent@sandbox.local",
    }


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[:MAX_OUTPUT_CHARS] + f"\n...[truncated {len(text) - MAX_OUTPUT_CHARS} chars]"


def run_safe(program: str, args: list[str], timeout: int | None = None) -> RunResult:
    """Run an allow-listed program inside the sandbox root and capture its output."""
    if program not in PROGRAMS:
        raise CommandNotAllowed(f"program not allowed: {program!r}")
    _check_args(program, args)
    cwd = config.sandbox_repo_dir()
    if not cwd.is_dir():
        raise SandboxError("sandbox repository not found; run the sandbox reset")
    timeout = timeout or config.SANDBOX_COMMAND_TIMEOUT

    started = time.monotonic()
    proc = subprocess.Popen(
        PROGRAMS[program] + args,
        cwd=cwd, env=_minimal_env(), shell=False,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,          # own process group, so a timeout kills children too
    )
    try:
        out, err = proc.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
        timed_out = True
    return RunResult(
        returncode=proc.returncode,
        stdout=_truncate(out or ""),
        stderr=_truncate(err or ""),
        timed_out=timed_out,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
