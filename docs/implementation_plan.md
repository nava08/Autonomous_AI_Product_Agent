# Phase 2 Implementation Plan

Goal: a working local end-to-end app in ~6 days, plus 1 day for evaluation, docs and the video. Every stage ends in something you can run and test.

## 1. Folder structure

```
credresolve-agent/
├── README.md                      # setup, how to run, status table (real / simulated / future)
├── docs/                          # the Phase 1 design docs + this plan + decision_log.md + limitations.md
├── backend/
│   ├── requirements.txt           # fastapi, uvicorn, pyyaml, pytest, httpx (+ one LLM SDK later)
│   ├── app/
│   │   ├── main.py                # creates the FastAPI app, includes the routers
│   │   ├── config.py              # paths, limits (MAX_STEPS, MAX_FIX_ATTEMPTS, timeouts), env vars
│   │   ├── db.py                  # get_conn(), init_db(), small query helpers
│   │   ├── schema.sql             # every CREATE TABLE, in dependency order
│   │   ├── seed.py                # demo users, knowledge docs, business rules, a past case
│   │   ├── auth.py                # token → user; require(permission) dependency
│   │   ├── permissions.py         # ROLE_PERMISSIONS dict (single source of truth)
│   │   ├── audit.py               # log_action() — the only way to write audit_log
│   │   ├── llm/
│   │   │   ├── base.py            # LLMProvider, LLMResponse, ToolCall
│   │   │   ├── providers.py       # get_provider() from env; NotConfiguredProvider
│   │   │   └── scripted.py        # ScriptedProvider — TESTS ONLY
│   │   ├── safety/
│   │   │   ├── paths.py           # safe_path()
│   │   │   ├── runner.py          # run_safe(cmd_name, args)
│   │   │   └── sql_guard.py       # run_readonly_select()
│   │   ├── sandbox_ops.py         # reset_sandbox(), create_branch(), apply_edit(), run_tests(), merge()
│   │   ├── tools/
│   │   │   ├── registry.py        # TOOLS = {name: (function, schema, permission)}; execute_tool()
│   │   │   ├── case_tools.py      # ask_user, record_fact, classify, find_similar_cases, search_knowledge
│   │   │   ├── investigate_tools.py  # query_sandbox_db, read_logs, read_code, search_code, read_config, call_sandbox_api, run_reproduction
│   │   │   ├── fix_tools.py       # propose_fix, run_tests, create_pr
│   │   │   ├── prd_tools.py       # upsert_prd, update_requirement
│   │   │   └── delivery_tools.py  # request_approval, create_ticket, update_ticket_status, notify, escalate
│   │   ├── agent/
│   │   │   ├── state.py           # STATUSES, TRANSITIONS, ALLOWED_TOOLS[status]
│   │   │   ├── context.py         # build_context(case_id)
│   │   │   ├── prompts.py         # system prompt sections (common / bug / pm)
│   │   │   └── loop.py            # run_turn(case_id, event)
│   │   ├── followups.py           # run_followups() — called by the admin endpoint
│   │   └── routes/
│   │       ├── cases.py  approvals.py  prds.py  tickets.py
│   │       ├── notifications.py   audit.py   admin.py
│   ├── tests/                     # pytest, deterministic, no LLM
│   └── eval/
│       ├── cases/*.yaml           # S1–S5 + extra cases
│       ├── scripts/*.json         # scripted tool-call sequences for ScriptedProvider
│       └── run_eval.py
├── sandbox_template/              # pristine copy; copied to runtime/sandbox_repo on reset
│   ├── collections_app/
│   │   ├── dashboard.py           # S1 bug lives here
│   │   ├── payments.py            # S5 bug lives here
│   │   ├── dialer.py              # enforces calling window (correct behaviour, S3)
│   │   ├── cli.py                 # "API": dashboard / payments-on / can-call → JSON
│   │   └── db.py
│   ├── config/calling_rules.json  # {"window_start":"08:00","window_end":"19:00","policy":"CP-12 (fictional)"}
│   ├── logs/app.log               # seeded log lines (dialer blocks, dashboard queries)
│   ├── data/seed_sandbox.sql      # accounts, payments (incl. REVERSED + 00:00–05:30 IST rows), call_logs
│   ├── tests/                     # sandbox's own pytest suite (green at seed)
│   └── fixtures/                  # s1_correct_fix.json, s5_naive_fix.json, s5_correct_fix.json
├── runtime/                       # git-ignored: app.db, sandbox_repo/ (git), sandbox.db
└── frontend/                      # React + Vite
    └── src/ App.jsx  api.js  pages/{Cases,CaseDetail,Inbox,Admin}.jsx
```
**Why `sandbox_template` + `runtime/`:** the agent edits a *copy*, and "Reset demo" deletes and re-copies it. Every demo and test starts from the same state, which keeps results deterministic.

