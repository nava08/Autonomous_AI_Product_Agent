# Architecture — v3 (after the architecture review)

## 1. Overview
One FastAPI service runs:
- **one agent**: a controller loop plus a tool executor working from a single tool registry
- a **workflow module** that alone changes case status
- **SQLite** as the memory
- a **sandbox** that is the only code the agent may change

A React + Vite interface sits on top. Everything runs locally; deployment is deferred.

```mermaid
flowchart TB
  UI[React + Vite] -->|REST + X-User-Token| API[FastAPI routes<br/>human RBAC]
  API -->|approval decisions, validation| WF
  API -->|events + initiating user| CTRL

  subgraph Agent
    CTRL[Agent controller<br/>run_turn · step budget · per-case lock]
    CTX[Context builder<br/>fixed budget · first-turn retrieval]
    PROV[LLM provider interface<br/>neutral messages · tool use required]
    EXE[Tool executor<br/>validate args → agent capability + case access<br/>→ phase gate → evidence check → run → trace]
    REG[Tool registry<br/>13 tools · Pydantic args]
  end

  CTRL --> CTX
  CTRL --> PROV
  PROV --> OAI[OpenAI-compatible adapter<br/>httpx]
  PROV --> REP[Replay provider<br/>tests · eval · demo fallback]
  CTRL --> EXE --> REG
  EXE --> WF[workflow.py<br/>transition · approvals · escalation triggers]
  EXE --> SAFE[Safety layer<br/>path guard · SQL guard · safe runner]
  SAFE --> SB[Sandbox repo<br/>code · logs · sandbox.db · tests]
  EXE --> TRACE[(agent_steps<br/>trace + evidence)]
  WF --> AUD[(audit_log<br/>business events)]
  FU[followups.py<br/>rules, no LLM] --> WF
  CTX --> DB[(app.db)]
```

## 2. Module ownership (no overlaps)
| Module | Owns | Never does | Stage |
|---|---|---|---|
| `routes/` + `auth.py` | Human RBAC, HTTP | Agent logic | 1 ✅ |
| `permissions.py` | Role permissions, agent capabilities, `authorize_agent()` | — | 1 ✅ |
| `workflow.py` | `transition()` (only writer of `cases.status`), approvals, escalation triggers | Call the LLM | 1 ✅ (transition) / 3–5 |
| `trace.py` | `agent_steps` writes, sanitizing, evidence validation | Decide anything | 1 ✅ |
| `safety/` | All file, SQL and subprocess access to the sandbox | Know about cases | 2 |
| `tools/` (registry + executor) | Argument validation, authorization, phase gate, tracing | Business rules, status writes | 3–4 |
| `agent/loop.py`, `context.py` | LLM ↔ tool cycle, budgets, lock, prompt building | Status writes, permission logic | 4 |
| `llm/` | Neutral format ↔ provider format | Tool logic | 4 |
| `prd.py` | PRD storage, versioning, rendering, completeness + honesty checks | Decide approvals | 5 ✅ |
| `approvals.py` | Human decisions for prd / conflict / reclassification / pr (delegates to `pr_review`) | Get called by the agent | 5 ✅ |
| `validation.py` | Requester confirm / unresolved / reopen | Depend on PM approvals | 5 ✅ |
| `followups.py` | Reminder rules (manual run) | LLM calls, scheduling | 5 ✅ |

## 3. Agent identity
The agent is an actor called `agent`, **not a user row**. Every tool call is allowed only if all three hold:
1. `AGENT_PERMISSIONS` contains the capability (never a human-only permission such as `approval.decide`)
2. the target case is the case the turn is running for
3. the **human who started the turn** may access that case

So the agent never sees more than the person it is working for, and because `approvals.decided_by` must reference `users`, it can never approve anything.

## 4. LLM provider layer
- **Neutral message format:** `{role: system|user|assistant|tool, content, tool_calls[{id, name, arguments}], tool_call_id}`. Adapters convert to and from provider formats; the loop never sees provider specifics.
- **`OpenAICompatibleProvider`** (httpx, no SDK): one adapter for any server exposing the OpenAI-style chat-completions + tools API. **Compatible providers are not assumed identical.** The adapter:
  - checks the response shape and returns a typed `LLMResponse(tool_calls, text, usage, error)` instead of raising on surprises
  - handles arguments returned as a JSON string, as an object, or as invalid JSON (→ a validation error fed back to the LLM)
  - generates missing tool-call ids
  - accepts absent `usage` (cost recorded as unknown)
  - detects "tool calling unsupported" (HTTP 400 mentioning tools, or a text-only reply to a tool-required request) → `provider_unsupported`
  - configurable per provider via environment variables: base URL, model, whether `tool_choice: "required"` is sent, request timeout
- **`ReplayProvider`**: returns recorded responses (from `agent_steps` exports or hand-written files). Used by tests, evaluation regressions and as a clearly labelled demo fallback.
- **`NotConfiguredProvider`**: returns `llm_not_configured`; no fake answers.

## 5. Components and status
| Component | Status |
|---|---|
| Routes, human RBAC, audit log, schema with safety triggers, `workflow.transition`, `trace` + evidence validation, agent identity | **Implemented** |
| Agent loop, registry, context builder, OpenRouter adapter, ReplayProvider | **Implemented** (Stage 4); verified live (`docs/llm_verification.md`) |
| Sandbox Collections app, safety layer | Planned (Stage 2). Real code, fictional business |
| Git branches + PR records in `fix_attempts` | Planned (Stage 3). Real git, **simulated PR platform** |
| Tickets / notifications | **Simulated** Jira / email / Slack |
| Follow-ups | **Implemented**: rule-based, manually triggered by an admin |
| React UI (served by FastAPI), evaluation harness | **Implemented** (Stages 6–7) |
| Deployment | Future (local one-command start: `./run.sh`) |

## 6. Rules
1. One agent, 13 tools. The mode comes from the case phase.
2. The LLM proposes; code validates and performs the consequences.
3. The DB is the memory; every turn rebuilds context, so a crash can resume.
4. Safety-critical rules are enforced in the database as well as in code.
5. The sandbox is the only writable codebase; the agent has no merge or approve ability.
