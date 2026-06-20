#!/bin/bash

# Exit on any error
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON="${PYTHON:-python3}"
export PIP_CACHE_DIR="$SCRIPT_DIR/.pip-cache"
export PLAYWRIGHT_BROWSERS_PATH="$SCRIPT_DIR/.playwright-browsers"

echo "Ensuring pip is available..."
"$PYTHON" -m pip --version >/dev/null 2>&1 || "$PYTHON" -m ensurepip --upgrade

echo "Checking playwright..."
if "$PYTHON" - <<'PY' >/dev/null 2>&1
from importlib.metadata import version
parts = version("playwright").split(".")
current = tuple(int(part) for part in parts[:3])
raise SystemExit(0 if current >= (1, 60, 0) else 1)
PY
then
    echo "Playwright already installed."
else
    echo "Installing/upgrading playwright..."
    "$PYTHON" -m pip install --user --upgrade "playwright>=1.60.0"
fi

echo "Installing browser binaries (Chromium)..."
"$PYTHON" -m playwright install chromium

if [ "${1:-}" = "--setup-only" ]; then
    echo "Setup complete."
    exit 0
fi

echo "Starting the scraper..."
"$PYTHON" facebook_reurl_scraper.py
