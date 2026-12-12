"""Evaluation runner: every scenario on a fresh database + sandbox, scored by database checks.

Run from backend/:
    python -m eval.run_eval                         # replay mode: deterministic regression (no API key needed)
    python -m eval.run_eval --mode live --repeat 3  # real model; measures decision quality and variance
Options: --scenarios S1,S3,X2   --out ../docs/eval_results.md
Writes eval/results/<timestamp>-<mode>.json and a markdown summary (default docs/eval_results_<mode>.md).
Live cost: each turn is capped at $0.05; a full live run (8 scenarios) is typically well under $1.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def fresh_environment() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="cr_eval_"))
    os.environ.update(APP_DB_PATH=str(tmp / "app.db"), SANDBOX_REPO_DIR=str(tmp / "sbx" / "sandbox_repo"),
                      SANDBOX_DB_PATH=str(tmp / "sbx" / "sandbox.db"))
    from app.sandbox_ops import reset_sandbox
    from app.seed import reset_database
    reset_database()
    reset_sandbox()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["replay", "live"], default="replay")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--scenarios", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    from app import config
    from eval.runner import run_scenario
    from eval.scenarios import EXTRA, SCENARIOS
    if args.mode == "live" and not config.llm_configured():
        print(f"live mode needs a configured LLM: {config.llm_settings().problems()}")
        return 2
    chosen = [s for s in SCENARIOS + EXTRA if not args.scenarios or s.id in args.scenarios.split(",")]

    runs = []
    for scenario in chosen:
        for n in range(args.repeat):
            fresh_environment()
            result = run_scenario(scenario, mode=args.mode)
            result["repeat"] = n + 1
            runs.append(result)
            mark = "PASS" if result["passed"] else "FAIL"
            failed = [c["name"] for c in result["checks"] if not c["passed"]]
            print(f"{scenario.id} run {n + 1}: {mark}  {failed or ''}  tokens={result['metrics'].get('tokens')} "
                  f"cost=${result['metrics'].get('cost_usd')}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"{stamp}-{args.mode}.json").write_text(json.dumps(runs, indent=2, default=str))
    out = Path(args.out) if args.out else HERE.parent.parent / "docs" / f"eval_results_{args.mode}.md"
    out.write_text(summary(runs, args.mode, args.repeat, config))
    print(f"\nsummary: {out}")
    return 0 if all(r["passed"] for r in runs) else 1


def summary(runs, mode, repeat, config) -> str:
    model = config.llm_settings().model if mode == "live" else "ReplayProvider (scripted decisions)"
    lines = [f"# Evaluation results — {mode} mode", "",
             f"- Model: `{model}`  ·  repeats per scenario: {repeat}  ·  generated {time.strftime('%Y-%m-%d %H:%M')}",
             "- Each run: fresh database + sandbox; checks read the database (what actually happened), not the model's text.",
             "" if mode == "live" else "- **Replay mode proves the platform (tools, guards, workflow, records) end to end; "
             "it does not measure model judgement.** Run `python -m eval.run_eval --mode live --repeat 3` for that. "
             "Token and cost figures in replay mode are synthetic (a fixed 500/50 tokens per scripted reply).", "",
             "| Scenario | Pass rate | Failed checks | Avg model calls | Avg tool calls | Rejected tool calls | Avg tokens | Avg cost (USD) | Final status |",
             "|---|---|---|---|---|---|---|---|---|"]
    by_id = {}
    for r in runs:
        by_id.setdefault(r["scenario"], []).append(r)
    for sid, rs in by_id.items():
        passed = sum(1 for r in rs if r["passed"])
        failed = sorted({c["name"] for r in rs for c in r["checks"] if not c["passed"]})
        avg = lambda k: round(sum(r["metrics"].get(k, 0) or 0 for r in rs) / len(rs), 4)
        statuses = sorted({r["metrics"].get("final_status") for r in rs})
        lines.append(f"| {sid}: {rs[0]['title']} | {passed}/{len(rs)} | {', '.join(failed) or '—'} | {avg('model_calls')} | "
                     f"{avg('tool_calls')} | {avg('tool_calls_rejected')} | {avg('tokens')} | {avg('cost_usd')} | "
                     f"{', '.join(map(str, statuses))} |")
    total = sum(1 for r in runs if r["passed"])
    lines += ["", f"**Overall: {total}/{len(runs)} runs passed all checks.**", "", "## Checks per scenario", ""]
    for sid, rs in by_id.items():
        lines.append(f"**{sid}** — " + "; ".join(f"{c['name']}: {c['detail']}" for c in rs[-1]["checks"]))
        lines.append("")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
