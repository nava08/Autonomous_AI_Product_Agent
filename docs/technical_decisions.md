# Technical Decisions (decision log, v0 — proposed, not implemented)

Format: **Why needed · Why not simpler · How · Interview point**

## TD-1 Single agent with tool calling (rejected: multi-agent, LangGraph/CrewAI)
- **Why:** The assignment requires dynamic decisions and tool calling.
- **Why not simpler (a fixed if/else pipeline):** It breaks the "not hardcoded" requirement and can't adapt (S3 reclassification).
- **Why not more complex (multi-agent):** More prompts, more failure points, and harder to debug or explain. One agent with mode-specific prompts covers bug and PM work.
- **How:** `agent.py` holds `run_turn()` with a loop over the provider's native tool-calling API. Tools are plain Python functions plus JSON schemas.
- **Interview:** Know the loop, `MAX_STEPS`, and how the tool result goes back into context.

## TD-2 State machine as guardrail
- **Why:** Gives predictability, approvals and auditability.
- **Why not let the LLM do anything:** It could create a PR before tests or skip approvals.
- **How:** A dict `ALLOWED_TOOLS[status]` and `TRANSITIONS`, checked in `execute_tool()`.
- **Interview:** "LLM proposes, code disposes." Be ready to modify a workflow live by editing this dict.

## TD-3 SQLite (rejected: Postgres, vector DB)
- **Why:** Persistent state, history and audit are needed.
- **Why not in-memory/JSON:** No queries or concurrency safety, and lost on restart.
- **Why not Postgres:** Unneeded for a demo. Switching later is low cost (plain SQL).
- **How:** `sqlite3` with hand-written SQL in `db.py`, WAL mode.
- **Interview:** Know the schema and why versions and the audit log are append-only.

## TD-4 Keyword search (SQLite FTS5) instead of embeddings
- **Why:** Knowledge retrieval and duplicate detection.
- **Why not a vector DB:** The corpus is small (tens of docs). FTS plus LLM judgement on the top-k is enough, explainable and free.
- **How:** `knowledge_fts` virtual table, BM25 ranking, top 5 into the prompt. Rows with `superseded_by` are excluded or flagged as outdated.
- **Interview:** Limitation: synonyms ("dialer" vs "calling"). Mitigation: the LLM rewrites the query. Embeddings would be the upgrade path.

## TD-5 Structured `case_facts` memory
- **Why:** Avoid redundant questions and keep prompts small across sessions.
- **Why not full chat history:** Grows without limit, costly, and the LLM still re-asks.
- **How:** `record_fact` tool. Facts are listed at the top of each prompt. Only the last N messages are included.
- **Interview:** This is context management.

## TD-6 Sandbox app with real git, pytest and logs
- **Why:** The assignment needs real reproduction, fix and test steps, and forbids production changes.
- **Why not mocked tool outputs:** That would be a scripted demo, which the evaluators explicitly reject.
- **How:** `sandbox_template/` folder holding a ~300-line Python "Collections" package with a CLI, seeded bugs, logs, `sandbox.db` and tests. Fixes go on `git` branches. Tests run via `subprocess` with a timeout.
- **Interview:** Safety: path allow-list, read-only DB connection, SELECT-only check, no merge tool.

## TD-7 Versioned PRD + locked agreed items
- **Why:** S4 and "don't lose agreed decisions".
- **Why not a single editable PRD text:** Silent overwrites and no diff.
- **How:** `prd_versions` plus `requirement_items` with status. Updating an agreed item creates a conflict.

## TD-8 Simple RBAC (4 roles, seeded users, token header)
- **Why:** Required, and approvals need identity.
- **Why not OAuth/SSO:** Out of scope for 7 days.
- **How:** `ROLE_PERMISSIONS` dict, checked in the API and tool executor. A UI dropdown switches the demo user.

## TD-9 Observability via own tables
- **Why:** Audit, cost and latency requirements.
- **Why not LangSmith/Datadog:** Extra dependency. Tables are enough and are queryable in the UI.
- **How:** `audit_log` and `agent_steps` (superseded `llm_calls`, see TD-15), written by `workflow`/routes and the tool executor.

## TD-10 Follow-ups via periodic job (superseded by D-5 and TD-20: manual, rule-based)
- **How:** A background asyncio task (or an admin "run follow-ups" button) every N min finds cases waiting more than X on approval, tickets or validation, then calls `run_turn` with a system event. The agent decides whether to nudge, update the requester or escalate.
- **Why not Celery/queues:** One process is enough.

## Revisions after Phase 1 review (approved decisions)
- **D-1 Provider interface.** `LLMProvider.chat(messages, tools) -> LLMResponse(text, tool_calls, usage)`. The agent only knows this interface. Implementations: `NotConfiguredProvider` (clear error), `ScriptedProvider` (tests only; superseded by `ReplayProvider`, TD-20), and a real adapter later (TD-17). *Why:* adding an API key later changes one file, not the agent.
- **D-2** Plain `sqlite3` + `schema.sql`. **D-3** Two deterministic seeded bugs. **D-4** Fictional 08:00–19:00 rule. **D-5** Manual "Run follow-ups" action (TD-10 scheduler removed). **D-6** Local git + DB PR records. **D-7** Deployment deferred. **D-8** React + Vite, 4 screens, no router library.

