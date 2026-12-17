If you develop Sinter, read CLAUDE.md first, if present: it governs, this file does not.

# Sinter, for agents

Sinter = setup kit for Claude Code and Google Antigravity only.
`<url>` below = this repository's link. Install only when the user asked.

## Project roles

Before acting for a project role run `python "$HOME/.claude/skills/sessions/sessions.py" role show <role>` (`$CLAUDE_CONFIG_DIR/skills/...` when set). Act for it only while it names you as holder. Otherwise read and discuss only. A worker sent for one job holds no role.

## Where to clone (every agent)

- Ask the user where to clone before cloning; never pick. Three places, each a new folder `sinter`:
  1. home `~/sinter`: default, recommended.
  2. user's projects folder (user names it, never guess; none -> offer 1, 3).
  3. Documents or another place the user names. Documents is often synced (iCloud, OneDrive): warn.
- Refuse (say why in one line, ask again): inside another project or git repo (a parent holds `.git`), the Claude
  config folder, `~/.gemini`. Home itself a git repo (dotfiles) -> default refused too: offer projects folder or
  Documents; never offer the default again.
- Warn (one line): synced (OneDrive, iCloud, Dropbox, Google Drive), temp or scratchpad,
  Downloads, Desktop, network or WSL-bridge disk. Why: mods load from it; synced, cleaned or moved = broken mods.
  "Keep it, or use the default?"; keep -> go on, never asked again.
- Clone target = the ask's answer (default shown):
  - Windows PowerShell: `git clone <url> "$env:USERPROFILE\sinter"`
  - Windows Git Bash: `git clone <url> "$USERPROFILE/sinter"`
  - macOS, Linux, WSL: `git clone <url> ~/sinter`
  - Windows: `USERPROFILE`, never `~` or `$HOME` (may be a network share).
- Default folder holds `sinter.py` from the same origin (home not a git repo) -> use it, say the path; else ask,
  never overwrite.
- No user to ask (headless): stop before cloning, report the question.
- Already cloned where refused (cwd project, temp): say why, ask where again, clone again there (zip: unpack again);
  never move a folder; old copy removed only on the user's yes, never from a session inside it.
- Setup never reads login or credential files; changes no config until the user answers.

## Claude Code

Session in the clone -> `setup-sinter` skill loads; elsewhere -> read `<clone>/.claude/skills/setup-sinter/SKILL.md`
by path, follow it, `<sinter>` = the clone; or the user opens Claude Code in the clone, says "set up Sinter on this
machine". Step refused -> give the user the one command; never route around.
Headless -> stop after the plan. Web (`CLAUDE_CODE_REMOTE=true`): INSTALL.md, "Claude Code cloud sessions". Desktop
Code tab = Claude Code.
- Default: full install and session team (why: WHY.md, "What the session team costs and buys"); user may decline a
  piece; never trim for cost.
- Board = `<project>/.claude/session-roles/dashboard/index.html`, written by the coordinator; VS Code side bar, else
  browser; web: none; never build another.

## Google Antigravity

Clone per the rule. Then INSTALL.md, "Google Antigravity" (Windows: `machine-windows.json`): plan, show it, `--apply`
on yes; `--harness antigravity` on every command. Claude Code too -> ask which, or both.

## Other agents (Codex, Cursor, Gemini CLI, ...)

- Tell the user: Sinter needs Claude Code or Antigravity. Offer to clone; ask where first.
- `claude --version` works -> user opens Claude Code in the clone, as above. Absent ->
  Claude Code's install page (https://code.claude.com/docs/en/setup), or Antigravity.
- Never run `sinter.py install` yourself.

## Failures

Show the output; point at README "Problems". Write `"<sinter>/issues/<YYYY-MM-DD>-<short name>.md"` only on
the user's yes; tell them its path; never post it.
