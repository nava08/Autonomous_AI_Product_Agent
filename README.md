# CredResolve Autonomous AI Product & Engineering Agent

Design docs are in [`docs/`](docs/). The build follows `docs/implementation_plan.md`, stage by stage.

## Current status: Stage 1 + architecture-review changes complete
| Capability | Status |
|---|---|
| Health endpoint, React + Vite shell | Implemented |
| SQLite schema v2 (16 tables) with safety triggers, seed data, append-only audit log and trace | Implemented |
| Backend RBAC (token → user → role permission check) | Implemented |
| Agent identity (`authorize_agent`: capability + same case + initiator's case access) | Implemented (used by the tool executor from Stage 2/4) |
| `workflow.transition()` and trace/evidence validation | Implemented (called by agent tools from Stage 3/4) |
| Create/list/read cases, post messages | Implemented (messages are **stored only**) |
| AI agent | **Not connected yet** (Stage 4). The API returns `agent_status: "not_connected"`; no fake replies |
| Sandbox app, investigation tools, fixes, PRDs, tickets, approvals | Planned (Stages 2–5) |
| Demo login | Simulated: fixed demo tokens `tok-<username>`, exposed by `/api/demo/users` only when `DEMO_MODE=true` |

## Run locally
Requirements: Python 3.11+, Node 18+.

```bash
# backend
cd backend
pip install -r requirements.txt
python -m app.seed --reset          # create runtime/app.db with demo data
uvicorn app.main:app --reload       # http://localhost:8000/docs

# frontend (second terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173
```

## Tests
```bash
cd backend && python -m pytest -q
```

## Demo users
| Username | Role | Token |
|---|---|---|
| riya, kiran | requester | `tok-riya`, `tok-kiran` |
| arjun (PM-A), meera (PM-B) | pm | `tok-arjun`, `tok-meera` |
| dev | engineer | `tok-dev` |
| admin | admin | `tok-admin` |
