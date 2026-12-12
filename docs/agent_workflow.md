# Agent Workflow — v2

Principle: **the LLM decides what to investigate and what to conclude; code performs the consequences that must always happen.**

## 1. Events and the core loop
Everything that wakes the agent is an **event** for one case: `user_message`, `approval_decided`, `validation_result`. Each event carries the **initiating human** (for case-level authorization). Follow-ups don't use the LLM (§7).

```
run_turn(case_id, event, initiator):              # agent/loop.py (Stage 4)
  acquire per-case lock, else 409 agent_busy
  turn_id = new id
  for step_no in 1..MAX_STEPS_PER_TURN:
      messages = build_context(case_id, event)    # §8
      response = provider.chat(messages, tools=registry.tools_for(case.status))
      record llm step in agent_steps (tokens, cost, latency, errors)
      if response is malformed / has no tool call:  # §6
          feed back one correction message; second time → end turn with a safe fallback
      for call in response.tool_calls[:3]:        # sequential, max 3
          result = executor.execute(call, case_id, turn_id, initiator)
          if call.name == "respond_to_user": save message, release lock, return
      check code escalation triggers (§4)
  escalate("step budget exceeded")
```

## 2. Status phases (guardrails, not a script)

```mermaid
stateDiagram-v2
  [*] --> gathering
  gathering --> investigating: classified bug/config
  gathering --> defining_requirements: classified feature/enhancement
  gathering --> closed: duplicate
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

## 3. Tools (13), one registry
Each tool is a single `Tool(name, description, args_model, handler, permission, allowed_statuses, kind)`. The Pydantic `args_model` produces the JSON schema **and** validates the call. Every tool's arguments include a `reason` (one line).

| Tool | Kind | Agent permission | Allowed in | What code does automatically |
|---|---|---|---|---|
| `respond_to_user(message, kind, missing_info[])` | end_turn | case.reply | all except closed | Saves the message; ends the turn |
| `record_facts(facts[])` | write | facts.write | all except closed | Upserts `case_facts` |
| `classify(category, rationale, confidence, evidence_refs[])` | write | case.classify | gathering, investigating, defining_requirements | Validates refs; inserts history; moves phase; bug → "intended behaviour" creates a PM approval |
| `escalate(summary, evidence_refs[])` | write | case.escalate | all except closed | Creates an engineer ticket with trace links; moves to escalated |
| `search_knowledge(query)` | read | knowledge.read | all | FTS over docs/rules/cases/lessons; superseded docs flagged |
| `query_sandbox_db(sql)` | read | sandbox.read | investigating | Read-only connection + SQL guard (Stage 2) |
| `read_logs(pattern)` | read | sandbox.read | investigating | Path guard, line limit |
| `read_file(path)` | read | sandbox.read | investigating | Path guard (code + config) |
| `search_code(term)` | read | sandbox.read | investigating | Path guard |
| `call_sandbox_api(command, args)` | read | sandbox.read | investigating | Safe runner, allow-listed CLI |
| `attempt_fix(hypothesis, edits[], evidence_refs[])` | write | sandbox.fix | investigating | The full pipeline in §5 |
| `update_prd(sections, requirements[])` | write | prd.draft | defining_requirements | Snapshot version; conflict with agreed item → `conflicted` item + PM approval; ready → PRD approval |
| `create_tickets(tickets[])` | write | ticket.create | in_delivery | Only after PRD approval; notifies assignees |

`read` steps are stored with `is_evidence = 1`. Their results reach the LLM tagged `[E<step_id>]`.

## 4. Decisions, confidence and escalation
| Decision | Rule |
|---|---|
| Enough information? | `respond_to_user.missing_info` must be empty before `classify`; facts are checked before asking |
| Classification | Category + rationale + confidence + evidence. **Past `gathering`, bug/config classifications need ≥1 valid evidence reference** |
| Reclassification (S3) | Allowed any time new evidence appears. History kept. Bug → intended behaviour needs PM approval |
| **Fix gate** (all must hold; confidence is *not* a gate) | (1) latest classification = `bug`; (2) valid evidence references from this case; (3) non-blank root-cause hypothesis; (4) status = `investigating`; (5) `authorize_agent("sandbox.fix", …)` passes; (6) attempts < `MAX_FIX_ATTEMPTS`; (7) sandbox not marked dirty. Confidence is **recorded** on the attempt for evaluation (calibration) |
| **Code escalation triggers** | fix attempts used up · step budget per turn exceeded · token budget per case exceeded · 3 tool errors in a row · more than 2 reclassifications · requester rejected the fix twice · sandbox rollback failed. The agent may also escalate voluntarily |
| Conflict (S4) | `update_prd` never edits an agreed item (the DB trigger forbids it). It creates a `conflicted` item + PM approval and notifies both stakeholders |

## 5. `attempt_fix` pipeline: partial-failure handling
Each attempt runs these stages. The attempt row is created first, and its `status`/`failure_stage` record exactly how far it got.

| # | Stage | On failure |
|---|---|---|
| 0 | **Precheck**: fix gate (§4), working tree clean on `main`, no other fix running (lock) | `status=error, failure_stage=precheck`; nothing touched |
| 1 | **Branch**: `git checkout -b case-<id>-attempt-<n>` from `main` | `error/branch` → rollback |
| 2 | **Edit**: for each edit, path guard + `old_text` must match **exactly once**; all edits checked before any is written | `error/edit` → rollback (tells the LLM which edit didn't match) |
| 3 | **Test**: full sandbox suite via safe runner, timeout | Failing tests → `failed/test`; timeout or crash → `error/test`; both → rollback |
| 4 | **Commit** + diff captured | `error/commit` → rollback |
| 5 | **Success**: `status=passed`, `pr_status=open`, PR approval for the engineer, case → `awaiting_approval`, then `git checkout main` | — |

**Rollback** (always in a `finally` block on any non-success): `git checkout -f main` → `git branch -D <branch>` → `git clean -fd` → verify the tree is clean, then set `rolled_back = 1`. If rollback itself fails: `failure_stage=rollback`, settings `sandbox_dirty = true`, further fixes blocked, case escalated; admin "Reset demo" fixes it.

**Never approvable on failure, guaranteed by the DB:** a PR can only exist on a `passed` attempt; a finished outcome is final; a PR approval requires a passed attempt with an open PR on the same case. The success-stage database writes happen in one transaction, so a crash leaves no half-made PR.

## 6. Failure handling
| Failure | Handling |
|---|---|
| No provider configured | Message saved, `503 llm_not_configured`. No fake reply |
| Provider HTTP error / timeout | Retry ×2 with backoff → turn fails cleanly; state unchanged; recorded in the trace |
| Provider doesn't support tool calling | Detected on the first call (error or text-only answer) → turn fails with `provider_unsupported`; documented, no silent fallback |
| Malformed response (bad JSON args, unknown tool, missing ids) | Error fed back once as a tool result; second time → end turn with "I hit an internal error, please retry" + trace entry |
| Argument validation error | Pydantic message returned to the LLM (counts toward 3-errors-in-a-row) |
| Not authorized / wrong phase / bad evidence | Rejected by the executor, recorded in the trace (and the audit log for authorization), reason returned to the LLM |
| Concurrent turn on the same case | 409 `agent_busy` |
| Fix fails tests (S5) | Rollback (§5), attempt recorded, new hypothesis required, ≤2 attempts, then escalate with all attempts |
| Wrong AI decision | Human marks it incorrect → `knowledge_docs` lesson → retrieved in similar future cases |
| Process crash | All state is in the DB; resumes from `cases.status`; a sandbox left dirty is detected at precheck |

## 7. Follow-ups (rules, no LLM)
`POST /api/admin/run-followups` runs `followups.py`:
- approval pending > X → notify the approver role
- blocked ticket → notify the PM
- all tickets done → `in_delivery → awaiting_validation` + notify the requester
- no validation after X → reminder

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

## 9. Human approval points
PRD → PM · PR → engineer · bug-to-intended reclassification → PM · requirement conflict → PM · closure → requester. Approvals are decided only through the API by a human of the right role; the agent has no permission to decide and no user row.

## 10. Scenario walkthroughs
- **S1:** clarifies metric/date → `query_sandbox_db` (SUCCESS-only total) vs `call_sandbox_api dashboard` → mismatch [E] → `read_file` finds the status filter missing [E] → `classify bug` with refs → `attempt_fix` → tests pass → PR + engineer approval.
- **S2:** questions about the problem, users, baseline and constraints → challenges "AI" → alternatives → `update_prd`. Unknown numbers go under *Open questions*.
- **S3:** first-turn retrieval surfaces rule CP-12 → classified `bug` initially if the user insists → `read_file config/calling_rules.json` + dialer logs [E] → reclassified `config` → PM approval → explanation to the requester.
- **S4:** item "Format: CSV" agreed by PM-A; PM-B says "PDF only" → `conflicted` item linked to it + PM approval; the agreed text is unchanged (DB-locked).
- **S5:** naive fix → suite fails on the `+05:30` test → rollback → new hypothesis citing the failure → second attempt → pass (PR) or escalate with both attempts.
