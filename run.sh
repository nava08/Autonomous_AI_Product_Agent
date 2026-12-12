#!/usr/bin/env bash
# One-command local start: install dependencies, build the UI, optionally seed demo data, serve on :8000.
#   ./run.sh           keep existing data (creates the seed database on first run)
#   ./run.sh --demo    reset and seed the five [Replay demo] scenarios
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
PORT="${PORT:-8000}"

echo "==> backend dependencies"
"$PYTHON" -m pip install -q -r backend/requirements.txt

echo "==> frontend build"
(cd frontend && npm install --silent && npm run build --silent)

cd backend
if [[ "${1:-}" == "--demo" ]]; then
  echo "==> seeding demo scenarios (database + sandbox are reset)"
  "$PYTHON" -m scripts.seed_demo
elif [[ ! -f ../runtime/app.db ]]; then
  echo "==> first run: creating seed data"
  "$PYTHON" -m app.seed --reset
fi

echo "==> LLM configuration (key never shown)"
"$PYTHON" -m app.config | grep -E '"(provider|model|api_key|configured)"' || true

echo "==> serving on http://localhost:${PORT}"
exec "$PYTHON" -m uvicorn app.main:app --port "$PORT"
