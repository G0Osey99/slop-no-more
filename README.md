# Slop No More

[![CI](https://github.com/G0Osey99/slop-no-more/actions/workflows/ci.yml/badge.svg)](https://github.com/G0Osey99/slop-no-more/actions/workflows/ci.yml)

A portable Agent Skill that rewrites or reviews human-facing writing (papers, statements, application essays, cover letters, emails, posts, docs, fiction) so it reads as written by a specific person for a specific reader, without changing what it says.

It follows the [Agent Skills specification](https://agentskills.io/specification), so the same folder runs in Claude Code, OpenAI Codex, Cursor, Gemini CLI, GitHub Copilot, OpenCode, DeepSeek Harness, and other hosts that read `SKILL.md`.

## Install

**Claude Code (plugin):**

```
/plugin marketplace add G0Osey99/slop-no-more
/plugin install slop-no-more@slop-no-more
```

**Claude Desktop / Claude.ai:** download `slop-no-more.zip` from the [latest release](../../releases/latest) and upload it under Settings → Capabilities → Skills.

**Any Agent Skills host:**

```bash
git clone https://github.com/G0Osey99/slop-no-more.git
cd slop-no-more
./install.sh --dry-run    # show the target paths
./install.sh              # ~/.agents/skills plus any detected host
./install.sh --agent codex,cursor,gemini-cli,dsh
```

Or let the skills CLI place it:

```bash
npx skills add G0Osey99/slop-no-more --skill slop-no-more -a codex -a cursor -a gemini-cli
```

Manual: copy `skills/slop-no-more` into the host's skill directory. `~/.agents/skills/` is read by Codex, Cursor, Gemini CLI, OpenCode, Amp, Cline, Roo, Zed, and others. Claude Code reads `~/.claude/skills/`. DeepSeek Harness reads `~/.dsh/skills/`. The full host matrix, invocation rules, and the few things that do not port are in [COMPATIBILITY.md](COMPATIBILITY.md).

The installer symlinks by default, so edits are live. Use `--copy` on Windows or for a frozen install.

## Use

```
/slop-no-more  <paste text, or name a file>
/slop-no-more review  <text>        # findings only, no rewrite
/slop-no-more polish  <text>        # light touch
```

The slash form works in Claude Code and Cursor. Codex uses `$slop-no-more` or `/skills`. Gemini CLI and the other hosts trigger from the description. The skill also triggers on plain requests: "humanize this", "this got flagged by ZeroGPT", "does this sound like AI?".

The bundled scanner runs on its own (Python 3, standard library only):

```bash
python3 skills/slop-no-more/scripts/slopscan.py scan draft.txt --genre academic
python3 skills/slop-no-more/scripts/slopscan.py doctor --check
python3 skills/slop-no-more/scripts/slopscan.py diff draft.txt draft_revised.txt
python3 skills/slop-no-more/scripts/slopscan.py verify draft.txt draft_revised.txt --mode rewrite   # one gate
python3 skills/slop-no-more/scripts/slopscan.py outline draft.txt
python3 skills/slop-no-more/scripts/slopscan.py doctor --check
python3 skills/slop-no-more/scripts/slopscan.py diff draft.txt draft_revised.txt
python3 skills/slop-no-more/scripts/slopscan.py verify draft.txt draft_revised.txt --mode rewrite   # one gate --protect "Gaia catalog, IRB"   # lock your own terms
python3 skills/slop-no-more/scripts/slopscan.py scan essay.txt --words 300-375 --strict
python3 skills/slop-no-more/scripts/slopscan.py scan reply.txt --sentences =3 --strict
python3 skills/slop-no-more/scripts/slopscan.py overlap paper.docx reading.txt slides.txt   # shared wording for attribution review
python3 skills/slop-no-more/scripts/slopscan.py profile my_old_paper.docx draft.txt          # draft vs how you actually write
```

`verify` is the one gate for a finished edit. It auto-protects time bounds and quotations, then fails on lost names, numbers, references, length drift above 25%, under-editing for a rewrite, and over-editing for polish or text the user says is their own. Pass `--mode rewrite|polish|own`.

The [scoped editing procedure](skills/slop-no-more/references/scoped-edits.md) keeps detector notes separate from the accepted text and preserves everything outside the selected lines. Use `--shape paragraph` when a prose opener should stay one paragraph. The assembler checks replacement shape and common placeholders before it writes the output. Review claims separately.

## Preferences

`skills/slop-no-more/preferences.md` holds standing rules the skill follows on every piece: banned punctuation (`semicolon`, `dash`, `colon`, `parenthesis`, `exclamation`), an optional sentence-length cap, a contractions setting, and free-text notes on wording. It ships blank. Fill it in before zipping for Claude Desktop, or keep a personal copy at `$SLOP_NO_MORE_PREFS`, `~/.config/slop-no-more/preferences.md`, or `~/.claude/slop-no-more/preferences.md`. Preferences override the skill's style advice. Run `prefs` to inspect the effective settings. Use the same repeatable `--prefs FILE` options when checking the edit. `--strict` makes failed machine-checkable preferences or limits return a nonzero status, and `diff --strict` also fails on dropped names, numbers, references, lists, or a length change above 20% with no explicit limit.

Paths under `benchmark/` cited in `references/evidence.md` refer to the private development repo and are not included here.

## License

MIT
