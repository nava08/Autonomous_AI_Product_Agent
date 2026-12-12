# CredResolve Autonomous AI Product & Engineering Agent

Design docs are in [`docs/`](docs/). The build follows `docs/implementation_plan.md`, stage by stage.

## Current status: Stage 1 complete
| Capability | Status |
|---|---|
| Health endpoint, React + Vite shell | Implemented |
| SQLite schema (all tables), seed data, append-only audit log | Implemented |
| Backend RBAC (token → user → role permission check) | Implemented |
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
