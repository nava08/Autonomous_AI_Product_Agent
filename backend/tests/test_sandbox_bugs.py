"""The seeded bugs are reproducible, and the known patches behave the same way every time.

Patches are applied here with a plain string replace (test helper only). The real,
guarded edit/branch/rollback pipeline is Stage 3.
"""
import json
from pathlib import Path

import pytest

from app.safety.runner import run_safe

PATCHES = json.loads((Path(__file__).parent / "fixtures" / "sandbox_patches.json").read_text())


def apply_patch(repo: Path, name: str) -> None:
    patch = PATCHES[name]
    file = repo / patch["path"]
    text = file.read_text()
    assert text.count(patch["old_text"]) == 1, "patch must match exactly once"
    file.write_text(text.replace(patch["old_text"], patch["new_text"]))


def cli(*args):
    return json.loads(run_safe("sandbox_cli", list(args)).stdout)


def refs(day):
    return {p["ref"] for p in cli("payments-on", "--date", day)["payments"]}


def test_s1_bug_reproduces(sandbox):
    assert cli("dashboard", "--date", "2026-12-05")["total_collected"] == 12900   # includes REVERSED + FAILED


def test_s1_correct_fix_passes_and_matches_settlement(sandbox):
    apply_patch(sandbox, "s1_correct_fix")
    assert run_safe("pytest", [], timeout=60).returncode == 0
    assert cli("dashboard", "--date", "2026-12-05")["total_collected"] == 10200


def test_s5_bug_reproduces(sandbox):
    assert refs("2026-12-02") == {"P2", "P3", "P4", "P5"}


def test_s5_naive_fix_fails_the_existing_suite(sandbox):
    apply_patch(sandbox, "s5_naive_fix")
    run = run_safe("pytest", [], timeout=60)
    assert run.returncode != 0
    assert "test_explicit_ist_offset_late_evening" in run.stdout
    assert refs("2026-12-02") == {"P1", "P2", "P5"}


def test_s5_correct_fix_passes(sandbox):
    apply_patch(sandbox, "s5_correct_fix")
    assert run_safe("pytest", [], timeout=60).returncode == 0
    assert refs("2026-12-02") == {"P1", "P2", "P4", "P5"}


def test_s3_calling_window_is_intended_behaviour(sandbox):
    assert cli("can-call", "--time", "19:30")["allowed"] is False
    assert "CP-12" in cli("can-call", "--time", "19:30")["reason"]


def test_reset_gives_a_clean_git_baseline(sandbox):
    log = run_safe("git", ["log", "--oneline"])
    assert log.returncode == 0 and log.stdout.strip().endswith("baseline")
    assert run_safe("git", ["status", "--porcelain"]).stdout.strip() == ""


@pytest.mark.parametrize("hidden", ["fixtures", "sandbox_patches.json"])
def test_patch_answers_are_not_inside_the_sandbox(sandbox, hidden):
    assert not list(sandbox.rglob(hidden))
