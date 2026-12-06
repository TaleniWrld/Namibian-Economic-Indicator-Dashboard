#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "Setting up Namibia Economic Monitor..."

PYTHON="${PYTHON:-/Library/Developer/CommandLineTools/usr/bin/python3}"

if ! command -v "$PYTHON" &>/dev/null; then
    echo "ERROR: Python not found at $PYTHON" >&2
    exit 1
fi

echo "Using Python: $("$PYTHON" --version)"

if [ ! -d .venv ]; then
    echo "Creating virtual environment..."
    "$PYTHON" -m venv .venv
fi

echo "Installing pinned dependencies..."
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt

echo "Verifying openpyxl..."
.venv/bin/python -c "import openpyxl; print(f'openpyxl {openpyxl.__version__} OK')"

echo ""
echo "Setup complete."
echo "Run the server with: ./run.sh"
echo "Or: .venv/bin/python server.py"
echo "Then visit http://127.0.0.1:8000"