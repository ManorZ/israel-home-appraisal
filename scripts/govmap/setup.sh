#!/usr/bin/env bash
# One-time setup for the bundled GovMap browser tool.
# Creates a private virtualenv outside the skill folder, installs Playwright + Pillow and Chromium.
# Prints the interpreter path to use as GOVMAP_PY.
#
# Usage: bash scripts/govmap/setup.sh [VENV_DIR]
#   VENV_DIR defaults to ${XDG_CACHE_HOME:-$HOME/.cache}/israel-home-appraisal/govmap-venv
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
VENV="${1:-${XDG_CACHE_HOME:-$HOME/.cache}/israel-home-appraisal/govmap-venv}"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$HERE/requirements.txt"
"$VENV/bin/python" -m playwright install chromium
echo "GOVMAP_PY=$VENV/bin/python"
