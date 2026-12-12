# Agent Workflow — v2

Principle: **the LLM decides what to investigate and what to conclude; code performs the consequences that must always happen.**

## 1. Events and the core loop (implemented, Stage 4: `app/agent/loop.py`)
A turn starts when a human creates a case, posts a message, or retries. The **initiating human** is passed along, and the agent inherits that person's case access.

**User input is committed before the agent runs.** If the turn fails, the case and messages are kept: `cases.agent_status='failed'`, `agent_error` holds the reason, and `POST /api/cases/{id}/agent/retry` runs it again. A second message while a turn is running is saved and answered with `202` (`agent: busy`).

```
run_turn(case_id, initiator):                      # one turn per case at a time (lock), else AgentBusy
  case closed -> skipped;  case token budget used -> escalate (no model call)
  for step in 1..8:                                # MAX_STEPS_PER_TURN
      turn tokens >= 60,000 or cost >= $0.05 -> escalate with explanation
      response = provider.chat(context_from_db + this_turn, tools_allowed_in_phase, max_tokens=min(1500, remaining))
      provider error (after <=2 retries in the adapter) -> turn FAILED (agent_status=failed, retry possible)
      no tool call -> one correction message; second time -> turn FAILED
      for up to 3 tool calls (more are refused; max 12 per turn):
          malformed JSON -> recorded as a failed step, error returned to the model
          else execute_tool()  (args -> agent capability + case access -> phase gate -> handler -> trace)
          respond_to_user ok -> turn COMPLETED (later calls in the same reply are skipped)
      3 tool errors in a row, or 12 tool calls used -> escalate with explanation
  8 steps used -> escalate with explanation
```
Every model call and tool call is an `agent_steps` row (tokens, cost, latency, sanitized arguments and results). Cost is the provider's figure when reported; otherwise tokens × configured price (`LLM_INPUT/OUTPUT_COST_PER_M`). **Escalation** = engineer ticket, case → `escalated`, plus a plain-language message to the user saying why and that nothing is lost.

## 2. Status phases (guardrails, not a script)

```mermaid
stateDiagram-v2
  [*] --> gathering
  gathering --> investigating: classified bug/config
  gathering --> defining_requirements: classified feature/enhancement
  gathering --> closed: duplicate
  gathering --> awaiting_approval: intended behaviour proposed (PM decides)
  investigating --> defining_requirements: reclassified
  defining_requirements --> investigating: reclassified
  investigating --> awaiting_approval: PR opened / reclassification needs PM
  defining_requirements --> awaiting_approval: PRD submitted / conflict
  awaiting_approval --> in_delivery: PRD approved → tickets
  awaiting_approval --> awaiting_validation: PR merged / config explanation confirmed
  awaiting_approval --> investigating: rejected
  awaiting_approval --> defining_requirements: rejected / conflict resolved
  in_delivery --> awaiting_validation: all tickets done
  awaiting_validation --> closed: requester confirms
  awaiting_validation --> investigating: requester rejects (reopen)
  awaiting_validation --> defining_requirements: requester rejects (reopen)
  investigating --> escalated: code trigger or agent decision
  escalated --> investigating: engineer gives guidance
  escalated --> in_delivery: engineer takes ticket
  closed --> investigating: reopened
```
Implemented in `app/workflow.py`. `transition()` is the **only** writer of `cases.status`; it validates the move and writes an audit row in the same transaction. Every phase except `closed` can also move to `escalated`, and `gathering` and `defining_requirements` can also move to `closed`.

## 3. Tools (15, all implemented), one registry
5 case tools (Stage 4), 5 investigation tools (Stage 2), `attempt_fix` (Stage 3), 4 PRD tools (Stage 5). Stage 5 split the planned `update_prd` into `update_prd`, `submit_prd_for_approval` and `raise_requirement_conflict` (one rule per tool).
Each tool is a single `Tool(name, description, args_model, handler, permission, allowed_statuses, kind)`. The Pydantic `args_model` produces the JSON schema **and** validates the call. Every tool's arguments include a `reason` (one line).

