# skillmkt

A minimal skill market for Claude Code and Codex: one git repo of `SKILL.md` folders plus one stdlib-only script (`skills.py`).
Distilled from Uber's engineering post *How Uber Evals 1 Million Agent Skill Invocations a Month* (2026-11-23) — we keep the
"one repo + thin installer + small linter" core and skip telemetry, three-tier markets, papercut automation and ablation evals (single-user scale).

```
skills/<name>/SKILL.md   # one folder per skill, extra scripts/refs allowed
skills.py                # list | lint | add | remove | report
test_skills.py           # python -m unittest
```

```powershell
python skills.py lint                      # lint all skills (exit 1 on errors)
python skills.py list                      # install state per agent
python skills.py add hello --agent claude  # or codex / all; --dest DIR to override
python skills.py remove hello --agent claude
python skills.py report                   # writes skillmkt-report.html: lint + install state per agent, open in a browser
```

Language: `--lang zh-TW` (before the command) or `$env:SKILLMKT_LANG = "zh-TW"` switches messages, lint results and the HTML report to Traditional Chinese; default is English. Skill contents (names, descriptions) are never translated, and `--help` text stays English. If your console cannot show Chinese, unprintable characters appear as `\uXXXX` instead of crashing (your own `PYTHONIOENCODING` error handler is left alone).

```powershell
python skills.py --lang zh-TW report
```

Defaults: `~/.claude/skills` (Claude Code), `~/.codex/skills` (Codex). Check yours and use `--dest` if different.

## Behaviour

- **Copy, never link.** Source skills containing symlinks/junctions are refused; install targets that are links count as modified.
- **Won't clobber your edits.** Each destination keeps `.skillmkt.json` (sha256 per file). `add`/`remove` only touch a skill that is
  installed by this tool and byte-identical to the record; otherwise they print `CONFLICT` and change nothing.
- **Staged install.** `add` copies to a unique hidden temp dir (`.<name>.XXXX`, cleaned up on any failure) first and swaps only after the copy and hashing succeed, so a failed update keeps the old install; the manifest is saved after each skill.
- **Lint errors** (block `add`): missing `SKILL.md`/frontmatter, `name` != folder name, empty `description`, body >= 500 lines.
  **Warnings**: no numbered steps, no failure-handling text. A pass is a format check, not proof the skill works.

Limits: the swap (delete old, rename new) and the manifest write are separate steps, so a crash or write error between them can leave an install the tool no longer recognises (it then reports CONFLICT; fix by hand); no concurrency lock on the manifest; Codex skill discovery paths are not verified against Codex docs here.

## License

MIT, see [LICENSE](LICENSE).
