# Requirements

Source: CredResolve "Autonomous AI Product & Engineering Agent" assignment (§ refers to assignment sections).

## 1. Functional requirements

| ID | Requirement | Source |
|---|---|---|
| FR-1 | User describes a problem in natural language via chat | §2 |
| FR-2 | Agent infers intent, finds missing info, asks *contextual* follow-ups (no fixed questionnaire), challenges ambiguity, never re-asks answered questions, decides when info is sufficient | §2A |
| FR-3 | Classify as **bug / new feature / enhancement / config-operational / duplicate**, with a written rationale; reclassify when new evidence appears | §2B |
| FR-4 | Bug path: expected vs actual → gather context → reproduce → inspect logs, APIs, DB, source → root cause → propose fix → run tests → open PR for review → or escalate with full report | §2C |
| FR-5 | No production changes. Fixes only in the sandbox, only via a PR that a human approves | §2C |
| FR-6 | Requirement path: business problem, affected users, challenge the solution, impact, existing capabilities, alternatives, edge cases, open questions → structured PRD with acceptance criteria and success metrics → stakeholder approval → engineering tickets | §2D |
| FR-7 | PRD is versioned. Agreed decisions are never silently overwritten | §2D, Scn 4 |
| FR-8 | Track ticket status, blockers, dependencies, pending approvals. Follow up with stakeholders, update the requester, validate the outcome, reopen on failure | §2E |
| FR-9 | Append-only audit log of every decision and action | §2E |
| FR-10 | Use history: resolved bugs, product docs, past PRDs, business rules, duplicates, human feedback on wrong AI decisions, conflicting/outdated info | §2F |
| FR-11 | Sandbox app (with real code, logs, DB and tests) for bug investigation and fixing | §5 |
| FR-12 | AI evaluation framework with test cases and results | §5 |

## 2. Non-functional requirements (§3)

| ID | Requirement | How it is met (summary) |
|---|---|---|
| NFR-1 | Context across conversations | Case state + messages in DB, reloaded on every turn |
| NFR-2 | Dynamic, not hardcoded | LLM chooses the next tool. Code only enforces guardrails |
| NFR-3 | Tool calling and autonomous execution | Tool registry and a bounded agent loop |
| NFR-4 | Persistent memory and workflow state | SQLite tables (`cases`, `case_facts`, …) |
| NFR-5 | Human-in-the-loop | `approvals` table that gates PRDs, PRs and reclassifications |
| NFR-6 | RBAC | 4 roles, checked in the tool executor and API |
| NFR-7 | Observability and audit | `audit_log` (business events) and `agent_steps` (trace: tokens, latency, cost, evidence) |
| NFR-8 | Failure handling and recovery | Retries, step budget, fix-attempt limit, escalation, resumable state |
| NFR-9 | AI evaluation | Scripted scenario suite with scored metrics |
| NFR-10 | Latency and cost awareness | Token and cost logging per call, cheap model for simple steps, step caps |

## 3. Mandatory demonstration scenarios (§4)

| # | Input | What must be shown |
|---|---|---|
| S1 | "Collection dashboard is showing incorrect numbers" | Clarifies which metric/date/filter → queries DB, reads logs/code → finds evidence → chooses next action (fix / config / escalate) |
| S2 | "We need AI to improve agent productivity" | Challenges the vague solution, finds the real business problem and metrics → PRD without invented facts (unknowns listed as open questions) |
| S3 | "Agents can't call customers after 7 PM, please fix" | Starts as a likely bug → checks business rules/config → reclassifies as an **intentional compliance restriction** (calling-hours rule), explains why, does not "fix" it |
| S4 | Two stakeholders contradict each other | Detects the conflict against the agreed PRD item → records both → asks the approver to decide → nothing is overwritten silently |
| S5 | AI fix fails tests | Reads the failure → revises its hypothesis → retries (limited) → escalates with a full report |

## 4. Users and responsibilities

| Role | Responsibilities | Key permissions |
|---|---|---|
| **Requester** (ops/business) | Raises issues, answers questions, confirms resolution | Create cases, chat, validate outcome |
| **Product Manager / Stakeholder** | Reviews PRDs, resolves conflicts, approves requirements | Approve/reject PRDs and conflicts, edit PRD |
| **Engineer** | Reviews PRs, takes escalations, updates tickets | Approve/merge sandbox PRs, update tickets |
| **Admin** | Manages users, business rules and knowledge docs, views audit/eval | Everything plus config |

## 5. Ambiguities in the assignment, and proposed interpretations

| # | Ambiguity | Proposed interpretation |
|---|---|---|
| A1 | "Authorised integrations" with logs/APIs/DB/code: no real systems provided | All are **sandbox** integrations: a small "Collections" demo app we own. Clearly labelled simulated. |
| A2 | "Creating a pull request" | Real git branch + commit in the sandbox repo, with a PR record in our DB. No GitHub (D-6). |
| A3 | "Follow up with stakeholders" | In-app notifications, plus an admin "Run follow-ups" action. No real email/Slack: **simulated**. |
| A4 | "Track ticket status" | Internal tickets table (Jira-like). No Jira integration. |
| A5 | "Deployable application" | Deferred (D-7). Must run locally first. A Dockerfile is added at the end if time allows. |
| A6 | Scenario 3 ground truth | The sandbox encodes a business rule: collection calls are allowed only 08:00–19:00 (mirrors Indian debt-recovery conduct norms). The agent must find it in the rules/config. |
| A7 | "Validate delivered solution" | Ask the requester to confirm. For bugs, also re-run the reproduction. |
| A8 | "Continuous learning" | No model training. Learning means storing resolved cases and human corrections, then retrieving them in future prompts. |
| A9 | Scenario 4 trigger | Simulated by two users (PM-A, PM-B) giving inputs on the same case/PRD. |

## 6. Planned status of each capability (updated as phases complete)

| Capability | Planned as |
|---|---|
| Chat, memory, classification, PRD, conflicts, approvals, tickets, audit, RBAC | Real (in-app) |
| Log/DB/code investigation, reproduction, fix, tests, branch PR, merge | Real, **sandbox only** |
| LLM calls | Real interface. Provider adapter added when an API key is available |
| Jira / GitHub / email / Slack / WhatsApp | **Simulated** by DB tables and the in-app inbox |
| Follow-ups | Real logic, **manually triggered** |
| Deployment, background scheduler, embeddings search, real integrations | **Future work** |

Out of scope: real CredResolve systems, production access, fine-tuning, SSO.
