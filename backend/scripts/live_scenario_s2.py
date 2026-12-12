"""Run mandatory scenario S2 against the REAL configured model (not part of the test suite).

Run from backend/:   python -m scripts.live_scenario_s2
Uses a throw-away database in a temp folder (your runtime/ data is untouched). A requester types the
ambiguous request, then answers with canned replies; the script prints every agent reply, the final
PRD state, what the completeness/honesty checks say, and the token/cost totals.
Typical cost on claude-haiku-5.5: a few cents at most (each turn is capped at $0.05).
"""
import os
import sys
import tempfile

USER_TURNS = [
    "We need AI to improve agent productivity.",
    "Agents spend about 4 minutes typing notes after every call and team leads complain about backlogs. "
    "It affects all 40 collection agents. We don't measure productivity formally; calls per shift maybe.",
    "We don't have a target number yet. Budget is small, so a simple option is fine if it works.",
    "Yes, please go ahead and prepare the requirement document for approval.",
]


def main(provider=None, turns=USER_TURNS) -> int:
    os.environ["APP_DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="cr_s2_"), "app.db")
    from app import config
    from app import prd as prd_rules
    from app.agent.loop import run_turn
    from app.db import get_conn
    from app.llm import providers
    from app.seed import reset_database
    from app.trace import redact_text

    if provider is not None:
        providers._override = provider
    elif not config.llm_configured():
        print(f"LLM not configured: {config.llm_settings().problems()}")
        return 2
    reset_database()
    riya = {"id": 1, "role": "requester"}
    case_id = None
    for n, text in enumerate(turns, start=1):
        with get_conn() as conn:
            if case_id is None:
                case_id = conn.execute("INSERT INTO cases (requester_id, title, agent_status) VALUES (1, ?, 'pending')",
                                       (text[:80],)).lastrowid
            conn.execute("INSERT INTO messages (case_id, author_type, author_id, content) VALUES (?, 'user', 1, ?)",
                         (case_id, text))
        result = run_turn(case_id, riya)
        print(f"\n--- turn {n} | user: {text}")
        print(redact_text(f"agent [{result.status}, {result.steps} steps, {result.tool_calls} tools, "
                          f"{result.tokens} tokens, ${result.cost_usd}]: {result.reply or result.error}"))
        with get_conn() as conn:
            if conn.execute("SELECT status FROM cases WHERE id = ?", (case_id,)).fetchone()[0] == "awaiting_approval":
                break
    with get_conn() as conn:
        case = dict(conn.execute("SELECT status, category FROM cases WHERE id = ?", (case_id,)).fetchone())
        tools = [r[0] for r in conn.execute("SELECT tool_name FROM agent_steps WHERE case_id = ? AND kind = 'tool' "
                                            "ORDER BY id", (case_id,))]
        totals = conn.execute("SELECT SUM(input_tokens + output_tokens), SUM(cost_usd) FROM agent_steps "
                              "WHERE case_id = ? AND kind = 'llm'", (case_id,)).fetchone()
        prd = prd_rules.get_prd(conn, case_id)
        print(f"\n=== case: {case}\n=== tools used: {tools}\n=== total tokens {totals[0]}, cost ${round(totals[1] or 0, 4)}")
        if prd:
            sections = prd_rules.sections_of(prd)
            problems = prd_rules.completeness_problems(sections, prd_rules.items(conn, prd["id"], prd_rules.ACTIVE),
                                                       prd_rules.pending_conflicts(conn, prd["id"]))
            problems += prd_rules.honesty_problems(conn, case_id, sections)
            md = conn.execute("SELECT content_md FROM prd_versions WHERE prd_id = ? ORDER BY version DESC LIMIT 1",
                              (prd["id"],)).fetchone()[0]
            print(f"=== PRD v{prd['current_version']} status {prd['status']}; checks: {problems or 'all pass'}\n")
            print(redact_text(md))
        else:
            print("=== no PRD was created")
    return 0


if __name__ == "__main__":
    sys.exit(main())