## 2. Database creation and initialization order
`init_db()` runs `schema.sql` in this order. A table is created only after the tables it references:
1. `users`, `settings`
2. `knowledge_docs`, then `knowledge_fts` (FTS5 virtual table) and its sync triggers
3. `cases`
4. `messages`, `case_facts`, `classifications`, `evidence`, `feedback`
5. `fix_attempts`, then `pull_requests`
6. `prds`, then `prd_versions` and `requirement_items`, then `conflicts`
7. `tickets`, then `ticket_deps`
8. `approvals`, `notifications`
9. `audit_log`, `llm_calls`

Startup (`python -m app.seed --reset`): delete `runtime/` → `init_db()` → `PRAGMA foreign_keys=ON; journal_mode=WAL` → seed app data → copy `sandbox_template` to `runtime/sandbox_repo` → build `sandbox.db` from `seed_sandbox.sql` → `git init`, then commit "baseline" on `main`.

## 3. Seed data
| Data | Content | Used by |
|---|---|---|
| Users | requesters `riya` and `kiran` (two, so "own cases only" can be tested), pm `arjun` (PM-A), pm `meera` (PM-B), engineer `dev`, admin `admin`. Demo tokens `tok-<username>` | RBAC, S4 |
| Business rule doc | "Calling window 08:00–19:00 IST (fictional policy CP-12); intentional" | S3 |
| Product docs | Dashboard metric definitions ("Total collected = SUCCESS payments only"), existing CSV export feature, dialer overview | S1, S2, duplicates |
| Past resolved case | "WhatsApp template disabled → config fix" | Duplicate/knowledge demo |
| Outdated doc | Old calling window 09:00–18:00, marked `superseded_by` | Conflicting/outdated info |
| Sandbox data | ~30 payments incl. 3 REVERSED, 4 between 00:00–05:30 IST, some with explicit `+05:30` timestamps | S1, S5 |
| Existing PRD (for S4) | "Report download" PRD v1 with item "Format: CSV" agreed by arjun | S4 |

**Seeded bugs (deterministic):**
- **S1:** `dashboard.total_collected()` sums every payment, including REVERSED ones. Expected value = SQL over SUCCESS only. Correct fix: filter on status.
- **S5:** see the specification below.

### S5 specification (deterministic)
**Assumptions**
- The business day is the **IST calendar day** (Asia/Kolkata, UTC+05:30, no daylight saving).
- `payments.created_at` is an ISO-8601 string. Most rows come from the payment gateway in **UTC with a `Z` suffix**. Legacy rows from the field-agent app carry an **explicit `+05:30` offset**.
- `payments_on(day)` must return every payment whose time, converted to IST, falls on `day`.

**Buggy code (seeded):** `created_at[:10] == day`, which takes the date as written in the string without converting it.
**Naive patch:** parse the first 19 characters as a timezone-less time, add 5h30, take the date. This assumes *every* row is UTC.
**Correct patch:** `datetime.fromisoformat(created_at).astimezone(IST).date()`. This respects whatever offset the string carries.

| Row | `created_at` | Real IST time | Correct IST date | Buggy result | Naive result |
|---|---|---|---|---|---|
| P1 | `2026-12-01T20:00:00Z` | 02 Dec 01:30 | **2026-12-02** | 12-01 ✗ | 12-02 ✓ |
| P2 | `2026-12-02T03:00:00Z` | 02 Dec 08:30 | **2026-12-02** | 12-02 ✓ | 12-02 ✓ |
| P3 | `2026-12-02T19:00:00Z` | 03 Dec 00:30 | **2026-12-03** | 12-02 ✗ | 12-03 ✓ |
| P4 | `2026-12-02T23:45:00+05:30` | 02 Dec 23:45 | **2026-12-02** | 12-02 ✓ | 12-03 ✗ (05:15 next day) |
| P5 | `2026-12-02T00:15:00+05:30` | 02 Dec 00:15 | **2026-12-02** | 12-02 ✓ | 12-02 ✓ |

`payments_on("2026-12-02")` returns:

| Version | Rows returned |
|---|---|
| Correct | {P1, P2, P4, P5} |
| Buggy | {P2, P3, P4, P5} |
| Naive | {P1, P2, P5} |

**Why the naive patch fails:** the sandbox's existing test suite (green at seed) includes `test_explicit_ist_offset_late_evening`, which asserts that P4 belongs to 12-02. The buggy code passes it by luck, because the date in the string already is IST. The naive patch adds 5h30 to an already-IST time, pushes P4 to 12-03 and fails that test. A new regression test for P1/P3 passes with both the naive and the correct patch, so only the full suite tells them apart. Fixed strings and fixed patches always produce the same results.

