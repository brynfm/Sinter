If you develop Sinter, read CLAUDE.md first, if present: it governs, this file does not.

# Sinter, for agents

Sinter = setup kit for Claude Code and Google Antigravity; nothing on its own in other agents.
`<url>` below = this repository's link. Install only when the user asked.

## Where to clone (every agent)

- Ask the user where to clone before cloning; never pick silently. Three places, each a new folder `sinter`:
  1. home `~/sinter`: default, recommended.
  2. user's projects folder, a new folder `sinter` in it; user names it, never guess; none -> offer 1, 3.
  3. Documents, or any other place the user names. Documents is often synced (iCloud, OneDrive): warn.
- Refuse (say why in one line, ask again): inside another project or git repo (a parent holds `.git`), the Claude
  config folder, `~/.gemini`. Home itself a git repo (dotfiles) -> default refused too: offer projects folder or
  Documents; never offer the default again.
- Warn (one plain line, user may keep it): synced (OneDrive, iCloud, Dropbox, Google Drive), temp or scratchpad,
  Downloads, Desktop, network or WSL-bridge disk. Why: mods are read from the folder every session; synced, cleaned or
  moved = broken mods. "Keep it, or use the default?"; keep -> go on, never asked again.
- The user's answer to the ask = clone target (default shown):
  - Windows PowerShell: `git clone <url> "$env:USERPROFILE\sinter"`
  - Windows Git Bash: `git clone <url> "$USERPROFILE/sinter"`
  - macOS, Linux, WSL: `git clone <url> ~/sinter`
  - Windows: `USERPROFILE`, never `~` or `$HOME` (may be a network share).
- Unless home is a git repo: the default folder holds `sinter.py` from the same origin -> use it, tell the user the
  path; else ask, never overwrite.
- No user to ask (headless): stop before cloning, report the question.
- Already cloned where refused (cwd project, temp): say why; ask where again (three places); clone again there from the
  same origin (zip: unpack the same zip); never move a folder; old copy removed only on the user's yes, never while it
  is the session folder (remove it from a session in the new one).
- Setup never reads login or credential files; changes no config until the user answers.

## Claude Code

Session in the clone -> `setup-sinter` skill loads; elsewhere -> read `<clone>/.claude/skills/setup-sinter/SKILL.md`
by path, follow it, `<sinter>` = the clone; or the user opens Claude Code in the clone, says "set up Sinter on this
machine". Step refused (sandbox, auto mode, no write access) -> give the user the one command; never route around.
Headless -> stop after the plan. Web (`CLAUDE_CODE_REMOTE=true`): no folder to ask about; INSTALL.md, "Claude Code
cloud sessions".

## Google Antigravity

Ask where, clone per the rule. Then INSTALL.md, "Google Antigravity": plan, show the user, `--apply` on yes;
`--harness antigravity` on every command. Machine list by system: macOS, Linux -> `machine-example.json` with `python3`;
Windows -> `machine-windows.json` with `python`. Claude Code there too -> ask which, or both.

## Other agents (Codex, Cursor, Gemini CLI, ...)

- Tell the user: Sinter needs Claude Code or Antigravity. Offer to clone; ask where first.
- `claude --version` works -> user opens Claude Code in the clone, says "set up Sinter on this machine". Absent ->
  Claude Code's install page (https://code.claude.com/docs/en/setup), or Antigravity.
- Never run `sinter.py install` yourself.

## Failures

Show the output. Write `"<sinter>/issues/<YYYY-MM-DD>-<short name>.md"` (fields: README "Problems"); tell the user
its path. User reads and posts it; never post it.
