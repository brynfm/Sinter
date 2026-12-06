---
paths:
  - "hooks/*.py"
  - "mods/*/.claude-plugin/plugin.json"
  - "skills/*/skill/SKILL.md"
---
# Launch checklist: a new hook, mod or skill

Before its first push, each line true or its why-not in the commit message:
- Every surface: CLI, VS Code, desktop, web, claude.ai chat, sandbox on/off: works there or says what it does instead.
- Mod: logic in sessions.py / a skill / a hook; the mod only calls it; no-mod path = one cheap command; tests both.
- Hook: fails open; inside its time budget; Windows paths, Git Bash and PowerShell; reads no credential file.
- Skill: caps and flag lists that tests enforce (skill-files.md); chat pack rebuilt when its text ships to claude.ai;
  description says when to use it.
- Tests confine every write (tmp roots; never the real machine.local.json, sessions database, ~/.claude, remote mode);
  `claude -p` passes `--no-session-persistence`.
- No private or work name in files that publish (private-names test; `sinter.py publish` checks).
- Reaches the machine: `sinter.py install` plan lists it; mods built (build.mts, built.json); board: `install.py --part
  board` + Reload Window.
- A mistake found while launching: a guard (test or hook) or `Guard: none: <why>` (knowledge capture).