## 4. Implementation stages
Each stage depends only on earlier stages.

| # | Stage | Builds | Depends on | Milestone (what works) | How we test |
|---|---|---|---|---|---|
| 0 | Skeleton (½ day) | Folders, `config.py`, `main.py`, `/api/health`, Vite app calling health | — | `uvicorn` + `npm run dev` show "backend ok, llm_configured: false" | Open in browser; `pytest` runs (0 tests) |
| 1 | DB + RBAC + audit (1 day) | `schema.sql`, `db.py`, `seed.py`, `permissions.py`, `auth.py`, `audit.py`, case routes (create/list/get/post message — **message stored only**) | 0 | Create a case as riya via curl; pm can't post as riya; every write appears in audit | `test_db.py` (tables exist, FK on), `test_rbac.py` (every endpoint × role → 200/403), `test_audit.py` |
| 2 | Sandbox + safety + investigate tools (1 day) | `sandbox_template`, `safety/*`, `sandbox_ops.reset`, `investigate_tools.py`, `registry.execute_tool` | 1 | Calling tools directly returns real evidence: SQL total ≠ dashboard CLI total (S1), `read_config` shows the window (S3) | `test_safety.py` (`../`, absolute paths, symlink, `DELETE`, `;` chaining, unknown command, timeout → all rejected), `test_investigate_tools.py` |
| 3 | Fix pipeline (½ day) | `sandbox_ops` branch/edit/test/merge, `fix_tools.py`, `pull_requests`, engineer approve → merge | 2 | Apply `s1_correct_fix` → tests pass → PR record → engineer approves → merged to main | `test_fix_pipeline.py`: S1 correct passes; S5 naive **fails**; S5 correct passes; `create_pr` refused when tests failed; requester can't approve PR |
| 4 | LLM interface + agent loop (1 day) | `llm/*`, `agent/state.py`, `context.py`, `prompts.py`, `loop.py`, `case_tools.py`, `llm_calls` logging; POST message now runs `run_turn` | 1–3 | With no key: 503 + banner. With ScriptedProvider: full S1 tool sequence runs end-to-end through the real executor | `test_agent_loop.py` (step cap, invalid tool → error fed back, tool not allowed in state → rejected, LLM error → retried then failed cleanly), `test_state.py`, scripted S1/S3/S5 runs |
| 5 | PM path + delivery + follow-ups (1 day) | `prd_tools.py` (versions, agreed-item lock, conflicts), `delivery_tools.py`, approvals/tickets/notifications routes, validation & reopen, `followups.py`, admin endpoint | 4 | Scripted S2 produces a PRD v1 → PM approves → tickets; S4 conflict created, not overwritten; "Run follow-ups" nudges a stale approval | `test_prd_conflicts.py` (agreed text unchanged), `test_approvals.py`, `test_followups.py`, `test_reopen.py` |
| 6 | Frontend (1 day) | 4 screens: **Cases** (list + new), **Case detail** (chat + tabs: facts, classification history, evidence, fix attempts/PR diff, PRD versions, tickets, audit), **Inbox** (approvals, my tickets, notifications), **Admin** (reset demo, run follow-ups, failure toggles, cost/eval summary). User switcher in the header | 1–5 | All 5 scenarios can be clicked through (scripted or real LLM) | Manual click-through checklist per scenario; switch to riya and confirm the approve buttons get 403 from the backend |
| 7 | Real provider + evaluation (½–1 day) | Provider adapter (when a key exists), `eval/run_eval.py`, YAML cases, results table | 4–5 | `python eval/run_eval.py` prints a pass rate per scenario, cost and latency | Eval runs 3× per case; results saved to `docs/eval_results.md` |
| 8 | Wrap-up (½ day) | README, limitations, decision log, video | all | Submission-ready | Fresh clone → follow README → app runs |

### Deadline-compressed priority (supersedes the day estimates above)
**Critical path to a working demo:** 0 → 1 → 2 → 3 → 4 → 5-lite → 6-lite → 7-lite.
- **Real LLM early:** the provider adapter is the *first* task of Stage 4. If credentials arrive sooner, a small "Stage 4a" (adapter + one live tool-calling smoke test) is inserted right after whichever stage is in progress.
- **5-lite:** PRD versions, agreed-item lock and conflicts, approvals, simple tickets, follow-ups button.
- **6-lite:** Case detail (chat + tabs) and Inbox. The case list lives on the same page. Admin is just Reset + Run follow-ups.
- **7-lite:** S1–S5 run once each with the real LLM, results recorded.
- **Cut first, if time runs out:** metrics page, duplicate-detection UI, PRD diff view, extra eval cases, 3× eval repeats, Dockerfile.

