# Architecture Optimisation Review — APPROVED and applied (P0 + P1), with user corrections

> **Corrections applied:** (1) the agent's authorization also requires case-level access via the initiating human; (2) confidence is not the fix gate — a multi-condition gate is used and confidence is recorded for evaluation; (3) `agent_steps` stores sanitized, bounded structured results plus excerpts, kept separate from `audit_log`; (4) the OpenAI-compatible adapter parses defensively and detects unsupported tool calling; (5) `attempt_fix` has staged partial-failure handling with rollback, and the DB guarantees a failed attempt can never yield an approvable PR. The current design is in `architecture.md`, `agent_workflow.md` and `data_model.md`; the text below is the original proposal.

# Original proposal

Scope: `architecture.md`, `agent_workflow.md`, `data_model.md`, `implementation_plan.md`, and the Stage 1 code.
Verdict: the overall shape (one agent, SQLite, sandbox, backend RBAC) is right. The weaknesses sit in the **seams**:
- the same rules are written down in two places
- too many tools are left for the LLM to decide
- the agent has no identity of its own
- evidence and traces are not tied to decisions

Fixing these makes the POC **smaller**, not bigger: 21 → 16 tables, ~25 → 13 tools.

Legend: **P0** = do now, before Stage 2 · **P1** = cheap, improves demo reliability, do during the stages it belongs to · **P2** = future / only if time remains.

---

## P0 — Essential

### 1. Give the agent its own identity for RBAC
- **Current:** routes check the *human's* role. The tool executor "checks role" without saying whose. When `riya` (requester) sends a message, the agent then wants `attempt_fix`. Is that allowed? The design doesn't say.
- **Proposal:** add a non-login `agent` role to `ROLE_PERMISSIONS`: read the sandbox, attempt fixes on branches, draft PRDs, create tickets, request approvals, notify. It **never** has `approval.decide`. Human roles govern the API; the `agent` role governs tools.
- **Why better:** it removes the ambiguity, and it makes "the AI can't approve its own PR" a single line in one dict that a test can check.
- **Complexity:** very low (one dict entry). **Necessary:** yes. Without it, RBAC for tool calls is undefined.

