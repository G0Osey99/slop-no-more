#!/usr/bin/env bash
# Install the slop-no-more skill into agent skill directories.
#
#   ./install.sh                 # universal ~/.agents/skills + detected agents
#   ./install.sh --project       # .agents/skills (and .claude/skills) in this repo
#   ./install.sh --agent codex,cursor,gemini-cli
#   ./install.sh --copy          # copy instead of symlink (Windows, or a frozen install)
#   ./install.sh --dry-run       # print targets, change nothing
#   ./install.sh --list          # show the agent names this script knows
#
# The skill follows the Agent Skills format, so every host below loads the same
# SKILL.md. Hosts not listed here can use `npx skills add <owner>/<repo>`.
set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ -f "$ROOT/slop-no-more/SKILL.md" ]; then
  SKILL="$ROOT/slop-no-more"
elif [ -f "$ROOT/skills/slop-no-more/SKILL.md" ]; then
  SKILL="$ROOT/skills/slop-no-more"
else
  echo "install.sh: no skill folder found under $ROOT" >&2
  exit 1
fi

SCOPE=global
COPY=0
FORCE=0
DRY=0
AGENTS=""

usage() {
  cat <<'EOF'
usage: ./install.sh [--agent NAME[,NAME...]] [--global|--project] [--copy] [--force] [--dry-run]
       ./install.sh --list

  --agent NAME   install only these hosts (comma-separated); see --list
  --global       user-level skill directories (default)
  --project      skill directories in the current repo
  --copy         copy the skill instead of symlinking it
  --force        back up an existing non-symlink under ~/.local/share/slop-no-more/backups, then link
  --dry-run      print the target paths and change nothing
  --list         print known hosts and their global paths
EOF
}

global_dir() {
  case "$1" in
    claude-code) echo "$HOME/.claude/skills" ;;
    dsh|deepseek-harness) echo "${DSH_HOME:-$HOME/.dsh}/skills" ;;
    codex|cline|zed|warp|kilo|droid|promptscript) echo "$HOME/.agents/skills" ;;
    cursor) echo "$HOME/.cursor/skills" ;;
    gemini-cli) echo "$HOME/.gemini/skills" ;;
    github-copilot) echo "$HOME/.copilot/skills" ;;
    opencode) echo "$HOME/.config/opencode/skills" ;;
    amp|universal|replit) echo "$HOME/.config/agents/skills" ;;
    windsurf) echo "$HOME/.codeium/windsurf/skills" ;;
    continue) echo "$HOME/.continue/skills" ;;
    goose) echo "$HOME/.config/goose/skills" ;;
    roo) echo "$HOME/.roo/skills" ;;
    kiro-cli) echo "$HOME/.kiro/skills" ;;
    junie) echo "$HOME/.junie/skills" ;;
    qwen-code) echo "$HOME/.qwen/skills" ;;
    trae) echo "$HOME/.trae/skills" ;;
    aider-desk) echo "$HOME/.aider-desk/skills" ;;
    *) return 1 ;;
  esac
}

project_dir() {
  case "$1" in
    claude-code) echo "$PWD/.claude/skills" ;;
    dsh|deepseek-harness) echo "$PWD/.dsh/skills" ;;
    cline|codex|cursor|gemini-cli|github-copilot|opencode|amp|universal|replit|kilo|droid|zed|warp|promptscript) echo "$PWD/.agents/skills" ;;
    windsurf) echo "$PWD/.windsurf/skills" ;;
    continue) echo "$PWD/.continue/skills" ;;
    goose) echo "$PWD/.goose/skills" ;;
    roo) echo "$PWD/.roo/skills" ;;
    kiro-cli) echo "$PWD/.kiro/skills" ;;
    junie) echo "$PWD/.junie/skills" ;;
    qwen-code) echo "$PWD/.qwen/skills" ;;
    trae) echo "$PWD/.trae/skills" ;;
    aider-desk) echo "$PWD/.aider-desk/skills" ;;
    *) return 1 ;;
  esac
}