| Tool | Kind | Agent permission | Allowed in | What code does automatically |
|---|---|---|---|---|
| `respond_to_user(message, kind, missing_info[])` | end_turn | case.reply | all except closed | Saves the message; ends the turn. **Act before asking:** a `question` on an unclassified case is refused until an evidence tool succeeded in the same turn |
| `record_facts(facts[])` | write | facts.write | all except closed | Upserts `case_facts` |
| `classify(category, rationale, confidence, evidence_refs[])` | write | case.classify | gathering, investigating, defining_requirements | Validates refs; inserts history; moves phase; "intended behaviour" (`config` from an accepted bug, or `intended_behaviour=true`) is only *proposed*, needs evidence and creates a PM approval |
| `escalate(summary, evidence_refs[])` | write | case.escalate | all except closed | Creates an engineer ticket with trace links; moves to escalated |
| `search_knowledge(query)` | read | knowledge.read | all | FTS over docs/rules/cases/lessons; superseded docs flagged |
| `query_sandbox_db(sql)` | read | sandbox.read | gathering, investigating | Read-only connection + SQL guard (Stage 2) |
| `read_logs(pattern)` | read | sandbox.read | gathering, investigating | Path guard, line limit |
| `read_file(path)` | read | sandbox.read | gathering, investigating | Path guard (code + config); returns the exact text (no line-number prefixes) so it can be copied into `attempt_fix` |
| `search_code(term)` | read | sandbox.read | gathering, investigating | Path guard |
| `call_sandbox_api(command, args)` | read | sandbox.read | gathering, investigating | Safe runner, allow-listed CLI |
| `attempt_fix(hypothesis, edits[], evidence_refs[])` | write | sandbox.fix | investigating | The full pipeline in §5 |
| `update_prd(sections, new_requirements[], edits[], withdraw[], change_summary)` | write | prd.draft | defining_requirements | Partial section update; requirement keys R#; edits only for *proposed* items (history kept); every call = new version, pending PRD approvals become `superseded` |
| `submit_prd_for_approval(summary)` | write | approval.request | defining_requirements | Completeness check (sections, ≥2 alternatives, AC, metrics, edge cases, requirements, no open conflicts) + honesty check (a `stakeholder` metric target must appear in a user message/fact); PM approval bound to **this version**; case → awaiting_approval |
| `raise_requirement_conflict(item_ref, new_text, rationale)` | write | prd.draft | defining_requirements, awaiting_approval, in_delivery | Original untouched; replacement stored as `conflicted` with rationale; requester of the change = the initiating human (set by code); PM approval; both stakeholders notified |
| `create_tickets(tickets[])` | write | ticket.create | in_delivery | Only for the approved, current PRD version; every agreed requirement covered; refs/AC ids validated; no duplicate batch; dependencies → `blocked` |

`read` steps are stored with `is_evidence = 1`. Their results reach the LLM tagged `[E<step_id>]`.

## 4. Decisions, confidence and escalation
| Decision | Rule |
|---|---|
| Enough information? | `respond_to_user.missing_info` must be empty before `classify`; facts are checked before asking |
| Classification | Category + rationale + confidence + evidence. **Past `gathering`, bug/config classifications need ≥1 valid evidence reference** |
| Reclassification (S3) | Allowed any time new evidence appears; history kept. **Accepted `bug` → `config` (intended behaviour/compliance) is only stored as `proposed`**: a `reclassification` approval for PMs, case → `awaiting_approval`, `cases.category` stays `bug`, and fixes are refused while it's pending. The PM decision is applied in Stage 5 |
| **Fix gate** (all must hold; confidence is *not* a gate) | (1) latest classification = `bug`; (2) valid evidence references from this case; (3) non-blank root-cause hypothesis; (4) status = `investigating`; (5) `authorize_agent("sandbox.fix", …)` passes; (6) attempts < `MAX_FIX_ATTEMPTS`; (7) sandbox not marked dirty. Confidence is **recorded** on the attempt for evaluation (calibration) |
| **Code escalation triggers** | fix attempts used up · step budget per turn exceeded · token budget per case exceeded · 3 tool errors in a row · more than 2 reclassifications · requester rejected the fix twice · sandbox rollback failed. The agent may also escalate voluntarily |
| Conflict (S4) | `update_prd` never edits an agreed item (the DB trigger forbids it). It creates a `conflicted` item + PM approval and notifies both stakeholders |

