# Agent Workflow

## 1. The core loop (one function)

```
run_turn(case_id, new_input):
  context = build_context(case)        # system prompt + case state + facts + recent msgs + retrieved knowledge
  for step in range(MAX_STEPS):        # e.g. 8 per turn
      reply = llm(context, tools=allowed_tools(case.status, user.role))
      if reply is a tool call:
          result = execute_tool(...)   # RBAC + guardrail + audit + error capture
          context += result
      else:
          save agent message; return   # question to user, or status update
  escalate("step budget exceeded")
```
The LLM chooses *which* tool and *when*, so the workflow is not hardcoded. Code controls *what is allowed*.

## 2. Case state machine (guardrails, not a script)

```mermaid
stateDiagram-v2
  [*] --> gathering
  gathering --> gathering: ask follow-up
  gathering --> classified: classify()
  classified --> investigating: bug / config
  classified --> defining_requirements: feature / enhancement
  classified --> duplicate: duplicate (link + notify)
  investigating --> classified: reclassify (new evidence)
  investigating --> awaiting_approval: PR created / config explanation
  investigating --> escalated: root cause unknown or fix failed N times
  defining_requirements --> awaiting_approval: PRD ready
  awaiting_approval --> defining_requirements: rejected / conflict
  awaiting_approval --> in_delivery: approved → tickets
  in_delivery --> awaiting_validation: tickets done / PR merged
  awaiting_validation --> closed: requester confirms
  awaiting_validation --> reopened: requester rejects
  reopened --> investigating
  escalated --> in_delivery: engineer takes ticket
```

## 3. Decision-making

| Decision | How it is made |
|---|---|
| Is the info sufficient? | The LLM fills a `missing_info` list in its reasoning output. It moves on only when that list is empty or the gaps are non-blocking. Before asking anything, it checks `case_facts`. |
| Classification | `classify` tool requires category + rationale + confidence + evidence ids. Below 0.6 confidence → ask more or investigate first. |
| Reclassification (S3) | Any new evidence can trigger `classify` again. The old row is kept, and the change is shown to the user with a reason. Changing from bug to "intentional behaviour" needs PM approval. |
| Duplicate | `find_similar_cases` (FTS) → LLM compares → if duplicate, link and notify. A human can reject the duplicate link. |
| Fix or escalate | Max **2** fix attempts. After each failure, the agent must write a new hypothesis that cites the test output. Then escalate. |
| Conflict (S4) | `update_requirement` on an `agreed` item never overwrites. It creates a `conflict` + PM approval and notifies both stakeholders. |

## 4. Tools (investigation and execution)

| Tool | Type | Allowed roles/states | Notes |
|---|---|---|---|
| `ask_user(question)` | conversation | any | Ends the turn |
| `record_fact(key, value, source)` | memory | any | Structured memory |
| `classify(category, rationale, confidence)` | decision | any | Versioned |
| `search_knowledge(query, type?)` | read | any | FTS over docs, rules, PRDs, resolved cases, feedback |
| `find_similar_cases(text)` | read | gathering/classified | Duplicate detection |
| `query_sandbox_db(sql)` | read | investigating | **SELECT only**, read-only connection, row limit |
| `read_logs(service, pattern, since)` | read | investigating | grep over sandbox log files |
| `call_sandbox_api(command, args)` | read | investigating | Runs an allow-listed sandbox CLI command (e.g. `dashboard`) through the safe runner and returns its JSON |
| `read_code(path)` / `search_code(term)` | read | investigating | Sandbox repo only |
| `read_config(key)` | read | investigating | Sandbox config + business rules |
| `run_reproduction(script)` | execute | investigating | Runs a pre-defined or agent-written pytest in the sandbox, with a timeout |
| `propose_fix(path, old_text, new_text, hypothesis)` | write | investigating | Exact search-and-replace on a new branch `case-<id>-attempt-<n>`. Simpler and safer than applying raw diffs. |
| `run_tests()` | execute | investigating | pytest via subprocess, timeout, output captured |
| `create_pr(branch, summary)` | write | after tests pass | Creates a PR record + approval request |
| `upsert_prd(sections)` / `update_requirement(id, text)` | write | defining_requirements | Versioned, conflict-aware |
| `request_approval(type, target)` | HITL | any | |
| `create_ticket(...)`, `update_ticket_status(...)` | write | after approval | Simulated tracker |
| `notify(user, message)` | write | any | Simulated messaging |
| `escalate(summary)` | write | any | Creates a ticket for an engineer with all evidence attached |

## 5. Human approval points
1. PRD → PM approves (and before tickets are created).
2. PR → Engineer approves/merges (the agent can never merge).
3. Reclassifying a user-reported bug as "intended behaviour" → PM confirms.
4. Requirement conflicts → PM resolves.
5. Closure → Requester validates.

## 6. Failure handling

| Failure | Handling |
|---|---|
| No provider configured | Message saved, API returns `503 llm_not_configured`, UI shows a banner. No fake reply. |
| LLM API error/timeout | Retry ×2 with backoff, then mark the turn failed. The user sees "retry". State is unchanged. |
| Invalid tool call (bad JSON/args) | Return the error to the LLM as a tool result (1 self-correction), then stop |
| Tool error (SQL error, timeout) | The error becomes a tool result. The agent can adapt. It is audited. |
| Disallowed action (RBAC/state) | Rejected by the executor and audited. The LLM is told why. |
| Loops / runaway cost | `MAX_STEPS` per turn + `MAX_TOKENS` per case → escalate |
| Fix fails tests (S5) | Revert the branch, record the attempt, new hypothesis, retry ≤2, then escalate with all attempts |
| Wrong AI decision | Human feedback button → `feedback` row → retrieved as a "lesson" in future similar cases |
| Process crash | All state is in the DB. The next request resumes from `cases.status`. |

## 7. Scenario walkthroughs (expected behaviour)
- **S1:** asks which metric, date range and source of the "correct" number → `query_sandbox_db` totals vs `call_sandbox_api` dashboard output → mismatch → `read_code` finds the seeded bug (e.g. reversed/failed payments counted, or timezone cut-off) → fix → tests → PR.
- **S2:** asks what productivity means today, which agents, the current baseline, what is hurting it → challenges "AI" as a solution → offers alternatives → PRD with metrics. Unknowns become *Open Questions*, not invented numbers.
- **S3:** initially classified `bug` (low confidence) → `read_config` / `search_knowledge` finds the 08:00–19:00 calling-window rule → reclassified `config/compliance` with the evidence → PM confirms → explains to the user, offers to raise a policy-change request.
- **S4:** PM-A's "export as CSV" is agreed. PM-B says "PDF only" → conflict row, both kept, approval to the owner, PRD shows the conflict banner.
- **S5:** first fix fails a test (seeded edge case) → agent reads the failure, revises → second attempt fails or passes. If it fails, escalate with hypotheses, diffs and test logs.
