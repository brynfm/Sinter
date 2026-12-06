# Sinter

Claude Code setup kit. Ships rules (`rules/`), skills (`skills/*/skill/`), hooks (`hooks/`), agents (`agents/`),
mods (`mods/`), settings (`settings/`), chat pack (`chat/`); `sinter.py` installs them into a machine's Claude config.
People: README.md (what, daily use), INSTALL.md (install steps), mods/README.md (mods, build).

Installing Sinter on a machine (`setup-sinter` skill): this file is for changing Sinter; skip it.

## Principles
- Every Claude surface: CLI, VS Code, desktop Code tab, Claude Code on the web, claude.ai chat, remote workspaces;
  sandbox on or off. Scope a surface by what it can do technically, never by one user's employer blocking it; carry
  every piece that can work there, adapt the rest.
- Mod first, never mod only: logic where every setup has it (sessions.py, skills, hooks); mod calls it
  automatically; no-mod path = one cheap command; tests cover both. Why: sandbox sessions load no mods.
- Marketplaces: only `anthropics/claude-plugins-official` + Sinter's `sinter-mods`. Third-party skill -> vetted copy under
  `third-party/` after a security check, never an `extraKnownMarketplaces` entry.
- Script editing a tracked or shared file: compute whole new text, check every replacement matched, then write (or
  temp file + replace). Never `open(path, "w")` before applying: once emptied a file, lost another session's
  uncommitted hunks.
- Every `claude -p` from a tool call or script passes `--no-session-persistence`, else each run lands in the user's
  session list. A probe that must keep its transcript deletes it after reading, says so.

## Traps
- Guard G6 refuses any shell text holding the words `sessions.py mode`, commit messages too.
- `sessions.py status --next`: text = new job each; existing job -> bare `j<id>`, one `--next` flag each; the flags
  replace the whole list (job left out = dropped); comma list keeps first, drops rest silently. Run `sessions.py jobs`
  first; change only the doing line -> omit `--next`. Dropped job: `job j<id> reopen` (makes it current: set the real
  current after).
- `gh` often off the session PATH: `gh: command not found` != not signed in; find the exe (`where.exe gh`, WinGet
  packages folder). Reads work; auto mode refuses writes (External System Writes): user runs them, `sessions.py ask
  --run "<command>"` with full path. Never route around.
- Bash tool: collapses `\\` in heredocs; apostrophes can break parsing -> write a script file. `cat > file` with no
  stdin hangs.
- Agent briefs: a `testing.py run` an agent backgrounds dies with it -> foreground, timeout at tool max; commit
  first near its cap. Builders' tool layer halves backslashes in written TS tests -> write via Python, repr-check.
  claude-api skill load alone overflows an 80k-capped agent -> WebFetch Anthropic pages instead.
  Never import test helpers outside pytest: confinement lives only in conftest fixtures (2026-12-01: a probe upgraded
  the real sessions.db).
- `isolation: "worktree"` once targeted another repo (old window): check the worktree's repo before relying on it.
- `skills/sessions/tests/test_day.py`, `test_here.py` show M with empty numstat: line endings, ignore. "never stage"
  text in old docs: frozen, no live rule.

## Where facts live
- `.claude/rules/knowledge.md`: stores, what each will not answer.
- Area rules, load by `paths:`:
  - `.claude/rules/areas/mods.md`: mods build, validate, board install, kit limits.
  - `.claude/rules/areas/skill-files.md`: test-enforced caps and flag lists on skill text.
  - `.claude/rules/areas/launch.md`: checklist before a new hook, mod or skill first ships.
