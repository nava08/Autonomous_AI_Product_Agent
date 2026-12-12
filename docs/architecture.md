# Architecture (v2, revised with decisions D-1 to D-8)

## 1. Overview
One FastAPI backend contains:
- **one agent**: an LLM tool-calling loop that talks to the LLM only through a **provider interface**
- **SQLite**, used through plain `sqlite3`
- a **sandbox Collections app** in a local git repo, which the agent investigates and patches

A small React + Vite interface sits on top. Everything runs locally; deployment is deferred.

```mermaid
flowchart LR
  UI[React + Vite UI] -->|REST + X-User-Token| API[FastAPI routes]
  API --> AUTH[auth.py<br/>token → user → role check]
  AUTH --> AG[Agent loop]
  AG --> PI[LLM provider interface]
  PI -.-> P1[Real provider adapter<br/>FUTURE: when key available]
  PI -.-> P0[NotConfigured provider<br/>returns clear error]
  PI -.-> PT[Scripted provider<br/>TESTS ONLY]
  AG --> TR[Tool executor<br/>RBAC + state guard + audit]
  TR --> DB[(app.db)]
  TR --> SAFE[Safety layer<br/>path guard · SQL guard · safe runner]
  SAFE --> SB[Sandbox repo<br/>code · logs · sandbox.db · tests]
  ADM[Admin: Run follow-ups button] --> AG
```

## 2. Components and status

| Component | Status |
|---|---|
| FastAPI routes, RBAC checked in the backend | **Real** |
| Agent loop, tool executor, state guard | **Real** |
| LLM provider interface | **Real** interface. The actual provider adapter is **future** work, waiting on an API key |
| Scripted provider | **Test fixture only**. It replays fixed tool calls so the loop can be tested deterministically. It is never shown as the AI. |
| SQLite app state, audit log, full-text (FTS5) knowledge search | **Real** |
| Sandbox Collections app (code, logs, DB, pytest) | **Real code, fictional business** |
| Sandbox "API" | **Real**. A CLI entry point (`python -m collections_app.cli dashboard --date …`) that returns JSON. It runs through the safe runner, so no second server is needed. |
| Git branches + database PR records + merge after approval | **Real git, simulated PR platform** (no GitHub) |
| Tickets | **Simulated Jira** (database table) |
| Notifications | **Simulated email/Slack** (in-app inbox) |
| Follow-ups | **Real**, triggered manually by an admin button (no background scheduler) |
| Deployment | **Future** (after it works locally) |

## 3. Request lifecycle (bug)
Requester sends a message. `POST /cases/{id}/messages` calls `run_turn()`, which loops through LLM decision → tool → result until the agent asks a question or needs an approval. The reply is returned in the same HTTP response, which is synchronous and simple. If the provider isn't configured, the message is saved and the API returns `503 llm_not_configured`. There is no fake reply.

## 4. Architectural rules
1. **One agent, many tools.** The mode (bug or PM) comes from the case category and changes the prompt section and the allowed tools.
2. **The LLM proposes, code decides.** Every tool call passes the role check, then the state check, then the safety check, then the audit log.
3. **The database is the memory.** Each turn rebuilds context from the DB, so a crash can resume.
4. **RBAC lives in the backend.** The UI user switcher only changes which token is sent, and the server checks every request and every tool call.
5. **The sandbox is the only writable codebase.** All file and subprocess access goes through `safety/`. There is no merge tool for the agent.
