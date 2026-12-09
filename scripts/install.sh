#!/usr/bin/env bash
# Install agy9 into the user's home directory.
#
#   bash scripts/install.sh [--with-agents] [--force]
#
# --with-agents  copy config/agents/*.md to ~/.gemini/config/agents/
# --force        overwrite existing agent files (backup is still made)

set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${AGY9_HOME:-$HOME/.local/share/agy9}"
BIN="${AGY9_BIN:-$HOME/.local/bin}"
AGENTS_DIR="$HOME/.gemini/config/agents"
WITH_AGENTS=0
WITH_SKILL=0
FORCE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-agents) WITH_AGENTS=1; shift ;;
    --with-skill) WITH_SKILL=1; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
done

for cmd in python3 curl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "missing required command: $cmd" >&2
    exit 1
  fi
done

mkdir -p "$DEST" "$BIN" "$HOME/.config/agy9"
cp -f "$ROOT"/bridge/*.py "$DEST"/
mkdir -p "$DEST/agents"
cp -f "$ROOT"/config/agents/*.md "$DEST/agents"/
install -m 755 "$ROOT/bin/agy9" "$BIN/agy9"
install -m 755 "$ROOT/bin/agy9-role" "$BIN/agy9-role"
install -m 755 "$ROOT/bin/agy9-add-roles-mcp" "$BIN/agy9-add-roles-mcp"
cp -f "$ROOT"/config/agy9.example.json "$HOME/.config/agy9/config.example.json"
if [[ ! -f "$HOME/.config/agy9/config.json" ]]; then
  cp -f "$ROOT"/config/agy9.example.json "$HOME/.config/agy9/config.json"
fi

env_example="$HOME/.config/agy9/env.example"
if [[ ! -f "$env_example" ]]; then
  cat >"$env_example" <<'EOF'
# Copy this file to ~/.config/agy9/env and fill in your key.
# chmod 600 ~/.config/agy9/env
NINEROUTER_API_KEY=
NINEROUTER_BASE_URL=http://127.0.0.1:20128
BRIDGE_PORT=20129
EOF
fi

if [[ "$WITH_AGENTS" -eq 1 ]]; then
  mkdir -p "$AGENTS_DIR"
  for file in "$ROOT"/config/agents/*.md; do
    name="$(basename "$file")"
    target="$AGENTS_DIR/$name"
    if [[ -e "$target" ]]; then
      backup="$target.bak-$(date +%Y%m%d-%H%M%S)"
      cp -f "$target" "$backup"
      echo "backup: $backup"
      if [[ "$FORCE" -ne 1 ]]; then
        echo "skip existing agent: $target (use --force to replace)"
        continue
      fi
    fi
    cp -f "$file" "$target"
    echo "installed agent: $target"
  done
fi

if [[ "$WITH_SKILL" -eq 1 ]]; then
  skill_dir="$HOME/.gemini/config/skills/agy9-delegate"
  mkdir -p "$skill_dir"
  cp -f "$ROOT/config/skills/agy9-delegate/SKILL.md" "$skill_dir/SKILL.md"
  echo "installed skill: $skill_dir"
fi

echo
echo "Installed to: $DEST"
echo "Launcher:     $BIN/agy9"
echo
echo "Next:"
echo "  1. edit ~/.config/agy9/config.json and set models.fast / models.strong"
echo "     to your own 9router model IDs (they are not fixed by this project)."
echo "  2. cp $env_example ~/.config/agy9/env"
echo "  3. edit ~/.config/agy9/env and set NINEROUTER_API_KEY"
echo "  4. chmod 600 ~/.config/agy9/env"
echo "  5. $BIN/agy9 doctor"
echo "  6. $BIN/agy9 --combo fast"
echo
echo "MCP role tools (native parent + 9router roles as tools):"
echo "  $BIN/agy9-add-roles-mcp /path/to/project"
echo "  cd /path/to/project && agy"
echo "  then ask the parent to use agy9_implementer / agy9_reviewer"
echo
echo "Split mode (native parent + shell role commands):"
echo "  agy"
echo "  $BIN/agy9-role implementer --task-file /tmp/task.md"
echo "  $BIN/agy9-role reviewer --task-file /tmp/review.md"
echo "  (or re-run with --with-skill to install the agy9-delegate skill)"
echo
if [[ ":$PATH:" != *":$BIN:"* ]]; then
  echo "Note: $BIN is not in PATH; add it or use the absolute path above."
fi