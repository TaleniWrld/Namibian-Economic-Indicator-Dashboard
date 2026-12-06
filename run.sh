#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [ ! -d .venv ]; then
    echo "Virtual environment not found. Run ./setup.sh first." >&2
    exit 1
fi

echo "Starting Namibia Economic Monitor; server options may follow (--host, --port)."
exec .venv/bin/python server.py "$@"