## 5. `attempt_fix` pipeline: partial-failure handling (implemented, Stage 3: `app/fix_pipeline.py`)
Git and SQLite can't share a transaction, so the pipeline uses **checks → recorded intent → sandbox work → one database transaction or verified rollback**, and the database independently forbids an approvable failed attempt.

| # | Stage | On failure |
|---|---|---|
| 0 | **Checks** (process-wide lock held): case `investigating`; latest classification `bug`; evidence valid and from this case; < 2 attempts; no open PR; `sandbox_dirty` not set; edits valid (1–5, ≤ 5,000 chars, only `collections_app/*.py`, path guard, `old_text` matches **exactly once**, final content computed in memory); sandbox on a clean `main`. Also closes attempts left `in_progress` by a crash (`error/interrupted`): every git step is checked and the result verified (on `main`, clean, branch gone). If recovery fails, `sandbox_dirty=true`, that case is escalated and this and every later fix is rejected; recovery runs in its own transaction so these records survive the rejection | `FixRejected`: nothing changed, **no attempt row** (a malformed edit doesn't use up the attempt limit); recorded in the trace |
| 1 | **Intent**: `in_progress` attempt row committed | — |
| 2 | **Branch** `case-<id>-attempt-<n>` | `error/branch` → rollback |
| 3 | **Edit**: write the precomputed contents, capture the diff | `error/edit` → rollback |
| 4 | **Test**: full suite, timeout | exit 1 → `failed/test`; timeout / exit 2–5 / can't start → `error/test`; rollback |
| 5 | **Commit** only the edited files, then back to a clean `main` (the branch stays as the PR) | `error/commit` → rollback |
| 6 | **Success: one transaction**: attempt `passed` + `pr_status=open` + engineer approval + `awaiting_approval` + engineer notification + audit | if it fails: delete the branch, attempt `error/record`; no PR |

**Rollback:** `checkout -f main` → `reset --hard <start commit>` → `clean -fd` → delete the branch → **verify** (on `main`, at the start commit, clean, branch gone) → record `failed`/`error` with stage, test output and the attempted diff in one transaction.
- **2nd failure:** code escalates automatically (ticket + notifications).
- **Rollback can't be verified:** `error/rollback`, `sandbox_dirty=true`, case escalated, further fixes blocked until an admin reset.
- **Failure can't be recorded:** the row stays `in_progress` and is closed as `error/interrupted` by the next attempt's checks.

**Why only `collections_app/*.py` is editable:** config changes (such as the S3 calling window) need human approval, and the agent must not edit the tests that judge its own fix.

**Human review** (`app/pr_review.py`, not a tool): the reviewer is loaded from `users` and needs `approval.decide` **and** the approval's role (engineer) or admin.
- **Approve:** `merge --no-ff`. If the merge fails it's aborted; if recording the approval fails, `main` is reset to the commit before the merge. Then → `awaiting_validation` and the requester is notified.
- **Reject:** the branch is deleted **first** and the deletion verified. If deletion fails, nothing is recorded and the PR stays open. If recording then fails, the branch is recreated at its old commit. Otherwise: PR closed, → `investigating`.

**Security:** during step 4, agent-written code runs as the backend's OS user, limited only by the safe runner. This is **not OS-level isolation** and is not safe for malicious code; acceptable only for this fictional sandbox.

## 6. Failure handling
| Failure | Handling |
|---|---|
| No provider configured | Case/message saved (201), `agent.status=failed`, `agent_error=not_configured: …`, retry endpoint. No fake reply |
| Provider HTTP error / timeout | 429/5xx/timeout/network: retry ×2 (1 s, 3 s). 401/403/402/400/404: no retry. Then turn `failed`, state unchanged, recorded in the trace, retry possible |
| Provider doesn't support tool calling | Detected on the first call (error or text-only answer) → turn fails with `provider_unsupported`; documented, no silent fallback |
| Malformed response (bad JSON args, unknown tool, missing ids) | Error fed back once as a tool result; second time → end turn with "I hit an internal error, please retry" + trace entry |
| Argument validation error | Pydantic message returned to the LLM (counts toward 3-errors-in-a-row) |
| Not authorized / wrong phase / bad evidence | Rejected by the executor, recorded in the trace (and the audit log for authorization), reason returned to the LLM |
| Concurrent turn on the same case | 409 `agent_busy` |
| Fix fails tests (S5) | Rollback (§5), attempt recorded, new hypothesis required, ≤2 attempts, then escalate with all attempts |
| Wrong AI decision | Human marks it incorrect → `knowledge_docs` lesson → retrieved in similar future cases |
| Process crash | All state is in the DB; resumes from `cases.status`; a sandbox left dirty is detected at precheck |

## 7. Follow-ups (rules, no LLM; implemented)
`POST /api/admin/run-followups` (admin) runs `followups.py`. Thresholds are in `config.py`; an optional `now` simulates time in demos.
- approval pending > 24 h → notify the approver role
- ticket blocked > 24 h → notify PMs and the assignee
- open or in-progress ticket untouched > 3 days → notify the assignee (or all engineers)
- case awaiting validation > 48 h → remind the requester
- in-delivery case with all tickets done → `awaiting_validation` + notify the requester

Each reminder is logged with a key; the same item isn't reminded again within 24 h.

## 8. Context builder (fixed budget)
Order:
1. system prompt (common part + the mode for the current phase)
2. case header (status, category, latest classification)
3. all facts
4. pending approvals and conflicts
5. last 10 messages
6. last 15 trace steps as one-liners with `[E#]` tags
7. **first turn only: top 3 knowledge hits retrieved by code** from the first message (reliably surfaces the S3 rule and duplicates)
8. the event

Within one turn, full tool results (≤ ~3,000 chars each) stay in context.

## 9. Human approval points (implemented, `app/approvals.py`)
All decisions go through `POST /api/approvals/{id}/decide` → `decide()`. The reviewer must be a user with `approval.decide` **and** the approval's role (or admin). Each decision runs under `BEGIN IMMEDIATE` (duplicates and concurrent clicks → 409) as one transaction (any error → nothing changes), and is audited. After a decision an agent turn runs on behalf of the reviewer; if it fails, the decision stands.

| Type | Decisions | Effect |
|---|---|---|
| `prd` | approve / reject (comment) | Approve only the **exact submitted version** (else 409 stale) with no open conflicts: proposed items → agreed, `approved_version` set, PRD published to knowledge, case → in_delivery. Reject → draft, case → defining_requirements |
| `conflict` | accept_new / keep_existing (comment) | Author of the change cannot decide (403). accept_new: original superseded, replacement active, **new PRD version**; if the PRD was approved/in review, a re-approval for the new version is created automatically. keep_existing: replacement rejected. Original, replacement, both rationales and the decision stay queryable (`conflict_record`) |
| `reclassification` | approve / reject | Approve: proposal accepted, category=config, case → awaiting_validation. Reject: proposal rejected, case → investigating |
| `pr` | approve / reject | Delegated to `pr_review.review_pr` (engineer/admin only; merge or delete branch) |

**Requester validation** (`app/validation.py`, independent of approvals; only the case's requester): `confirm_resolved` (→ closed, stored as a `resolved_case` knowledge doc), `report_unresolved` with explanation (→ back to investigating/defining_requirements; 2nd report escalates), `reopen` a closed case with explanation. All audited; serialised like approvals.

## 10. Scenario walkthroughs
- **S1:** clarifies metric/date → `query_sandbox_db` (SUCCESS-only total) vs `call_sandbox_api dashboard` → mismatch [E] → `read_file` finds the status filter missing [E] → `classify bug` with refs → `attempt_fix` → tests pass → PR + engineer approval.
- **S2:** questions about the problem, users, baseline and constraints → challenges "AI" → alternatives → `update_prd`. Unknown numbers go under *Open questions*.
- **S3:** first-turn retrieval surfaces rule CP-12 → classified `bug` initially if the user insists → `read_file config/calling_rules.json` + dialer logs [E] → reclassified `config` → PM approval → explanation to the requester.
- **S4:** item "Format: CSV" agreed by PM-A; PM-B says "PDF only" → `conflicted` item linked to it + PM approval; the agreed text is unchanged (DB-locked).
- **S5:** naive fix → suite fails on the `+05:30` test → rollback → new hypothesis citing the failure → second attempt → pass (PR) or escalate with both attempts.
