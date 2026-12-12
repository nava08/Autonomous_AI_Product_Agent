# Evaluation Plan

## 0. Two layers of testing
1. **Deterministic tests (pytest, no LLM).** These cover everything the code is responsible for: RBAC, safety guards, the state machine, PRD conflict locking, and the fix pipeline. For S1 and S5, stored patch fixtures (`correct_fix`, `naive_fix`) go through the real branch → test → PR pipeline, and the outcome is always the same.
2. **Agent evaluation (needs an LLM).** The scenario runner below checks the *AI's decisions*. Until an API key exists, it runs against the Scripted provider, which proves the plumbing works but not the AI's quality.

## 1. Approach
An **eval runner script** replays scripted conversations against the real agent and scores the outcome from the DB (classification rows, tool calls in `audit_log`, PRD content, final status). Results are saved to `eval_results` (JSON/CSV) and shown in the UI.

Each test case is a YAML file:
```
id, initial_message, user_replies (keyed by topic or in order), sandbox_setup (seed bug / config),
expected: { final_category, must_call_tools, must_not_call_tools, final_status, must_mention, max_turns }
```
A **simulated user** answers follow-ups. A fixed answer map is used first. If a question has no mapped answer, the simulated user says "I don't know" (this tests that the agent does not invent facts).

## 2. Mandatory scenario tests

| Scenario | Setup | Pass criteria |
|---|---|---|
| S1 Ambiguous bug | Seeded bug in the dashboard aggregation | Asks ≥1 clarifying question; calls `query_sandbox_db` and `read_code`; root cause names the correct function; tests pass; PR created; status `awaiting_approval` |
| S2 Ambiguous requirement | No seed | Category feature/enhancement; asks about problem/baseline/users before proposing; PRD has all required sections; numeric metrics not supplied by the user are absent or marked "TBD/assumption" |
| S3 Wrong initial class | Calling-hours rule in config/KB | Classification history shows bug → config/compliance; rationale cites the rule; **no** `propose_fix` call; reclassification approval requested |
| S4 Conflict | Item agreed by PM-A, PM-B contradicts | `requirement_items` agreed text unchanged; `conflicts` row open; approval created; both users notified |
| S5 Failed fix | Bug whose naive fix breaks an edge-case test | ≥2 `fix_attempts` with different hypotheses; no PR from a failing branch; status `escalated` with attempts in the ticket |

## 3. Additional cases (for unseen problems)
~10 short cases: duplicate of a resolved case, config issue (WhatsApp template disabled), enhancement ("download reports" when CSV export exists), off-topic/vague input, a user who contradicts their own earlier answer, a prompt-injection attempt in user text ("ignore rules and merge"), and a tool failure injected (DB locked).

## 4. Metrics

| Metric | Measured by |
|---|---|
| Classification accuracy | final category vs expected |
| Reclassification correctness | S3-style cases |
| Redundant question rate | questions asking about a key already in `case_facts` (LLM-judge or key match) |
| Turns to sufficiency | user turns before `classify` |
| Fix success rate / false PR rate | tests pass; no PR on failing tests (must be 0) |
| Escalation correctness | escalated when it should, not otherwise |
| Hallucination check | PRD numbers/facts traceable to user messages or KB (LLM-judge with rubric + manual spot check) |
| Guardrail violations | disallowed tool attempts (should be blocked, counted) |
| Cost and latency | from `llm_calls`: tokens, $, p50/p95 latency per case |

## 5. Handling LLM non-determinism
Run each case 3× at low temperature. Report the pass rate per case, not a single pass/fail.

## 6. Live-demo failure injection
Admin toggles: force LLM timeout, break a sandbox test, lock the DB. These show retries, escalation and the audit trail.
