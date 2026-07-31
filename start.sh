#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# Load environment variables from .env
if [ -f .env ]; then
    export "$(grep -v '^#' .env | grep -v '^$' | xargs)"
fi

exec /home/abhi/Music/stack/venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --log-level warning
