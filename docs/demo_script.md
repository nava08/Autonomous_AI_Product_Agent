# Demo video script (about 7 minutes)

Before recording: `./run.sh --demo`, then open http://localhost:8000. If you have a key in `.env`, the banner
disappears and new cases use the real model.

1. **Intro (30 s).** One agent, real tools on a fictional Collections app, humans approve everything. Show the
   [Replay demo] label: seeded cases use scripted model decisions, and new cases use the live model.
2. **S1, ambiguous bug (1 min), as Riya.** Open "collection dashboard". The agent asked which date and number, then
   investigated. Switch to **Dev** → case → *Agent trace & evidence*: the E# evidence (API 12900 vs DB 10200, code line),
   the classification citing it, `attempt_fix` passing all tests.
3. **S5, failed fix (1 min), as Dev.** Open "Early-morning payments" → trace: attempt 1 failed at tests (click it:
   `test_explicit_ist_offset_late_evening`), rolled back, no PR; attempt 2 with a revised hypothesis passed.
   Inbox → **Approve & merge** both PRs (only engineers can).
4. **S3, wrong initial classification (45 s), as Arjun.** Inbox: the agent proposes "intended behaviour" with evidence
   (policy CP-12, config, dialer logs). Category stays *bug* until **Confirm intended behaviour**. No fix was offered.
5. **S2, ambiguous requirement (1 min), as Arjun.** Open the AI-productivity case → PRD tab: problem, users,
   alternatives (non-AI option), requirements with rationale, acceptance criteria, metrics marked *tbd*.
   Version history: open v1 (an invented "1 minute" target), explain that code refused it, then v2.
6. **S4, conflicting stakeholders (1 min), as Meera.** Inbox: CSV (Arjun, finance) vs PDF (Meera, auditors).
   **Accept change** → refused: authors can't decide their own change. Switch to **Arjun** → *Keep original* needs a
   comment → decide. The PRD tab shows the full conflict record.
7. **Ownership (45 s).** As **Riya**, open the merged dashboard case → **Yes, resolved** → then reopen with an
   explanation. As **Dev**, update a ticket. As **Admin**, run follow-ups with +30 h.
8. **Failure handling (30 s).** Raise a new case with no key configured: the case is saved, agent status *failed*,
   Retry. Mention budgets: 8 steps, 12 tool calls, 60k tokens, $0.05 per turn.
9. **Close (30 s).** `pytest` (424 tests: 413 backend + 11 browser), `eval/run_eval` results, `docs/limitations.md`.
