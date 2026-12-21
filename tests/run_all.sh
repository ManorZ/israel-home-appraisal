#!/usr/bin/env bash
# Run the full regression harness.
#   bash tests/run_all.sh                 # against this repo's skill files
#   SKILL_ROOT=/path/to/skill bash tests/run_all.sh   # spec layer against another copy
#   bash tests/run_all.sh --snapshot DIR  # run twice: repo, then DIR (both must pass)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
cd "$REPO"
export PYTHONDONTWRITEBYTECODE=1

run() {
  echo "=== SKILL_ROOT=${1} ==="
  SKILL_ROOT="$1" python3 -m unittest discover -s tests -v
}

if [[ "${1:-}" == "--snapshot" ]]; then
  run "$REPO"
  run "$(cd "$2" && pwd)"
else
  run "${SKILL_ROOT:-$REPO}"
fi
