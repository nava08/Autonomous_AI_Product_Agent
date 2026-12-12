# Data Model (SQLite)

Two databases:
- **app.db**: the platform's state (below).
- **sandbox.db**: the fake Collections app data (payments, accounts, call_logs, config). The agent can only read it.

```mermaid
erDiagram
  users ||--o{ cases : raises
  cases ||--o{ messages : has
  cases ||--o{ case_facts : "known facts"
  cases ||--o{ classifications : "history"
  cases ||--o{ evidence : collects
  cases ||--o{ fix_attempts : tries
  cases ||--o| prds : produces
  prds ||--o{ prd_versions : versions
  prds ||--o{ requirement_items : contains
  requirement_items ||--o{ conflicts : "may have"
  cases ||--o{ tickets : creates
  tickets ||--o{ ticket_deps : "blocked by"
  cases ||--o{ approvals : needs
  cases ||--o{ notifications : sends
  cases ||--o{ audit_log : records
  cases ||--o{ llm_calls : costs
  cases ||--o{ feedback : receives
```

## Tables (key columns only)

| Table | Key columns | Purpose |
|---|---|---|
| `users` | id, name, role (`requester/pm/engineer/admin`), api_token | RBAC |
| `cases` | id, requester_id, title, status, category, duplicate_of, confidence, step_budget_used, created_at, updated_at | One row per reported problem; the workflow state |
| `messages` | id, case_id, author_type (`user/agent/system`), author_id, content, created_at | Conversation history |
| `case_facts` | id, case_id, key, value, source (`user/tool/doc`), message_id | **Structured memory**: what is already known. Prevents redundant questions. |
| `classifications` | id, case_id, category, rationale, confidence, evidence_ids, created_at | Full history, so reclassification is visible (S3) |
| `evidence` | id, case_id, tool, query, result_summary, raw_ref | Logs, DB rows and code snippets found |
| `fix_attempts` | id, case_id, attempt_no, hypothesis, diff, test_output, passed, branch | S5 retry history |
| `prds` | id, case_id, status (`draft/in_review/approved`), current_version | |
| `prd_versions` | id, prd_id, version, content_md, change_summary, created_by | Never updated in place |
| `requirement_items` | id, prd_id, text, status (`proposed/agreed/superseded/conflicted`), source_user_id, agreed_by | Agreed items are locked (S4) |
| `conflicts` | id, item_id, new_text, new_source_user_id, status (`open/resolved`), resolution, resolved_by | S4 |
| `pull_requests` | id, case_id, fix_attempt_id, branch, summary, diff_text, test_output, status (`open/approved/merged/rejected`), reviewed_by | Database-backed PR record (D-6) |
| `settings` | key, value | Admin failure-injection toggles (e.g. `force_llm_error`) |
| `tickets` | id, case_id, title, description, assignee_id, status (`open/in_progress/blocked/done/reopened`) | Simulated Jira |
| `ticket_deps` | ticket_id, depends_on_id | Blockers |
| `approvals` | id, case_id, type (`prd/pr/reclassification/conflict`), target_id, approver_role, status, decided_by, comment | Human-in-the-loop gate |
| `notifications` | id, case_id, to_user_id, body, read | Simulated follow-ups |
| `knowledge_docs` + `knowledge_fts` | id, type (`doc/business_rule/resolved_case/prd`), title, body, valid_from, superseded_by | FTS5 keyword search. `superseded_by` handles outdated info. |
| `feedback` | id, case_id, target (`classification/prd/fix`), verdict, comment, user_id | Human corrections, retrieved later as lessons |
| `audit_log` | id, case_id, actor (`agent/user:<id>`), action, details_json, created_at | Append-only |
| `llm_calls` | id, case_id, model, input_tokens, output_tokens, cost_usd, latency_ms, error | Cost and latency observability |

## Case status values
`gathering → classified → investigating | defining_requirements → awaiting_approval → in_delivery → awaiting_validation → closed` plus `escalated`, `reopened`, `duplicate`.

## Interview notes
- **Why `case_facts` and not just chat history?** History is long and costly to resend. Facts are a compact, explicit "what we know" list that the agent checks before asking anything (the anti-redundancy requirement).
- **Why version tables instead of UPDATE?** It gives auditability and lets you prove nothing agreed was overwritten.
