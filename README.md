# CredResolve — Autonomous AI Product & Engineering Agent

Business and operations users describe a problem in plain language. **One AI agent** works out what is wrong or
needed, gathers evidence, decides the path, and drives the case to an outcome:
- **Bugs:** investigate (database, logs, code, API) → fix on a git branch → run all tests → open a PR for an engineer.
- **Product requirements:** challenge the request → build a structured, honest PRD → PM approval → engineering tickets.
- **Intended behaviour or config:** explain it with evidence; a PM confirms. Nothing is "fixed".
- **Ownership:** follow-ups, requester validation, reopening, and an auditable history of every decision.

Humans make every approval. The AI can propose but never approve, merge or change configuration.

| | |
|---|---|
| Stack | Python 3.11+ / FastAPI / SQLite (plain SQL) · React + Vite (no component library; Lucide icons, Inter font) · OpenRouter (OpenAI-compatible) |
| Model | `anthropic/claude-haiku-5.5`, verified live (`docs/llm_verification.md`) |
| Tests | 433 in total: 422 backend tests (incl. all five scenarios in replay mode) + 11 browser tests against the real server |
| Docs | `docs/`: architecture, data model, agent workflow, decision log, evaluation, limitations, demo script |

## Quick start (one command)
Requirements: Python 3.11+, Node 18+, git.
```bash
./run.sh --demo          # installs deps, builds the UI, seeds the 5 demo scenarios, serves everything on :8000
# open http://localhost:8000 and pick a user
```
`./run.sh` without `--demo` keeps your existing data. Manual steps:
```bash
cd backend && pip install -r requirements.txt
cd ../frontend && npm install && npm run build      # FastAPI serves frontend/dist
cd ../backend && python -m scripts.seed_demo        # or: python -m app.seed --reset (empty seed data)
uvicorn app.main:app --port 8000
```
For UI development, use `npm run dev` in `frontend/` (port 5173, proxies `/api` to :8000).

## Connect the real LLM
Copy `.env.example` to `.env` in the project root, then set `LLM_API_KEY` (your OpenRouter key) and
`LLM_MODEL=anthropic/claude-haiku-5.5`. Git ignores `.env`; never commit it.

| Check | Command (from `backend/`) |
|---|---|
| Configuration, without revealing the key | `python -m app.config` |
| Key, model and one tool call | `python -m scripts.llm_smoke_test` |
| Agent-loop suitability (two-step tool round trip) | `python -m scripts.llm_verify` |
| Scenario S2 live (temporary DB, prints PRD + cost) | `python -m scripts.live_scenario_s2` |
| Full live evaluation | `python -m eval.run_eval --mode live --repeat 3` |

Without a key the app still works: cases and messages are saved, the agent status shows `failed` with the reason,
and **Retry agent** runs the turn again once a key is configured.

## Demo walkthrough (after `./run.sh --demo`)
The seeded cases are marked **[Replay demo]**: their model decisions are scripted so the demo runs without a key.
New cases you raise use the real model if it's configured.

| Log in as | Do this | Shows |
|---|---|---|
| **Riya** (requester) | Open "collection dashboard"; raise a new case | S1 conversation: question → evidence → tested fix. Only her own cases. Input is saved even if the LLM is down |
| **Arjun** (PM) | Approvals & inbox: confirm the 7 PM reclassification; review the CSV/PDF conflict (keep original, with a comment); open the AI-productivity PRD | S3 human approval; S4 conflict with both rationales; S2 PRD with requirements, versions (v1 invented a target → refused → v2 honest) |
| **Meera** (PM) | Try to accept her own PDF change | The author of a change cannot decide it (backend 403) |
| **Dev** (engineer) | Approve & merge the S1 and S5 PRs; open the S5 case → Agent trace; Tickets page | Code merges only through a human; failed attempt 1 with its test output and rollback; ticket status updates |
| **Riya** again | Confirm the dashboard fix, then reopen it with an explanation | Requester validation and reopening, independent of PMs |
| **Admin** | Run follow-ups (simulate +30 h); reset demo data | Rule-based reminders; fresh start |

