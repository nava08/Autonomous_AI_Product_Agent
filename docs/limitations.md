# Known limitations and unresolved problems

## Not implemented (and why)
| Item | Why | What would be needed |
|---|---|---|
| Real CredResolve integrations (DB, logs, code, Jira, GitHub, Slack/WhatsApp) | Not available; inventing them would be misleading | Connectors behind the same tool interfaces (`tools/` + `safety/`) |
| OS-level sandbox isolation | Out of scope for a POC | Run sandbox tests in a container / separate OS user with no network |
| Deployment / hosting | Deferred (decision D-7); app runs locally with `./run.sh` | A container image + persistent volume for `runtime/` |
| Background scheduler | Deliberately excluded; follow-ups run on demand | A cron or worker that calls `run_followups()` |
| Embedding (semantic) search | Keyword FTS5 is enough for a small corpus | Embeddings + vector index if the corpus grows |
| Real authentication | Demo tokens only (`DEMO_MODE`) | SSO/OAuth; tokens never exposed to the browser |
| Live-model evaluation results | The build workspace can't reach OpenRouter | Run `python -m eval.run_eval --mode live --repeat 3` with a key; results go to `docs/eval_results_live.md` |
| Streaming / async agent turns | Turns run inside the HTTP request (bounded to 8 steps) | Background turn + polling or server-sent events |

## Known limitations of what is built
**AI quality**
- Replay evaluation proves the platform, not the model's judgement. The first live run (Claude Haiku via
  OpenRouter) passed 2/24 checks: the model asked questions instead of using tools. TD-41–TD-45 address the
  causes found in the code; their effect on the live model is **not yet measured** (needs one new live run).
- The "act before asking" rule is a floor, not judgement: one cheap `search_knowledge` call satisfies it.
- Whether behaviour is "intended" (needs PM) or a misconfiguration (no PM) is still the model's call via
  `intended_behaviour`; a wrong call is visible in the trace and correctable, but not prevented.
- Code checks guarantee PRD *structure* and *honest numbers*, not insight. A shallow but complete PRD passes.
- The simulated user gives fixed replies in order; a live model that asks unexpected questions may get
  non-matching answers (and then fail checks), which is a limitation of the harness.

**Safety**
- No OS isolation: agent-written code runs during `pytest` as the backend's OS user, limited only by the runner
  (allow-list, no shell, minimal environment, fixed folder, timeouts). Not safe for malicious code.
- No network blocking for sandbox processes. Path check, then open: a symlink swapped in between could escape (low risk).
- Secret redaction is pattern-based; unusual secret formats may slip through.
- The SQL guard rejects any `;` (even inside a string literal) and limits computation steps, not wall-clock time.

**Workflow**
- One shared sandbox with a process-wide lock: a single backend process is assumed; one fix or merge runs at a time.
- Tests and config are read-only for fixes: the agent can't add a regression test inside its own fix.
- A crash-interrupted fix attempt still counts toward the 2-attempt limit.
- After a successful merge, deleting the merged branch isn't checked (a leftover merged branch is harmless).
- Two PRs touching the same lines: the second merge is aborted cleanly and must be redone.
- Conflict decisions: any PM except the change's author may decide, including the original requester's PM.
- Follow-ups run only when an admin triggers them; notifications are in-app only.
- A full PRD may need several turns because each turn is capped (8 steps, 60k tokens, $0.05).

**UI**
- Functional, not polished; no real-time updates (refresh or act to reload). Demo user switching is for
  evaluation only.
