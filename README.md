# CredResolve Autonomous AI Product & Engineering Agent

Design docs are in [`docs/`](docs/). The build follows `docs/implementation_plan.md`, stage by stage.

## Current status: Stages 0–5 complete (UI is Stage 6)
| Capability | Status |
|---|---|
| Health endpoint, React + Vite shell | Implemented |
| SQLite schema v2 (16 tables) with safety triggers, seed data, append-only audit log and trace | Implemented |
| Backend RBAC (token → user → role permission check) | Implemented |
| Agent identity (`authorize_agent`: capability + same case + initiator's case access) | Implemented (used by the tool executor from Stage 2/4) |
| `workflow.transition()` and trace/evidence validation | Implemented (called by agent tools from Stage 3/4) |
| Sandbox Collections app (fictional) with 2 reproducible seeded bugs + its own test suite | Implemented (Stage 2) |
| Safety layer: path guard, layered read-only SQL guard, allow-listed subprocess runner | Implemented (Stage 2) |
| Tool registry + executor with 5 read-only investigation tools (traced as evidence) | Implemented (Stage 2); not yet called by an LLM (Stage 4) |
| `attempt_fix`: guarded branch → edit → full tests → PR + engineer approval, or verified rollback; partial-failure handling; auto-escalation after 2 failures | Implemented (Stage 3) |
| Human PR review (`pr_review.review_pr`): engineer/admin approve → merge, or reject | Implemented as a service function (Stage 3); HTTP endpoint in Stage 5 |
| **LLM agent loop** (`app/agent/`): one agent, tool calling, per-turn budgets (8 steps, 12 tool calls, 3 per reply, 60k tokens, $0.05), escalation with explanation, DB-built context | Implemented (Stage 4) |
| OpenRouter adapter (`app/llm/openai_compat.py`) with defensive parsing and ≤2 retries; ReplayProvider for deterministic tests | Implemented (Stage 4); **verified live** on `anthropic/claude-haiku-5.5`, see `docs/llm_verification.md` |
| Case tools: respond_to_user, record_facts, search_knowledge, classify (bug→config needs PM approval), escalate | Implemented (Stage 4) |
| API: case/message saved before the agent runs; `agent_status` + `POST /api/cases/{id}/agent/retry`; `GET /api/cases/{id}/trace` (pm/engineer/admin) | Implemented (Stage 4) |
| Create/list/read cases, post messages | Implemented (messages are **stored only**) |
| **PRDs** (`app/prd.py`, `tools/prd_tools.py`): versioned sections, requirements R1… with full history, completeness + honesty checks (no invented targets), version-bound PM approval | Implemented (Stage 5) |
| **Requirement conflicts**: original kept, replacement + both rationales stored, PM decides (author of the change cannot), accepted change → new version needing re-approval | Implemented (Stage 5) |
| **Approvals** (`app/approvals.py`, `GET /api/approvals`, `POST /api/approvals/{id}/decide`): PRD, conflict, reclassification (S3), PR; role-checked, serialised (BEGIN IMMEDIATE) | Implemented (Stage 5) |
| **Tickets**: `create_tickets` from the approved current PRD (full coverage, dependencies, no duplicates); `GET/PATCH /api/tickets`; all done → awaiting validation | Implemented (Stage 5) |
| **PRD read API**: `GET /api/cases/{id}/prd` (sections, requirement history, conflict records, versions, approvals), `…/prd/versions/{v}` | Implemented (Stage 5) |
| **Requester validation**: `POST /api/cases/{id}/validation` (`confirm_resolved`, `report_unresolved`, `reopen`); 2nd unresolved report escalates | Implemented (Stage 5) |
| **Follow-ups** (rules, no LLM, no scheduler): `POST /api/admin/run-followups` (pending approvals, blocked/overdue tickets, awaiting validation, all-done cases), de-duplicated | Implemented (Stage 5) |
| Frontend screens | Planned (Stage 6) |
| Demo login | Simulated: fixed demo tokens `tok-<username>`, exposed by `/api/demo/users` only when `DEMO_MODE=true` |

## LLM configuration (OpenRouter)
Settings live in **`.env` in the project root** (`credresolve-agent/.env`). Git ignores it (`.env`, `.env.*`); only the template `.env.example` is committed.

| Variable | Value |
|---|---|
| `LLM_PROVIDER` | `openrouter` |
| `LLM_BASE_URL` | `https://openrouter.ai/api/v1` (default for openrouter) |
| `LLM_API_KEY` | **your OpenRouter key: paste it here, in `.env` only** |
| `LLM_MODEL` | a tool-calling model id from https://openrouter.ai/models?supported_parameters=tools |
| `LLM_TOOL_CHOICE_REQUIRED` | `true` (set `false` if the chosen model rejects `tool_choice: "required"`) |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS` | `60`, `1500` |
| `LLM_APP_TITLE`, `LLM_APP_URL` | optional OpenRouter attribution headers |

Check it without revealing the key: `cd backend && python -m app.config` (shows `"api_key": "set"` or `"missing"`).
Live check (3 small requests: key accepted? model listed? one real tool call?): `cd backend && python -m scripts.llm_smoke_test`. Prints `RESULT: PASS/FAIL`; all output is redacted.
Agent-loop suitability (4 probes through the real adapter, incl. a two-step tool round trip): `python -m scripts.llm_verify`.
Live scenario S2 on the real model (temporary DB, prints PRD and cost): `python -m scripts.live_scenario_s2`.
Selected model: `anthropic/claude-haiku-5.5` (tool calling, low cost). Fallback if tool calling proves unreliable: `anthropic/claude-sonnet-5.5`.
Real environment variables override `.env`. Tests always clear all `LLM_*` variables, so they never use your key.
**Status:** adapter and agent loop implemented (Stage 4) and verified live: all 4 probes passed (`docs/llm_verification.md`).

## Run locally
Requirements: Python 3.11+, Node 18+.

```bash
# backend
cd backend
pip install -r requirements.txt     # includes python-dotenv
python -m app.seed --reset          # create runtime/app.db + runtime/sandbox_repo (git) + runtime/sandbox.db
uvicorn app.main:app --reload       # http://localhost:8000/docs

# frontend (second terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173
```

## Tests
```bash
cd backend && python -m pytest -q
```

## Demo users
| Username | Role | Token |
|---|---|---|
| riya, kiran | requester | `tok-riya`, `tok-kiran` |
| arjun (PM-A), meera (PM-B) | pm | `tok-arjun`, `tok-meera` |
| dev | engineer | `tok-dev` |
| admin | admin | `tok-admin` |

## Known limitations (current)
- **No OS-level isolation for the sandbox — not safe for malicious code.** Sandbox code and its tests run as the backend's OS user, in the backend's Python interpreter. Protection comes from the allow-listed runner (argument lists, no shell, fixed working folder, minimal environment, timeouts), not from a container. Code the agent writes in Stage 3 runs inside `pytest` with those limits. Use a container or a separate user before handling real code.
- **No network isolation.** Subprocesses aren't blocked from the network; nothing in the allowed commands uses it.
- **Path check vs file swap race.** A path is resolved and then opened; a symlink swapped in between could escape. Low risk, because only our own code writes to the sandbox.
- **SQL guard is conservative.** A `;` inside a string literal is rejected. The step budget bounds CPU work, not wall-clock time.
- **Search is literal text**, not regex (deliberately, to avoid regex denial-of-service).
- **Trace bounds.** `result_json` keeps at most 50 rows or items and 2,000 characters per string; the LLM may see more than the trace keeps.
- **Single shared sandbox.** One working copy; concurrent fixes are serialised in Stage 3.
- **Secret redaction is pattern-based** (key names + `Bearer`/`Basic`/`Token`/`sk-`/`tok-` values); unusual secret formats may slip through.
- **Fix pipeline:** one sandbox and a process-wide lock, so only one fix or merge runs at a time (single backend process assumed). Code the agent writes runs during the test step; the runner limits it but can't stop it from, e.g., touching files the OS user can write. Merging two PRs that touch the same lines would fail; it's aborted cleanly and the approval stays pending.
- **An interrupted attempt** (crash) still counts toward the 2-attempt limit.
