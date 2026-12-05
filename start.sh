#!/bin/sh
# Starts FinSight on this laptop only. Backend: http://127.0.0.1:8000  App: http://localhost:3000
cd "$(dirname "$0")" || exit 1
export NEXT_TELEMETRY_DISABLED=1
trap 'kill 0' INT TERM EXIT
(cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000) &
(cd frontend && npx next dev --hostname 127.0.0.1 --port 3000) &
echo "FinSight is starting. Open http://localhost:3000   (Ctrl+C stops it)"
wait