### 2. One tool registry, with typed arguments
- **Current:** `registry.py` holds `{name: (fn, schema, permission)}`. `state.py` separately holds `ALLOWED_TOOLS[status]`. JSON schemas are hand-written. That makes three places to keep in sync.
- **Proposal:** one entry per tool, defined in the tool's own module:
  `Tool(name, description, args_model, handler, permission, allowed_statuses, kind)`.
  - `args_model` is a **Pydantic** model (already installed with FastAPI). `args_model.model_json_schema()` produces the schema sent to the LLM, and `args_model(**raw_args)` validates the call. One definition does both jobs.
  - `kind` ∈ `read | write | end_turn` drives tracing and evidence (see #5).
  - The registry offers the LLM **only the tools allowed in the current status**. The executor still re-checks.
- **Why better:** no duplicated lists. Invalid arguments are caught with a clear message that goes back to the LLM. A smaller tool menu means fewer wrong calls. In the live "modify a workflow" exercise you change one field.
- **Complexity:** low. **Necessary:** yes. It's the backbone of reliable tool calling.

### 3. Fewer tools; mandatory consequences handled by code
- **Current:** about 25 tools, including `run_tests`, `create_pr`, `request_approval`, `notify` and `find_similar_cases` as separate LLM choices. The LLM could skip tests, create a PR after a failure, or forget to ask for approval. Each extra tool also lowers tool-selection accuracy.
- **Principle:** *the LLM decides what to investigate and what to conclude; code performs the consequences that must always happen.*
- **Proposed tool set (13):**

| Group | Tools |
|---|---|
| Conversation | `respond_to_user(message, kind: question/update/resolution, missing_info[])`, the only way to end a turn; `record_facts(facts[])` |
| Decision | `classify(category, rationale, confidence, evidence_refs[])`, `escalate(summary, evidence_refs[])` |
| Knowledge | `search_knowledge(query)`: docs, rules, past cases, open cases, lessons (replaces `find_similar_cases`) |
| Investigation | `query_sandbox_db(sql)`, `read_logs(pattern)`, `read_file(path)` (code + config), `search_code(term)`, `call_sandbox_api(command, args)` |
| Action | `attempt_fix(hypothesis, edits[], evidence_refs[])`, `update_prd(sections, requirements[])`, `create_tickets(tickets[])` |

- **`attempt_fix` is one atomic step in code:** create branch → apply edits → run the full suite → record the attempt. If it passes, create the PR record and the engineer approval. If it fails, revert to main and return the test output. **There is no `create_pr` tool, so a PR from a failing branch is impossible by construction.**
- **`update_prd`** detects conflicts with agreed items itself and creates the approval itself.
- Removed as LLM tools (now automatic): `run_tests`, `create_pr`, `request_approval`, `notify`, `update_ticket_status`, `read_config`, `read_code`, `run_reproduction`. Reproduction becomes evidence: sandbox API output vs SQL truth.
- **Why better:** the safety rules are guaranteed by code rather than hoped for from the prompt. It is also easier to explain and test.
- **Complexity:** reduces work. **Necessary:** yes.

### 4. One `transition()` function and fewer statuses
- **Current:** 11 statuses; it's unspecified who changes `cases.status`, so every tool could do it in its own way.
- **Proposal:**
  - `workflow.py` holds `TRANSITIONS` and **one** function, `transition(conn, case, new_status, reason, actor)`. It validates the move, updates the row and writes the audit entry. Nothing else may write `cases.status`.
  - Statuses go from 11 to 8: drop `classified` (it only lasted for an instant), `reopened` (becomes an audit event that moves the case back to `investigating` or `defining_requirements`), and `duplicate` (becomes `closed` with `category = duplicate` and `duplicate_of` set).
  - Final list: `gathering, investigating, defining_requirements, awaiting_approval, in_delivery, awaiting_validation, escalated, closed`.
  - Approval decisions (`POST /approvals/{id}/decide`) also go through `workflow.py`, then call `run_turn(case, event="approval_decided")`.
- **Why better:** a single place where the process lives. Statuses are coarse phases, not step-by-step scripts, so the LLM still chooses its own path inside each phase (the answer to "is this hardcoded?").
- **Complexity:** low. **Necessary:** yes.

### 5. A single execution trace; evidence is a view of it
- **Current:** `evidence` (written by whom?), `llm_calls` and `audit_log` are separate. Classifications point at `evidence_ids`, but nothing guarantees those ids exist or belong to the case.
- **Proposal:**
  - Replace `evidence` + `llm_calls` with **`agent_steps`**: `(id, case_id, turn_id, step_no, kind: llm|tool, tool_name, args_json, result_excerpt, ok, error, reason, input_tokens, output_tokens, cost_usd, latency_ms, created_at)`.
  - The executor writes one row **automatically** for every LLM call and every tool call.
  - Every investigation result returned to the LLM is tagged `[E<step_id>]`. **Evidence = the `read` steps.**
  - `classify`, `escalate` and `attempt_fix` **must** cite `evidence_refs`. The executor rejects references that don't exist or belong to another case. Bug and config classifications need at least one reference once the case is past `gathering`.
  - Every tool's arguments include a one-line `reason` ("why I'm calling this"). That gives explainability without depending on any provider's hidden reasoning.
  - `audit_log` stays for **business events by people or workflow**: status changes, approvals, permission denials. The trace records *how the agent worked*; the audit log records *what happened and who decided*.
- **Why better:** every decision traces back to concrete tool outputs, there's one table for cost and latency, and the code collects evidence rather than relying on the LLM to do it.
- **Complexity:** low. **Necessary:** yes. It's the core of "evidence-based and explainable".

### 6. Escalation triggers in code; confidence as advice only
- **Current:** decisions lean on the LLM's self-reported confidence (< 0.6). LLM confidence is poorly calibrated.
- **Proposal:** escalation is **triggered by code** when any of these happen:
  1. fix attempts are used up (`MAX_FIX_ATTEMPTS = 2`)
  2. a turn exceeds its step limit, or a case exceeds its token limit
  3. 3 tool errors in a row
  4. more than 2 reclassifications
  5. the requester rejects the fix twice

  The LLM can also escalate voluntarily. Confidence is still recorded and shown, and it **gates** write tools: `attempt_fix` requires `category = bug`, confidence ≥ 0.6 and at least one evidence reference. It's also measured against outcomes in evaluation (a calibration table).
- **Why better:** escalation becomes predictable and testable, which S5 depends on. The confidence number is used where it helps and never trusted alone.
- **Complexity:** low. **Necessary:** yes.

### 7. Simplify the schema (21 → 16 tables)
| Change | Reason |
|---|---|
| `evidence` + `llm_calls` → `agent_steps` | #5 |
| `pull_requests` merged into `fix_attempts` (`pr_status: none/open/merged/rejected`, `diff_text`, `reviewed_by`) | Always exactly one PR per passing attempt |
| `conflicts` merged into `requirement_items`: new statuses `conflicted`/`rejected` + `conflicts_with_id` | A conflict is simply "a proposed item that contradicts an agreed item". Approval accepts it (old → `superseded`) or rejects it |
| `feedback` → `knowledge_docs` with `doc_type = 'lesson'` (+ `case_id`, `created_by` columns) | Lessons become searchable automatically, which is how "learning from wrong decisions" actually works |
| `ticket_deps` → `tickets.blocked_by_id` | One blocker per ticket is enough for the POC |
| `knowledge_docs` gains `doc_type = 'case'` | Code indexes each case at creation and updates it on close, so duplicate detection and "previously resolved bugs" come from the same search |
| `prds.sections_json` = live content; `prd_versions.content_md` = read-only rendered snapshot | One source of truth for live content (sections + `requirement_items`); history is snapshots |

- **Kept tables (16):** users, settings, knowledge_docs (+fts), cases, messages, case_facts, classifications, agent_steps, fix_attempts, prds, prd_versions, requirement_items, tickets, approvals, notifications, audit_log.
- **Complexity:** low (edit `schema.sql` and `test_db.py`; about 30 minutes). **Necessary:** yes, now, before other code depends on the extra tables.

### 8. A provider interface that keeps behaviour the same across providers
- **Current:** `chat(messages, tools) -> LLMResponse` with no defined message format or conventions.
- **Proposal:**
  - **A neutral message format of our own:** `{role: system|user|assistant|tool, content, tool_calls, tool_call_id}`. Adapters convert to and from each provider's format.
  - **Turns always end through a tool:** tool use is required on every step (`tool_choice = required`) and turns end only via `respond_to_user`. That gives the same behaviour on every provider: no free-text ambiguity, and the turn always ends with structured data.
  - Temperature 0. At most 3 tool calls per LLM response, executed one at a time. Tool results are cut to about 3,000 characters.
  - **First real adapter:** one *OpenAI-compatible* HTTP adapter built on `httpx` (already a dependency; no SDK). That single format is accepted by many hosted and local model servers, so it widens the choices while you have no key. Which providers or local models have good enough tool calling must be **verified when the key is chosen**; small local models are often unreliable at it.
- **Why better:** you can switch providers by changing an environment variable, and the agent loop has no provider-specific branches.
- **Complexity:** low–medium. **Necessary:** yes, given the missing-key risk.

---

## P1 — Recommended, low cost

### 9. Context builder with a fixed budget, plus automatic first retrieval
- **Current:** "facts + recent messages + retrieved knowledge", with no limits and no rule for when retrieval happens.
- **Proposal:** the prompt is built in this fixed order:
  1. system prompt (common part + the mode for the current phase)
  2. case header (status, category, latest classification)
  3. **all facts**
  4. open approvals and conflicts
  5. last 10 messages
  6. last 15 trace steps as one-line summaries with their `[E#]` tags
  7. on the first turn only, the **top 3 knowledge hits retrieved by code** from the first message

  Within a single turn, full tool results stay in context.
- **Why better:** prompt size stays bounded, which controls cost. Automatic retrieval makes the S3 rule and duplicate cases reliably visible, which helps reproducibility.
- **Complexity:** low. **Necessary:** yes for S3 reliability; build it in Stage 4.

### 10. Record-and-replay provider (instead of a hand-written scripted one)
- **Current:** `ScriptedProvider` replays hand-written scripts.
- **Proposal:** `ReplayProvider` returns LLM responses saved from earlier runs. Every live run already stores them in `agent_steps`, and an export command writes them to `eval/recordings/*.json`. Hand-written scripts use the same file format.
- **Why better:** each live run of S1–S5 can be replayed without the LLM, deterministically and for free. That gives a fallback for the demo video if the API misbehaves, and regression tests after code changes. Replays are labelled clearly in the UI.
- **Complexity:** low (about the same as `ScriptedProvider`). **Necessary:** strongly recommended.

### 11. Per-case turn lock
- **Problem:** two requests on the same case (a double click, or a PM and the requester at once) would run two agent loops on the same state.
- **Proposal:** an in-memory `dict[case_id, threading.Lock]`. If the lock is busy, return `409 agent_busy`. One process means this is enough.
- **Complexity:** very low. **Necessary:** yes, cheap insurance.

### 12. Follow-ups handled in code, without the LLM
- **Current:** "Run follow-ups" calls the agent for every stale case. That costs LLM calls and gives non-repeatable results.
- **Proposal:** run the rules in `followups.py` directly:
  - pending approval older than X → notify the approver
  - blocked ticket → notify the PM
  - all tickets done → `awaiting_validation` + notify the requester
  - no validation after X → reminder

  The LLM is involved only when a human replies.
- **Why better:** free, deterministic and easy to test, and it still satisfies the "ownership" requirement.
- **Complexity:** low. **Necessary:** yes. It replaces the planned version.

---

## P2 — Optional / future
| Item | Why deferred |
|---|---|
| LLM-as-judge scoring of PRD quality | Use deterministic checks first (required sections present, no numbers that don't trace to the user) |
| Rolling LLM summary of long cases | Facts + last-N messages are enough at demo scale |
| Embedding search | Keyword search works for a few dozen docs; synonym misses are documented as a limitation |
| Asynchronous agent turns / streaming | Synchronous turns (≤ 8 steps) are acceptable; show a spinner |
| Container-isolated sandbox | Path guard + allow-listed commands + read-only DB is enough for a POC; documented as a limitation |
| Routing between a cheap and a strong model | Use one model; just log the cost |
| Multiple blockers per ticket, PRD diff view, metrics page | Nice to have |

---

## Revised architecture

```mermaid
flowchart TB
  UI[React + Vite] -->|REST + X-User-Token| API[FastAPI routes<br/>human RBAC]
  API -->|user decisions| WF
  API -->|events: user_message ·<br/>approval_decided · validation| CTRL

  subgraph Agent
    CTRL[Agent controller<br/>run_turn · step budget · turn lock]
    CTX[Context builder<br/>fixed budget + auto first retrieval]
    PROV[LLM provider interface<br/>neutral messages · tool use required]
    EXE[Tool executor<br/>validate args → agent RBAC → status gate<br/>→ evidence refs check → run → trace]
    REG[Tool registry<br/>13 tools · Pydantic args · allowed statuses]
  end

  CTRL --> CTX --> DB
  CTRL --> PROV
  PROV --> OAI[OpenAI-compatible adapter<br/>httpx]
  PROV --> REP[Replay provider<br/>tests · eval · demo fallback]
  CTRL --> EXE --> REG
  EXE --> WF[Workflow<br/>transition · approvals · escalation triggers]
  EXE --> SAFE[Safety layer<br/>path guard · SQL guard · safe runner]
  SAFE --> SB[Sandbox repo<br/>code · logs · sandbox.db · tests]
  EXE --> TRACE[(agent_steps<br/>trace + evidence + cost)]
  WF --> AUD[(audit_log<br/>business events)]
  FU[followups.py<br/>rules, no LLM] --> WF
  DB[(app.db)]
```

**Who owns what (no overlaps):**

| Module | Owns | Never does |
|---|---|---|
| `agent/loop.py` (controller) | The LLM ↔ tool cycle, budgets, the lock | Change status directly, check permissions |
| `agent/context.py` | Building the prompt | Write anything |
| `tools/registry.py` + executor | Validation, agent RBAC, status gate, trace | Business rules |
| `workflow.py` | Status transitions, approvals, escalation triggers | Call the LLM |
| `safety/` | Every file, SQL and subprocess access to the sandbox | Know about cases |
| `routes/` | Human RBAC, HTTP | Contain agent logic |

---

## Exact document changes (applied only after approval)
| Document | Change |
|---|---|
| `architecture.md` | Replace the diagram and the components table with the revised ones above; add the module ownership table; add the agent identity rule |
| `agent_workflow.md` | §1: loop ends only via `respond_to_user`, events list. §2: 8-status diagram. §3: confidence-as-advice + code escalation triggers. §4: replace the tool table with the 13-tool table, marking automatic consequences. §6: add turn lock, consecutive tool errors, reclassification limit |
| `data_model.md` | New ER diagram with 16 tables; remove `evidence`, `llm_calls`, `pull_requests`, `conflicts`, `feedback`, `ticket_deps`; add `agent_steps`; update `fix_attempts`, `requirement_items`, `tickets`, `knowledge_docs`, `prds` columns; status list |
| `implementation_plan.md` | Folder: `tools/` gains a `Tool` registry, add `workflow.py`, `scripted.py` → `replay.py`, add `providers_openai_compat.py`. Stage 1 follow-up: schema change + `agent` role. Stage 3: `attempt_fix` pipeline. Stage 4: context budget, replay, lock. Stage 5: rule-based follow-ups. Endpoints: `GET /cases/{id}/trace` (pm/engineer/admin), `POST /admin/export-recording` |
| `technical_decisions.md` | Add TD-13 agent identity, TD-14 code-performed consequences, TD-15 trace-as-evidence, TD-16 code-triggered escalation, TD-17 neutral provider format; record the rejected alternatives (below) |
| `evaluation_plan.md` | Assertions read `agent_steps`; add an evidence-citation check, confidence calibration and replay-based regression runs |
| Stage 1 code | `schema.sql`, `permissions.py` (`agent` role), `test_db.py` |

---

## Deliberately NOT building (and the one-line reason, for the interview)
1. **LangChain / LangGraph / CrewAI / AutoGen.** The loop is about 60 lines; a framework hides exactly what you must explain.
2. **Multi-agent (planner/critic/coder agents).** More prompts and handoffs, more failure points; no scenario needs it.
3. **Vector database or embeddings.** The corpus is tiny; FTS5 + LLM query rewriting is enough.
4. **Message queues, Celery, Redis, background scheduler.** Single process, synchronous turns, manual follow-ups.
5. **Microservices, Kubernetes, Docker sandbox isolation.** One service; isolation listed as a limitation.
6. **Real GitHub, Jira, Slack, email or WhatsApp integrations.** Simulated with tables, and labelled.
7. **An ORM or migration tool (SQLAlchemy, Alembic).** Plain SQL; reset-and-seed instead of migrations.
8. **A general shell or code-execution tool for the agent.** Only allow-listed commands.
9. **An agent-callable `create_pr`, `merge` or `approve` tool.** Consequences come from code; approvals come from humans.
10. **Self-reflection or critic loops, prompt auto-tuning, fine-tuning.** Learning means lesson docs plus retrieval.
11. **Provider fallback chains or model routers.** One adapter, one model, cost logged.
12. **Websockets/streaming, a React router or state library, a rich PRD editor.** Not needed for 4 screens.
13. **A generic plugin system for tools.** A plain list of `Tool` entries is enough.
