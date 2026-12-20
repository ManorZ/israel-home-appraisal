#!/usr/bin/env bash
# Install the israel-home-appraisal skill for Claude Code (user scope),
# so it works from any directory.
#
# Usage:
#   ./setup.sh              Symlink this repo into ~/.claude/skills (updates via git pull)
#   ./setup.sh --copy       Install a standalone copy instead of a symlink
#   ./setup.sh --uninstall  Remove the installed skill
#   ./setup.sh --force      Replace an existing install that points elsewhere
#   ./setup.sh --help

set -euo pipefail

SKILL_NAME="israel-home-appraisal"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SKILLS_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills"
DEST="$SKILLS_DIR/$SKILL_NAME"

MODE="link"
FORCE=0

usage() { sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

for arg in "$@"; do
  case "$arg" in
    --copy)      MODE="copy" ;;
    --uninstall) MODE="uninstall" ;;
    --force)     FORCE=1 ;;
    -h|--help)   usage; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; usage >&2; exit 1 ;;
  esac
done

if [[ ! -f "$SRC/SKILL.md" ]]; then
  echo "Error: SKILL.md not found next to setup.sh ($SRC)." >&2
  exit 1
fi

# --- Uninstall -------------------------------------------------------------
if [[ "$MODE" == "uninstall" ]]; then
  if [[ -L "$DEST" ]]; then
    rm "$DEST"
    echo "Removed symlink $DEST"
  elif [[ -d "$DEST" ]]; then
    if [[ -f "$DEST/SKILL.md" ]] && grep -q "^name: $SKILL_NAME" "$DEST/SKILL.md"; then
      rm -rf "$DEST"
      echo "Removed copy $DEST"
    else
      echo "Refusing to delete $DEST: it doesn't look like this skill." >&2
      exit 1
    fi
  else
    echo "Nothing to uninstall at $DEST"
  fi
  exit 0
fi

# --- Install ---------------------------------------------------------------
mkdir -p "$SKILLS_DIR"

if [[ -L "$DEST" ]]; then
  current="$(readlink -f "$DEST" || true)"
  if [[ "$MODE" == "link" && "$current" == "$SRC" ]]; then
    echo "Already installed: $DEST -> $SRC"
    exit 0
  fi
  if [[ $FORCE -eq 0 ]]; then
    echo "$DEST already exists (points to: $current)." >&2
    echo "Re-run with --force to replace it." >&2
    exit 1
  fi
  rm "$DEST"
elif [[ -e "$DEST" ]]; then
  if [[ $FORCE -eq 0 ]]; then
    echo "$DEST already exists (a regular folder)." >&2
    echo "Re-run with --force to replace it." >&2
    exit 1
  fi
  rm -rf "$DEST"
fi

if [[ "$MODE" == "copy" ]]; then
  mkdir -p "$DEST"
  cp -r "$SRC/SKILL.md" "$SRC/references" "$DEST/"
  [[ -f "$SRC/README.md" ]] && cp "$SRC/README.md" "$DEST/"
  echo "Installed a standalone copy at $DEST"
  echo "Note: re-run ./setup.sh --copy --force after updating this repo."
else
  ln -s "$SRC" "$DEST"
  echo "Installed: $DEST -> $SRC"
  echo "Note: don't move or delete this folder, or the link will break."
fi

echo
echo "Done. Restart Claude Code (or open a new session), then run:"
echo "  /$SKILL_NAME"
echo "or just ask for a home appraisal in Israel."
