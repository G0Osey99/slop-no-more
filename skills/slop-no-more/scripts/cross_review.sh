#!/usr/bin/env bash
# Optional: ask a DIFFERENT model family to review a rewrite (idea from ItsssssJack/SlopMonster:
# a model is bad at hearing its own accent). Review only; it never edits the text.
#   scripts/cross_review.sh [--from-gpt] ORIGINAL REWRITE
# Uses the first installed reviewer from another family: `codex` (unless the author is GPT),
# then `gemini`, then `claude`. Otherwise prints the prompt to paste into another model
# family's chat and exits 127.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
from_gpt=false
if [ "${1:-}" = --from-gpt ]; then
  from_gpt=true
  shift
fi
[ $# -eq 2 ] && [ -r "$1" ] && [ -r "$2" ] || { echo "usage: cross_review.sh [--from-gpt] ORIGINAL REWRITE" >&2; exit 64; }
FULL="$(cat "$HERE/../prompts/cross_review.txt")

=== ORIGINAL ===
$(cat "$1")

=== REWRITE ===
$(cat "$2")"
if [ "$from_gpt" = false ] && command -v codex >/dev/null 2>&1; then
  codex exec --skip-git-repo-check --sandbox read-only "$FULL"
elif command -v gemini >/dev/null 2>&1; then
  gemini -p "$FULL"
elif command -v claude >/dev/null 2>&1; then
  claude -p "$FULL"
else
  echo "cross_review: no eligible reviewer CLI found. Paste the text below into a different model family's chat:" >&2
  printf '%s\n' "$FULL"
  exit 127
fi