## TD-11 Sandbox safety layer
- **Path guard:** `resolve()` every path, reject anything outside `SANDBOX_ROOT` (including `..` and symlink escapes), allow-list file types (`.py .json .log .md`), size limit.
- **Safe runner:** `subprocess.run([...], shell=False, cwd=SANDBOX_ROOT, timeout=30, env=minimal)`. Only allow-listed commands (`pytest`, a fixed set of `git` subcommands, the sandbox CLI). Output truncated.
- **SQL guard:** layered protections. The keyword check is only a fast first filter, not the protection:
  1. **Read-only connection:** `sqlite3.connect("file:<sandbox.db>?mode=ro", uri=True)` plus `PRAGMA query_only = ON`. SQLite itself refuses any write.
  2. **Authorizer callback:** `conn.set_authorizer()` allows only `SQLITE_SELECT`, `SQLITE_READ` and `SQLITE_FUNCTION`. It denies ATTACH, PRAGMA, INSERT/UPDATE/DELETE, CREATE/DROP and transactions, even if they're hidden inside a CTE.
  3. **Single statement:** reject if `;` appears anywhere other than as one trailing character. Python's `execute()` also refuses multiple statements, which is a second line of defence.
  4. **Limits:** max SQL length 2,000 chars; the result is read with `fetchmany(200)`; a `set_progress_handler` aborts queries after a fixed number of steps (stops runaway joins); values are truncated in the tool output.
  5. **Separate database file:** the agent's connection can only open `sandbox.db`, never `app.db`.
- **Interview:** This is defence in depth, not real isolation. No container. Listed as a known limitation.

## TD-12 Deterministic S1/S5 tests
- Bugs are seeded in fixed code with fixed data. Patch fixtures go through the real pipeline, so pytest asserts the exact outcome: the S1 correct fix passes; the S5 naive fix fails then escalates; the S5 correct fix passes.

## Architecture review decisions (approved, with corrections) — see `architecture_review.md`
| ID | Decision | Rejected alternative and why |
|---|---|---|
| TD-13 | **Agent identity:** non-login `agent` actor with `AGENT_PERMISSIONS`. Every action also needs the target case to be the turn's case, and the **initiating human** to have access to it | Using the human's role directly (ambiguous; a requester can't fix code). A "super-agent" with full access (it could reach cases its user can't see) |
| TD-14 | **Code performs mandatory consequences** (tests, PR, approvals, notifications); 13 tools | 25 fine-grained tools (the LLM could skip tests or open a PR on failure, and selection gets less accurate) |
| TD-15 | **Trace = evidence:** `agent_steps` stores sanitized, bounded `result_json` + excerpt; decisions cite `E<id>`, validated for ownership | Separate evidence table filled by the LLM (unverifiable). Merging with `audit_log` (mixes how vs who) |
| TD-16 | **Fix gate is multi-condition**: bug classification, valid evidence, hypothesis, status, authorization, attempt limit, clean sandbox. Confidence is only recorded. **Escalation triggers in code** | A confidence threshold as the gate (LLM confidence is poorly calibrated) |
| TD-17 | **Neutral message format + defensive OpenAI-compatible adapter** (httpx) | A vendor SDK per provider (lock-in). Assuming compatible servers behave the same (they differ on `tool_choice`, argument encoding, usage fields) |
| TD-18 | **Safety rules in the DB too:** triggers and CHECKs for PR-only-on-pass, outcome-final, agreed-lock, append-only logs, human-only decisions | Code-only checks (a single bug could break them) |
| TD-19 | **Schema 21 → 16 tables** | Keeping 1:1 or derivable tables (`pull_requests`, `conflicts`, `llm_calls`, …) |
| TD-20 | **Rule-based follow-ups**, per-case lock, replay provider, fixed-budget context | LLM-driven follow-ups (cost, non-deterministic). Background scheduler |

