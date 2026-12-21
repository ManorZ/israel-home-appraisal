#!/usr/bin/env bash
# Install the israel-home-appraisal skill for Claude Code (user scope),
# so it works from any directory.
#
# Usage:
#   ./setup.sh              Link the skill files into ~/.claude/skills (updates via git pull)
#   ./setup.sh --copy       Install a standalone copy instead of symlinks
#   ./setup.sh --uninstall  Remove the installed skill
#   ./setup.sh --force      Replace an existing install that points elsewhere
#   ./setup.sh --help

set -euo pipefail

SKILL_NAME="israel-home-appraisal"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SKILLS_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills"
DEST="$SKILLS_DIR/$SKILL_NAME"

# Only these files are part of the skill. Everything else in the repo
# (README, examples/, .git, ...) is deliberately NOT installed.
SKILL_FILES=(SKILL.md references scripts)

MODE="link"
FORCE=0

usage() { sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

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
      echo "Removed $DEST"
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

for f in "${SKILL_FILES[@]}"; do
  if [[ ! -e "$SRC/$f" ]]; then
    echo "Error: $SRC/$f is missing." >&2
    exit 1
  fi
done

# Is DEST already a correct symlink-mode install of this repo?
already_linked() {
  [[ -d "$DEST" && ! -L "$DEST" ]] || return 1
  for f in "${SKILL_FILES[@]}"; do
    [[ -L "$DEST/$f" && "$(readlink -f "$DEST/$f")" == "$SRC/$f" ]] || return 1
  done
  # No stray extras (e.g. leftovers from a previous layout)
  [[ "$(ls -A "$DEST" | wc -l)" -eq "${#SKILL_FILES[@]}" ]] || return 1
}

if [[ "$MODE" == "link" ]] && already_linked; then
  echo "Already installed: $DEST"
  exit 0
fi

if [[ -L "$DEST" ]]; then
  current="$(readlink -f "$DEST" || true)"
  if [[ "$current" == "$SRC" ]]; then
    # Older layout: whole repo symlinked (exposes README, examples/, .git).
    echo "Replacing old whole-repo symlink with a skill-files-only install."
    rm "$DEST"
  elif [[ $FORCE -eq 1 ]]; then
    rm "$DEST"
  else
    echo "$DEST already exists (points to: $current)." >&2
    echo "Re-run with --force to replace it." >&2
    exit 1
  fi
elif [[ -e "$DEST" ]]; then
  if [[ $FORCE -eq 0 ]]; then
    echo "$DEST already exists." >&2
    echo "Re-run with --force to replace it." >&2
    exit 1
  fi
  rm -rf "$DEST"
fi

mkdir -p "$DEST"
if [[ "$MODE" == "copy" ]]; then
  for f in "${SKILL_FILES[@]}"; do cp -r "$SRC/$f" "$DEST/"; done
  echo "Installed a standalone copy at $DEST"
  echo "Note: re-run ./setup.sh --copy --force after updating this repo."
else
  for f in "${SKILL_FILES[@]}"; do ln -s "$SRC/$f" "$DEST/$f"; done
  echo "Installed: $DEST"
  for f in "${SKILL_FILES[@]}"; do echo "  $f -> $SRC/$f"; done
  echo "Note: don't move or delete this folder, or the links will break."
fi

echo "Not installed (repo-only): README.md, examples/, and other non-skill files."
echo
echo "Done. Restart Claude Code (or open a new session), then run:"
echo "  /$SKILL_NAME"
echo "or just ask for a home appraisal in Israel."
