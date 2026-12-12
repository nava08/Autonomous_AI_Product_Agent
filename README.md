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
| Sandbox Collections app (fictional) with 2 reproducible seeded bugs + its own test suite | Implemented (Stage 2) |
| Safety layer: path guard, layered read-only SQL guard, allow-listed subprocess runner | Implemented (Stage 2) |
| Tool registry + executor with 5 read-only investigation tools (traced as evidence) | Implemented (Stage 2); not yet called by an LLM (Stage 4) |
| Create/list/read cases, post messages | Implemented (messages are **stored only**) |
| AI agent | **Not connected yet** (Stage 4). The API returns `agent_status: "not_connected"`; no fake replies |
| Fix pipeline, PRDs, tickets, approvals, LLM loop | Planned (Stages 3–5) |
| Demo login | Simulated: fixed demo tokens `tok-<username>`, exposed by `/api/demo/users` only when `DEMO_MODE=true` |

## Run locally
Requirements: Python 3.11+, Node 18+.

```bash
# backend
cd backend
pip install -r requirements.txt
python -m app.seed --reset          # create runtime/app.db + runtime/sandbox_repo (git) + runtime/sandbox.db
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

## Known limitations (current)
- **No OS-level isolation for the sandbox.** Sandbox code and its tests run as the backend's OS user, in the backend's Python interpreter. Protection comes from the allow-listed runner (argument lists, no shell, fixed working folder, minimal environment, timeouts), not from a container. Code the agent writes in Stage 3 runs inside `pytest` with those limits. Use a container or a separate user before handling real code.
- **No network isolation.** Subprocesses aren't blocked from the network; nothing in the allowed commands uses it.
- **Path check vs file swap race.** A path is resolved and then opened; a symlink swapped in between could escape. Low risk, because only our own code writes to the sandbox.
- **SQL guard is conservative.** A `;` inside a string literal is rejected. The step budget bounds CPU work, not wall-clock time.
- **Search is literal text**, not regex (deliberately, to avoid regex denial-of-service).
- **Trace bounds.** `result_json` keeps at most 50 rows or items and 2,000 characters per string; the LLM may see more than the trace keeps.
- **Single shared sandbox.** One working copy; concurrent fixes are serialised in Stage 3.
- **Secret redaction is pattern-based** (key names + `Bearer`/`Basic`/`Token`/`sk-`/`tok-` values); unusual secret formats may slip through.