known_agents() {
  printf '%s\n' claude-code dsh codex cursor gemini-cli github-copilot opencode \
    amp universal replit windsurf cline roo kiro-cli junie continue goose \
    qwen-code trae aider-desk kilo droid zed warp promptscript
}

detected_targets() {
  printf '%s\n' "$HOME/.agents/skills"
  if [ -d "${DSH_HOME:-$HOME/.dsh}" ]; then global_dir dsh; fi
  if [ -d "$HOME/.claude" ]; then global_dir claude-code; fi
  if [ -d "$HOME/.cursor" ]; then global_dir cursor; fi
  if [ -d "$HOME/.gemini" ]; then global_dir gemini-cli; fi
  if [ -d "$HOME/.copilot" ]; then global_dir github-copilot; fi
  if [ -d "$HOME/.config/opencode" ]; then global_dir opencode; fi
  if [ -d "$HOME/.codeium/windsurf" ]; then global_dir windsurf; fi
  return 0
}

while [ $# -gt 0 ]; do
  case "$1" in
    --agent)
      [ $# -ge 2 ] || { echo "--agent needs a value" >&2; exit 64; }
      AGENTS="${AGENTS:+$AGENTS,}$2"
      shift 2 ;;
    --agent=*) AGENTS="${AGENTS:+$AGENTS,}${1#--agent=}"; shift ;;
    --global) SCOPE=global; shift ;;
    --project) SCOPE=project; shift ;;
    --copy) COPY=1; shift ;;
    --force) FORCE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --list)
      printf '%-16s %s\n' AGENT "GLOBAL PATH"
      for agent in $(known_agents); do
        printf '%-16s %s\n' "$agent" "$(global_dir "$agent")"
      done
      exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 64 ;;
  esac
done

TARGETS=""
if [ -n "$AGENTS" ]; then
  while IFS= read -r agent; do
    [ -n "$agent" ] || continue
    dir=""
    if [ "$SCOPE" = project ]; then
      dir="$(project_dir "$agent" || true)"
    else
      dir="$(global_dir "$agent" || true)"
    fi
    if [ -z "$dir" ]; then
      echo "unknown agent: $agent (try --list)" >&2
      exit 64
    fi
    TARGETS="${TARGETS}${dir}"$'\n'
  done <<< "$(printf '%s' "$AGENTS" | tr ',' '\n')"
elif [ "$SCOPE" = project ]; then
  TARGETS="$PWD/.agents/skills"$'\n'"$PWD/.claude/skills"$'\n'
else
  TARGETS="$(detected_targets)"
fi

failed=0
installed=0
while IFS= read -r dir; do
  [ -n "$dir" ] || continue
  dest="$dir/slop-no-more"
  if [ "$DRY" = 1 ]; then
    printf 'would install %s\n' "$dest"
    continue
  fi
  mkdir -p "$dir"
  if [ -L "$dest" ]; then
    rm -f "$dest"
  elif [ -e "$dest" ]; then
    if [ "$FORCE" = 1 ]; then
      backup_root="$HOME/.local/share/slop-no-more/backups"
      mkdir -p "$backup_root"
      backup="$backup_root/$(basename "$dest")-$(date +%Y%m%d%H%M%S)"
      mv "$dest" "$backup"
      printf 'backed up %s -> %s\n' "$dest" "$backup"
    else
      printf 'skip %s (exists and is not a symlink; use --force to move it aside)\n' "$dest" >&2
      failed=1
      continue
    fi
  fi
  if [ "$COPY" = 1 ]; then
    cp -R "$SKILL" "$dest"
    rm -rf "$dest/tests/local" "$dest/__pycache__" "$dest/scripts/__pycache__"
    rm -f "$dest/.DS_Store"
    printf 'copied %s\n' "$dest"
  else
    ln -s "$SKILL" "$dest"
    printf 'linked %s -> %s\n' "$dest" "$SKILL"
  fi
  installed=$((installed + 1))
done <<< "$(printf '%s\n' "$TARGETS" | awk 'NF && !seen[$0]++')"

if [ "$DRY" = 0 ]; then
  printf '%d target(s) installed\n' "$installed"
fi
exit "$failed"
