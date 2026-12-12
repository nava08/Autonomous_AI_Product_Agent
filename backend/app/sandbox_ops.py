"""Sandbox lifecycle. Stage 2: reset only (the fix pipeline is added in Stage 3)."""
import shutil
import sqlite3

from app import config
from app.safety import SandboxError
from app.safety.runner import run_safe


def reset_sandbox() -> None:
    """Fresh copy of the template -> fresh sandbox.db -> git repo with one 'baseline' commit on main."""
    repo = config.sandbox_repo_dir()
    db_path = config.sandbox_db_path()
    if repo.name != "sandbox_repo":          # guard: never rmtree an unexpected folder
        raise SandboxError(f"refusing to reset unexpected folder: {repo}")

    if repo.exists():
        shutil.rmtree(repo)
    shutil.copytree(config.SANDBOX_TEMPLATE_DIR, repo,
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", "*.db"))

    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript((repo / "data" / "seed_sandbox.sql").read_text())
        conn.commit()
    finally:
        conn.close()

    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "baseline"]):
        result = run_safe("git", args)
        if result.returncode != 0:
            raise SandboxError(f"git {args[0]} failed: {result.stderr.strip()}")
