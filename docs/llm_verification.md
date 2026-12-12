# Live LLM verification

Command: `cd backend && python -m scripts.llm_verify` (4 probes through the real `OpenAICompatibleProvider`).
Run by the project owner on their local machine (the build workspace cannot reach openrouter.ai).

## Result — 2026-12-13: PASS

| Probe | What it checks | Result |
|---|---|---|
| Configuration | provider `openrouter`, base URL `https://openrouter.ai/api/v1`, key present | OK |
| Model | `anthropic/claude-haiku-5.5` | OK |
| A. First tool call | Valid tool call with valid JSON arguments | **PASS** |
| B. `tool_choice: "required"` | Accepted by the model endpoint | **PASS** |
| C. Second tool call after a tool result | Round trip with `tool_call_id`; model makes a different next call | **PASS** |
| D. Tool calls in one reply | Informational (the loop runs at most 3 per reply) | 2 |
| Tokens used (all probes) | | 1,808 |

## What this proves, and what it doesn't
- **Proves:** authentication, model availability, tool-calling compatibility, and the multi-step tool-result round trip the agent loop depends on (TD-17, Stage 4).
- **Does not prove:** decision quality in the five scenarios. That's measured by the evaluation runs (Stage 7).
- **Parallel tool calls:** the model returned 2 calls in one reply, so the loop's limit of 3 per reply (`MAX_TOOL_CALLS_PER_RESPONSE`) is relevant in practice.

Re-run this check whenever `LLM_MODEL` or the provider changes.
