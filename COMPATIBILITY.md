# Running Slop No More in other agents

Short version: `SKILL.md` is already the portable format. It was written to the
[Agent Skills specification](https://agentskills.io/specification), which Claude Code, OpenAI Codex,
Cursor, Gemini CLI, GitHub Copilot, OpenCode, DeepSeek Harness, and dozens of other hosts read
directly. Nothing needs to be rewritten per host. What was missing was installation and a handful of
Claude-shaped instructions.

## What changed for portability

| Before | After |
|---|---|
| Installed only at `~/.claude/skills/slop-no-more` (or uploaded to Claude.ai) | `./install.sh` installs to `~/.agents/skills` and any detected host |
| Personal preferences read from `~/.claude/slop-no-more/preferences.md` only | `$SLOP_NO_MORE_PREFS`, `~/.config/slop-no-more/preferences.md`, then the Claude Code path |
| "Outside Claude Code, set `SLOP_NO_MORE_BUNDLED_PREFS=1`" | No host check. The scanner reads the same files everywhere; the env var only opts out of personal files |
| Scanner commands assumed the working directory was the skill folder | The skill says to run from the folder holding `SKILL.md`, and to prefix the path otherwise |
| Cross-review could only use Codex or Gemini from Claude | `codex`, `gemini`, or `claude`, whichever is installed, with `--from-gpt` to skip Codex |
| `~/.claude` was the only documented home | `compatibility:` frontmatter, `AGENTS.md`, and this file document the portable contract |

## Format conformance

The frontmatter uses only specification fields:

| Field | Value | Spec limit |
|---|---|---|
| `name` | `slop-no-more` | matches folder, 1–64 chars, lowercase/hyphens |
| `description` | 510 chars, trigger-rich | max 1024 |
| `license` | `MIT` | free text |
| `compatibility` | hosts, Python 3.8+, no network | max 500 |
| `metadata.version` | `1.9.5` | string map |

The body is 128 lines, under the recommended 500, and every referenced file resolves relative to
`SKILL.md`. `tests/test_packaging.py` enforces these limits.

## Install

```bash
./install.sh --dry-run      # show targets
./install.sh                # ~/.agents/skills plus any detected host
./install.sh --agent codex,cursor,gemini-cli
./install.sh --project      # .agents/skills and .claude/skills in this repo
./install.sh --copy         # copy instead of symlink (Windows, frozen install)
./install.sh --force        # replace a stale copy, backing it up under ~/.local/share/slop-no-more/backups
```

The default install writes one universal copy at `~/.agents/skills/slop-no-more`, which Codex,
Cursor, Gemini CLI, OpenCode, Amp, Cline, Roo, Zed, Warp, Kilo, Droid, and others scan. It also adds
the host-specific directory when that host is present.

| Host | `--agent` | Global path | Project path |
|---|---|---|---|
| Claude Code | `claude-code` | `~/.claude/skills/` | `.claude/skills/` |
| DeepSeek Harness | `dsh` | `~/.dsh/skills/` | `.dsh/skills/` |
| Codex | `codex` | `~/.agents/skills/` (older builds: `~/.codex/skills/`) | `.agents/skills/` |
| Cursor | `cursor` | `~/.cursor/skills/` | `.agents/skills/` |
| Gemini CLI | `gemini-cli` | `~/.gemini/skills/` | `.agents/skills/` |
| GitHub Copilot | `github-copilot` | `~/.copilot/skills/` | `.agents/skills/` |
| OpenCode | `opencode` | `~/.config/opencode/skills/` | `.agents/skills/` |
| Amp / Universal | `amp` | `~/.config/agents/skills/` | `.agents/skills/` |
| Windsurf | `windsurf` | `~/.codeium/windsurf/skills/` | `.windsurf/skills/` |
| Cline | `cline` | `~/.agents/skills/` | `.agents/skills/` |
| Roo Code | `roo` | `~/.roo/skills/` | `.roo/skills/` |
| Kiro CLI | `kiro-cli` | `~/.kiro/skills/` | `.kiro/skills/` |
| Junie | `junie` | `~/.junie/skills/` | `.junie/skills/` |
| Continue | `continue` | `~/.continue/skills/` | `.continue/skills/` |
| Goose | `goose` | `~/.config/goose/skills/` | `.goose/skills/` |
| Qwen Code | `qwen-code` | `~/.qwen/skills/` | `.qwen/skills/` |
| AiderDesk | `aider-desk` | `~/.aider-desk/skills/` | `.aider-desk/skills/` |

This table is a snapshot of the [skills CLI agent list](https://github.com/vercel-labs/skills/blob/main/docs/agents.md),
which tracks 80+ hosts. Paths move; re-check that file before trusting a row.

DeepSeek Harness does not read the Claude Code directories. Its local provider scans `~/.dsh/skills`
(rank 400) and `~/.agents/skills` (rank 500), so the universal install already makes the skill visible.
The native `~/.dsh/skills` link outranks it and is the one to prefer. Inside a DSH session, `DSH_HOME`
moves the `~/.dsh` root.

## Invocation per host

| Host | Automatic | Manual | Notes |
|---|---|---|---|
| Claude Code | description match | `/slop-no-more` | subagents and forked context available |
| Codex | description match | `/skills` or `$slop-no-more` | no subagents; scripts run under its sandbox |
| Cursor | description match | `/slop-no-more` | also reads `.claude/skills/` for compatibility |
| Gemini CLI | description match | none | asks permission before activating; adds the skill folder to allowed paths |
| DeepSeek Harness | description match | none | the `skill` tool loads the body; `~/.dsh/skills` wins over `~/.agents/skills` |
| Copilot / OpenCode / others | description match | host-specific | same `SKILL.md` |

## What does not port

- **The `/slop-no-more` slash command.** That syntax is Claude Code (and Cursor). Elsewhere the
  description triggers the skill, or the user names it.
- **`context: fork` / subagents.** The meaning check in step 7 already falls back to a separate
  side-by-side pass when the host cannot spawn a subagent. No frontmatter extension is used.
- **`${CLAUDE_SKILL_DIR}` and `$ARGUMENTS`.** Not used. The skill says to run from the folder that
  holds `SKILL.md` instead.
- **Hooks, `allowed-tools`, model pins.** Not used. The skill only needs Python 3.8+.
- **Cross-family review.** Needs the `codex`, `gemini`, or `claude` CLI. Otherwise it prints the
  prompt for the user to paste.

## Distribution routes

1. **Local repo (what you have now).** `./install.sh` symlinks the working tree into every detected
   host. Edits are live everywhere.
2. **GitHub.** Push the repo, then any host the skills CLI knows:

   ```bash
   npx skills add <owner>/slop-no-more --skill slop-no-more -a claude-code -a codex -a cursor -a gemini-cli
   npx skills add <owner>/slop-no-more --all      # every skill to every agent
   ```

   Project installs are recorded in `skills-lock.json` for CI restores.
3. **Claude.ai / desktop.** Upload `dist/slop-no-more.zip` (or the personal variant) under
   Settings → Capabilities → Skills. Only Claude reads that zip.

## Verification status

Checked here on 2026-12-09:

- `npx skills-ref validate slop-no-more` (the reference validator from agentskills.io) reports
  `Valid skill`.
- `python3 -m unittest discover -s slop-no-more/tests` passes, 81 tests.
- `install.sh --dry-run`, `--list`, symlink, `--copy`, and `--force` runs pass in a temporary `HOME`.
- `tests/test_packaging.py` validates the frontmatter limits, referenced files, portable preference
  paths, and the installer.
- The scanner runs from outside the skill directory and resolves its own folder.
- On this machine the installer linked the skill into `~/.agents/skills`, `~/.claude/skills`,
  `~/.gemini/skills`, and `~/.copilot/skills`.

Not checked here: a live cold-start trigger inside each third-party host. The format is the shared
contract; the host-side behavior still needs a smoke test per host you actually use.

## Keeping it portable

- Keep frontmatter to `name`, `description`, `license`, `compatibility`, `metadata`, and
  `allowed-tools`. Anything else is vendor-specific and silently ignored elsewhere.
- Keep resource references relative to the skill folder.
- Never make `~/.claude` the only place a preference or config can live.
- Run `tests/test_packaging.py` before publishing a new zip.
