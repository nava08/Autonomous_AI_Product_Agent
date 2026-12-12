# Collections app (sandbox)

Fictional application that the AI agent investigates and may patch on git branches.
All data is invented. Run its tests from this folder (each test builds its own temporary database):

    python -m pytest -q

CLI: `python -m collections_app.cli {dashboard --date D | payments-on --date D | can-call --time HH:MM}`
(needs `SANDBOX_DB` pointing to a database built from `data/seed_sandbox.sql`).