## Stage 3 decisions
| ID | Decision | Rejected alternative and why |
|---|---|---|
| TD-21 | **Fix transaction strategy:** checks → committed `in_progress` intent → git work → one DB transaction on success, or verified rollback + record on failure; recovery closes leftover `in_progress` rows | One DB transaction around git work (git isn't transactional; a long-held write lock). Recording only at the end (a crash would leave no trace) |
| TD-22 | **Precheck rejections create no attempt row** | Counting them (a typo in `old_text` would use up the 2-attempt limit) |
| TD-23 | **Only `collections_app/*.py` editable;** tests and config protected | Allowing test edits (the fix could weaken its own judge). Allowing config edits (S3 policy changes need humans) |
| TD-24 | **Exact search-and-replace, all edits computed in memory before writing** | Applying unified diffs (fragile, harder to validate) |
| TD-25 | **Human merge in `pr_review.py`, not a tool;** reviewer loaded from `users` + role match | An agent-callable approve or merge tool |

## Stage 4 decisions
| ID | Decision | Rejected alternative and why |
|---|---|---|
| TD-26 | **Save input first, run the agent second;** `agent_status` + retry endpoint | Returning 503 and dropping the request (user input lost when the LLM is down) |
| TD-27 | **Hard limits on every turn:** 8 steps, 3 calls per reply, 12 calls per turn, 60k tokens, $0.05, ≤2 provider retries, 1 format correction; per-case token cap | Unbounded "until done" loops (runaway cost; impossible to explain in an evaluation) |
| TD-28 | **Limits escalate with a plain explanation to the user;** provider errors **fail** (retryable) instead | Silently stopping (the user doesn't know what happened). Escalating on outages (engineers paged for an infrastructure blip) |
| TD-29 | **`bug → config` stored as `proposed` + PM approval;** fixes blocked meanwhile | Overwriting the category immediately (a model mistake would silently close a real bug) |
| TD-30 | **Context rebuilt from the DB every step** with fixed caps (10 messages, 15 step lines, 3 first-turn knowledge hits) | Keeping a growing in-memory transcript (lost on crash, unbounded cost) |
| TD-31 | **ReplayProvider with callable steps** for deterministic multi-step tests (a step can cite the E# ids the real tools just returned) | A mocked loop (wouldn't test the real executor, tools, git or DB) |
| TD-32 | **Tool output to the model:** `[E#]` tag + compact JSON, redacted, ≤3,000 chars | Raw tool output (secrets, token blow-up) |

## Stage 5 decisions
| ID | Decision | Rejected alternative and why |
|---|---|---|
| TD-33 | **Approval bound to `target_version`;** every new PRD version supersedes pending approvals; accepted conflicts create a re-approval | Approving "the PRD" (later edits would ride on an old approval) |
| TD-34 | **Requirements as keyed rows with history** (R1 → superseded/agreed rows), one active row per key (partial unique index) | Requirements inside PRD JSON (no per-item lock, no conflict history) |
| TD-35 | **Conflicts as separate `conflicted` rows + PM approval;** the change's author can't decide; the requester of a change is set by code (turn initiator) | Last-writer-wins edits (silent overwrite), or trusting the model to say who asked |
| TD-36 | **Honesty check in code:** a `stakeholder` metric target must appear in a user message or fact | Trusting the prompt alone (models invent plausible targets) |
| TD-37 | **Decisions under `BEGIN IMMEDIATE`** + conditional update | Read-then-write in a deferred transaction (two clicks could both apply) |
| TD-38 | **Requester validation separate from approvals;** only the requester; 2nd unresolved escalates | Treating PR/PRD approval as proof the problem is solved |
| TD-39 | **Follow-ups are rules, run manually, de-duplicated via the audit log** | Background scheduler (infrastructure) or LLM-written reminders (cost, non-deterministic) |
| TD-40 | **Split `update_prd` into four tools** (update, submit, conflict, tickets): 15 tools total | One multi-mode tool (harder to validate and explain) |

## Reliability decisions (after the first live evaluation: 2/24 checks passed)
The live model (Claude Haiku via OpenRouter) mostly asked the user questions instead of using its tools.
| ID | Decision (root cause it fixes) | Rejected alternative and why |
|---|---|---|
| TD-41 | **Read-only investigation tools also in `gathering`** — they were offered only after classification, so the model could not look at data before classifying and asked for IDs/dates instead. `attempt_fix` stays investigation-only. | Auto-classifying in code (hides judgement); more prompt text alone (the tools simply weren't there) |
| TD-42 | **"Act before asking" rule in `respond_to_user`** — a question on an unclassified case is refused until an evidence tool succeeded in that turn; the model gets the reason and continues. Updates/refusals are never blocked. | A minimum-tool-count rule for every reply (would block honest refusals, e.g. X2) |
| TD-43 | **`classify(..., intended_behaviour=true)`** — PM approval was only triggered for an accepted *bug* → config change; a model that recognised the policy directly skipped the PM. Now intended behaviour is always a proposal with evidence + PM approval (new transition `gathering → awaiting_approval`). A config *mistake* (X1) stays a normal config classification. | Treating every `config` as needing a PM (X1 misconfiguration would stall) |
| TD-44 | **`read_file` returns exact text** (+ `first_line_number`) — `N: ` prefixes were copied into `attempt_fix.old_text` ("found 0"); the error now explains this. | Stripping prefixes inside `attempt_fix` (silently guessing edits) |
| TD-45 | **Prompts as a work order** (search knowledge → sandbox → classify with E# → continue; ≤3 focused questions; unknowns as `tbd`; conflicts via `raise_requirement_conflict` in every phase where it exists) | Few-shot transcripts (token cost, overfitting to the scenarios) |

## Recommended stack
| Layer | Choice |
|---|---|
| Backend | Python 3.11, FastAPI, `sqlite3` |
| LLM | Provider interface. Adapter chosen when a key exists |
| Frontend | React + Vite, plain CSS, `fetch` |
| Sandbox | Python mini-app (CLI, no server) + pytest + git |
| Eval | Python script + YAML cases (`pyyaml`) |
| Deploy | Deferred |
