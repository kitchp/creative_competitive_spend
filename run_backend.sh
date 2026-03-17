#!/usr/bin/env bash
# Start the FastAPI backend (API-only, no frontend)
# For development — frontend runs separately via: cd frontend && npm run dev

set -e

cd "$(dirname "$0")"

echo "Starting FastAPI backend on http://localhost:8000"
echo "API docs: http://localhost:8000/docs"
echo ""
echo "In a second terminal, run:  cd frontend && npm install && npm run dev"
echo "Then open:                  http://localhost:5173"
echo ""

uvicorn backend.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --reload \
    --reload-dir backend \
    --reload-dir core \
    --log-level info