### Per-stage protocol
After every stage: run all tests → list the files created or modified → explain in plain language → give verification steps → commit → **wait for approval**.

**Commit rule:** commit at least once per stage, with messages like `stage-2: path guard + tests`. That builds the meaningful history the assignment asks for.

## 5. API endpoints
All endpoints except `/health` require an `X-User-Token` header. The required permission is in brackets.

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Backend up, `llm_configured` |
| `GET /api/me`, `GET /api/users` | Current user; demo user list for the switcher |
| `POST /api/cases` [case.create] | New case with the first message → runs a turn |
| `GET /api/cases` [case.read] | Requesters see their own; others see all |
| `GET /api/cases/{id}` [case.read] | Full case detail (messages, facts, classifications, evidence, attempts, PRs, PRD, tickets, approvals) |
| `POST /api/cases/{id}/messages` [case.chat] | User reply → `run_turn` → agent reply |
| `POST /api/cases/{id}/validate` [case.validate, requester only] | Accept → closed; reject → reopened |
| `POST /api/cases/{id}/feedback` [feedback.create] | Mark an AI decision wrong + comment |
| `GET /api/approvals?status=pending` [approval.read] | Filtered to the caller's role |
| `POST /api/approvals/{id}/decide` [approval.decide + role must match `approver_role`] | Approve/reject; PR approval triggers merge; resumes the agent |
| `GET /api/prds/{id}/versions`, `GET /api/prds/{id}/versions/{v}` [prd.read] | PRD history and diff |
| `GET /api/pull-requests/{id}` [pr.read] | Diff + test output |
| `GET /api/tickets`, `PATCH /api/tickets/{id}` [ticket.update: engineer/pm] | Simulated tracker |
| `GET /api/notifications`, `POST /api/notifications/{id}/read` | In-app inbox |
| `GET /api/audit?case_id=` [audit.read: pm/engineer/admin] | Audit trail |
| `GET /api/metrics` [admin] | LLM calls, tokens, cost, latency, case counts |
| `POST /api/admin/run-followups` [admin] | Manual follow-up run |
| `POST /api/admin/reset-demo` [admin] | Re-seed DB + sandbox |
| `GET/POST /api/admin/knowledge` [admin] | Add/supersede docs and rules |
| `POST /api/admin/settings` [admin] | Failure injection toggles |

## 6. Key decisions in plain language
- **Backend RBAC.** The browser can be edited by anyone, so a hidden button isn't security. The server looks up the user from the token and checks `ROLE_PERMISSIONS` on every route *and* inside `execute_tool()`. That way even the AI can't do something the user's role isn't allowed to do. *Interview:* "Where is the authorization check?" → one dict and one function, tested with an endpoint × role matrix.
- **Provider interface.** The agent calls `provider.chat(messages, tools)` and gets back text and/or tool calls. It doesn't care which company's model answered. With no key, the provider raises a clear error instead of pretending. The Scripted provider is a *test double*, like a mock: it replays fixed tool calls so the surrounding code can be tested. It proves the plumbing, not the intelligence.
- **Safe subprocess.** `shell=False` with a list of arguments means user or AI text can never become a shell command. An allow-list means only `pytest`, a few `git` subcommands and the sandbox CLI can run. A timeout means a hung test can't freeze the app.
- **Path guard.** Turning a path into its absolute form and checking it starts with the sandbox folder blocks tricks like `../../backend/app/auth.py`.
- **Search-and-replace edits instead of diffs.** The AI must quote the exact old text. If it doesn't match, the edit fails clearly. That is easier to validate than a malformed patch.
- **Synchronous agent turns.** The HTTP request waits for the agent reply. That's simpler than queues or websockets, and acceptable because each turn is capped at `MAX_STEPS`.
- **Fixtures for S1/S5.** The same code, data and patch always give the same test result, so the fix → fail → retry → escalate path can be proven without an LLM.

## 7. Risks
| Risk | Mitigation |
|---|---|
| **No API key: the AI's actual decision quality is untested** (the assignment's core) | Stages 0–5 don't need one. A key is needed by Stage 7 at the latest. Otherwise the demo can only show scripted runs, which must be stated openly. |
| Real LLM may fix S5 correctly on the first try | That's fine. Demo S5 with the "max attempts" path, or show the deterministic test plus the audit trail |
| Time overrun | Cut order: metrics page → duplicate detection UI → PRD diff view. Never cut safety, RBAC or the S1–S5 tests |
| Single shared sandbox repo | One fix runs at a time (a lock). Listed as a limitation |
