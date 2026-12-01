#!/bin/sh
set -eu
case "${1:-}" in
  claude) skill_dir="$HOME/.claude/skills/nudge" ;;
  codex) skill_dir="$HOME/.agents/skills/nudge" ;;
  *) echo 'Usage: scripts/install-skill.sh claude|codex' >&2; exit 2 ;;
esac
cd "$(dirname "$0")/.."
cargo install --locked --no-default-features --path . --bin nudge-report
mkdir -p "$skill_dir/scripts"
cp .agents/skills/nudge/SKILL.md "$skill_dir/SKILL.md"
cp .agents/skills/nudge/scripts/public_github.py .agents/skills/nudge/scripts/public_pr.py "$skill_dir/scripts/"
echo "Installed $skill_dir/SKILL.md. Open a new agent session in your project."
if ! command -v nudge-report >/dev/null; then
  echo "Add ${CARGO_INSTALL_ROOT:-${CARGO_HOME:-$HOME/.cargo}}/bin to PATH before starting the agent."
fi