A narrated version for the demo video is in `docs/demo_script.md`.

## The five mandatory scenarios
| # | Scenario | Where it's handled | Proof |
|---|---|---|---|
| S1 | Ambiguous bug ("dashboard numbers wrong") | Clarifying question → `query_sandbox_db` + `call_sandbox_api` + `read_file` → evidence-cited classification → `attempt_fix` → PR | `eval` S1, `tests/test_agent_loop.py` |
| S2 | Ambiguous requirement ("AI for agent productivity") | Problem-first questions, alternatives, PRD; an invented metric target is refused by code | `eval` S2, `tests/test_scenarios_pm.py` |
| S3 | Wrong initial classification ("no calls after 7 PM") | Evidence (config, logs, policy doc) → `bug→config` only *proposed*; PM decides; no fix offered | `eval` S3, `tests/test_case_tools.py` |
| S4 | Conflicting stakeholders (CSV vs PDF) | Agreed requirement locked (DB trigger); conflict row with both rationales; author can't decide | `eval` S4, `tests/test_approvals.py` |
| S5 | Failed autonomous fix | Naive fix fails the suite → verified rollback → revised hypothesis cites the failure → passes (or escalates after 2) | `eval` S5, `tests/test_fix_pipeline.py` |

## Tests and evaluation
```bash
cd backend
python -m pytest -q                      # 433 tests = 422 backend + 11 browser tests (browser tests skip if frontend/dist is missing)
python -m pytest ui_tests -q             # only the 11 browser tests (needs frontend/dist and Chrome/Chromium + playwright)
python -m eval.run_eval                  # replay evaluation → docs/eval_results_replay.md
python -m eval.run_eval --mode live --repeat 3   # real model → docs/eval_results_live.md
```

## What is real, simulated or not built
| Real | Simulated (clearly labelled) | Not built (see `docs/limitations.md`) |
|---|---|---|
| Agent loop, tool calling, OpenRouter integration, RBAC, approvals, PRDs, conflicts, tickets, validation, follow-ups, audit log, trace | The "company systems": a fictional Collections app (real code, git, tests, logs, DB), Jira (tickets table), GitHub PRs (local branches + DB records), email/Slack (in-app notifications), login (demo tokens) | Real CredResolve integrations, OS-level sandbox isolation, deployment/hosting, background scheduler, embeddings search, live-model evaluation results (must be run with a key) |

## Project layout
```
backend/app/        FastAPI app: routes/, agent/ (loop, context, prompts), llm/ (OpenRouter adapter, replay),
                    tools/ (15 agent tools + registry/executor), safety/ (paths, SQL guard, runner),
                    fix_pipeline.py, pr_review.py, prd.py, approvals.py, validation.py, followups.py, workflow.py, trace.py
backend/eval/       scenarios (S1–S5, X1–X3), runner, run_eval
backend/scripts/    seed_demo, llm_smoke_test, llm_verify, live_scenario_s2
backend/tests/      pytest suite · backend/ui_tests/  Playwright browser tests
sandbox_template/   the fictional Collections app the agent investigates and fixes
frontend/src/       React UI: App.jsx (shell), pages/, components/ui.jsx (shared components), styles.css (design tokens)
docs/               design, decision log, evaluation, limitations, demo script
```

## Demo users (demo tokens; `/api/demo/users` is disabled with `DEMO_MODE=false`)
Riya and Kiran (requesters) · Arjun (PM-A) and Meera (PM-B) · Dev (engineer) · Admin.

## Documentation
`docs/architecture.md` · `docs/agent_workflow.md` · `docs/data_model.md` · `docs/technical_decisions.md` (decision log; index in
`docs/decision_log.md`) · `docs/evaluation_plan.md` + `docs/eval_results_replay.md` · `docs/llm_verification.md` ·
`docs/limitations.md` · `docs/demo_script.md` · `docs/requirements.md` · `docs/implementation_plan.md`
