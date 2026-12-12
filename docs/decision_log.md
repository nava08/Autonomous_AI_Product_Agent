# Decision log (index)

The full log, with the alternatives considered and rejected for each decision, is in
[`technical_decisions.md`](technical_decisions.md). The architecture review that reshaped the design is in
[`architecture_review.md`](architecture_review.md).

| Area | Decision | Rejected | Entry |
|---|---|---|---|
| Agent design | One agent, tool calling, phase-based tool gating | Multi-agent frameworks, fixed pipelines | TD-1, TD-2 |
| Storage | SQLite + plain SQL; safety rules also as DB triggers | Postgres/ORM; code-only rules | TD-3, TD-18 |
| Knowledge | FTS5 keyword search | Vector database | TD-4 |
| Memory | Structured `case_facts` + context rebuilt from the DB with fixed caps | Growing transcripts | TD-5, TD-30 |
| Agent identity | Non-login `agent` actor; case access inherited from the initiating human | Using the human's role; super-agent | TD-13 |
| Consequences | Code performs tests, PRs, approvals, notifications | LLM-chosen mandatory steps | TD-14 |
| Evidence | Trace rows = evidence (`E#`), ownership validated | LLM-filled evidence table | TD-15 |
| Escalation | Code triggers; confidence only recorded | Confidence threshold gate | TD-16 |
| Provider | Neutral format + defensive OpenAI-compatible adapter | Vendor SDKs; assuming identical providers | TD-17 |
| Sandbox | Real git/pytest/logs; layered SQL guard; allow-listed runner | Mocked tool outputs | TD-6, TD-11 |
| Fix pipeline | Intent record → git work → one transaction or verified rollback | One big transaction; recording at the end | TD-21–TD-25 |
| Agent loop | Save input first; hard per-turn budgets; escalate on limits, fail on outages | Unbounded loops; dropping input | TD-26–TD-32 |
| PRDs | Version-bound approval; keyed requirements with history; honesty check | Approving "the PRD"; requirements in JSON | TD-33–TD-36 |
| Decisions | `BEGIN IMMEDIATE`; requester validation separate; manual rule-based follow-ups | Read-then-write; schedulers | TD-37–TD-39 |
| Frontend | React + Vite, no router or UI library; served by FastAPI | Component libraries, separate hosting | Stage 6 (README) |
| Evaluation | Scenarios as code, DB-based checks, replay + live modes | YAML-only cases, LLM-as-judge | `evaluation_plan.md` |
