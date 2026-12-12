# Data Model (SQLite) — v2

Two databases:
- **app.db**: platform state, **16 tables + 1 full-text index** (`backend/app/schema.sql`).
- **sandbox.db**: fictional Collections data. The agent only ever reads it, through a read-only connection (Stage 2).

```mermaid
erDiagram
  users ||--o{ cases : raises
  cases ||--o{ messages : has
  cases ||--o{ case_facts : "known facts"
  cases ||--o{ agent_steps : "trace + evidence"
  cases ||--o{ classifications : history
  cases ||--o{ fix_attempts : "tries (PR on passed)"
  cases ||--o| prds : produces
  prds ||--o{ prd_versions : snapshots
  prds ||--o{ requirement_items : contains
  requirement_items ||--o| requirement_items : "conflicts_with"
  cases ||--o{ tickets : creates
  tickets ||--o| tickets : "blocked_by"
  cases ||--o{ approvals : needs
  users ||--o{ approvals : "decides (humans only)"
  cases ||--o{ notifications : sends
  cases ||--o{ audit_log : records
  cases ||--o{ knowledge_docs : "case index + lessons"
```

## Tables
| Table | Key columns | Purpose |
|---|---|---|
| `users` | id, username, role, api_token | **Humans only.** The agent is not a user, so it can never be `approvals.decided_by` |
| `settings` | key, value | Failure-injection toggles, sandbox "dirty" flag |
| `cases` | id, requester_id, title, status (8 values), category, confidence, duplicate_of, **agent_status** (`idle/pending/running/failed`), **agent_error** | Workflow state. `status` is changed only by `workflow.transition()`. Agent status makes failed turns visible and retryable |
| `knowledge_docs` + `knowledge_fts` | doc_type (`doc/business_rule/resolved_case/prd/case/lesson`), title, body, case_id, created_by, valid_from, superseded_by | One searchable store for docs, rules, past and open cases (duplicates) and human-feedback lessons |
| `messages` | case_id, author_type, author_id, content | Conversation |
| `case_facts` | case_id, key, value, source, UNIQUE(case_id, key) | Structured memory, so the agent doesn't re-ask |
| `agent_steps` | case_id, turn_id, step_no, kind (`llm/tool`), tool_name, reason, args_json, **result_json**, result_excerpt, is_evidence, ok, error, tokens, cost, latency | **Execution trace and evidence store.** Append-only |
| `classifications` | case_id, category, rationale, confidence (0–1), evidence_refs, **status** (`accepted/proposed/rejected`) | History. A `proposed` row awaits PM approval and never replaces the accepted one |
| `fix_attempts` | case_id, attempt_no, hypothesis, evidence_refs, confidence, edits_json, branch, status, failure_stage, rolled_back, test_output, diff_text, pr_status, pr_summary, reviewed_by | Fix attempts, each with its PR record |
| `prds` | case_id, status (`draft/in_review/approved`), **sections_json**, current_version, **approved_version** | Live PRD content; approval is bound to an exact version |
| `prd_versions` | prd_id, version, content_md, change_summary, created_by | Read-only rendered snapshots |
| `requirement_items` | prd_id, **item_key** (R1…), text, **priority**, **rationale**, status (`proposed/agreed/conflicted/superseded/rejected`), conflicts_with_id, source_user_id, agreed_by | Requirements with full history (one active row per key, enforced by a partial unique index) and conflicts (S4) |
| `tickets` | case_id, title, description, assignee_id, status, blocked_by_id, requirement_refs, acceptance_criteria, prd_version, created_by | Simulated Jira, traceable to requirements |
| `approvals` | case_id, approval_type, target_id, **target_version**, approver_role, status (`pending/approved/rejected/superseded`), decided_by, comment | Human-in-the-loop gate; `superseded` = the PRD changed after the request |
| `notifications` | case_id, to_user_id, body, is_read | Simulated messaging |
| `audit_log` | case_id, actor, action, details_json | **Business events** (status changes, approvals, permission denials). Append-only |

**Removed in v2:** `evidence` and `llm_calls` (now `agent_steps`), `pull_requests` (now part of `fix_attempts`), `conflicts` (now `requirement_items`), `feedback` (now `knowledge_docs` lessons), `ticket_deps` (now `tickets.blocked_by_id`).

## Rules enforced by the database itself
| Rule | Mechanism |
|---|---|
| Audit log and trace can't be edited or deleted | `BEFORE UPDATE/DELETE` triggers |
| Only a **passed** fix attempt can have a PR | `CHECK (pr_status = 'none' OR status = 'passed')` |
| A finished attempt's outcome can't change (failed → passed) | trigger `fix_status_final` |
| A PR approval needs a passed attempt with an open PR **on the same case** | trigger `pr_approval_requires_passed_attempt` |
| A fix attempt has a non-blank root-cause hypothesis | `CHECK` |
| A decided approval has a human decider | `CHECK (status = 'pending' OR decided_by IS NOT NULL)` + FK to `users` |
| An agreed requirement's text is locked | trigger `agreed_item_locked` |
| A conflict points at the item it contradicts | `CHECK` |
| PRD snapshots are read-only | trigger |
| Valid enums (roles, statuses, categories) | `CHECK` |

## Rules enforced in code (and why not in SQL)
- **Evidence ownership:** `trace.validate_evidence_refs()` checks each reference exists, belongs to this case, succeeded and is an evidence step. References are stored as JSON lists, so this check lives in code; it runs before every insert that cites evidence.
- **Status transitions:** `workflow.TRANSITIONS`. Readable as a Python dict, and easy to change live.

## Trace vs audit log
- **`agent_steps`** records *how the agent worked*: every LLM call and tool call, arguments, structured results, errors, cost. Reviewers check decisions against `result_json`.
- **`audit_log`** records *what happened and who decided*: status changes, approvals, permission denials, created cases.

They are kept separate because they answer different questions and are read by different people.

## Interview notes
- **Why `case_facts`?** It's a compact, explicit "what we know" list, cheaper than resending the whole history, and it prevents redundant questions.
- **Why put rules in triggers?** They hold even if application code has a bug. The worst outcomes (an approvable failed fix, an overwritten agreed requirement, an edited audit trail) are made impossible, not just discouraged.
