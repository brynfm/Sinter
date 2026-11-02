# What each mod does

Release {{release}}. The source is in `marketplace/`, as TypeScript that Claude Code loads directly, so there is no compiled code to trust. `VALIDATE.txt` lists every hook and call that Claude Code's validator found.

## guard

Stops mistakes in shared working trees and limits subagents.

- Refuses `python` started with no program, a search over a whole drive, and in projects set up for CIDE's sessions: sweeping `git add`, commits with no path, and tree-wide restores.
- Warns a subagent at 80% of its context cap and refuses its tool calls at the cap. The default cap is the `agentContextCap` option in `guard/.claude-plugin/plugin.json`.
- Stops background commands a subagent left running when it reports.
- After an Agent call, says which agent worktrees can be removed.

Hooks: `agent.spawn`, `tool.call`, `turn.step`, `turn.complete`.

Processes it starts: `python ~/.claude/skills/sessions/sessions.py worktrees --brief`, which only reports.

Files: reads project files to judge a command; writes its own log.

## coordinator

Keeps one project's Claude sessions in step, using the state CIDE already stores on the machine.

- Reads the session board every two minutes and wakes the coordinator session when something needs it. The wake is a prompt submitted to that session.
- Raises desktop notifications when a session needs the user, held while a program the user named is running.
- Feeds a local status page, written to the user's Claude folder and opened from there.
- Once a day deletes that user's old subagent transcripts and, if configured, sets `cleanupPeriodDays` in their settings. Options: `subagentDays` and `conversationDays` in `coordinator/.claude-plugin/plugin.json`.

Hooks: `session.start`, `session.attach`, `session.measure`, `session.send`, `session.receive`, `turn.start`, `turn.step`, `turn.complete`, `agent.spawn`, `tool.call`, `prompt.submit`, `command.run`, `ui.render`.

Processes it starts:

- `python ~/.claude/skills/sessions/sessions.py` with various commands, including `board` (which may run `gh`, see the README), `tidy` (the deletion above), `backup` (a daily copy of the sessions database inside the project's `.claude/`) and `tokens --update --detach` (a background count of token use)
- `tasklist` on Windows or `ps` elsewhere, to see whether a named program is running
- `uname -s`, and `python -c` to read a process id
- a notification command: `scripts/toast.ps1` on Windows, the system's own elsewhere

Network: none from the mod's own code. The page `dashboard/index.html` loads fonts from `fonts.googleapis.com` and `fonts.gstatic.com` when opened in a browser.

Files: reads and writes under the user's Claude folder and the project's `.claude/`. Writes nothing to its install folder.

## screen-share

Hides personal text while the user shares their screen. It is off until the user runs `/screen-share`, and the switch holds for every session on that computer.

- Hides emails, the home folder's user name, names the user lists, keys and tokens, IP addresses, amounts and phone numbers in what Claude Code draws.
- The model still reads everything: this changes the display only and is no data-loss control.

Hooks: `session.start`, `turn.start`, `command.run`, `ui.render`.

Processes it starts: `git config` to read the user's name and email, so it can hide them.

Files: reads its options; writes its on or off flag to the user's Claude folder.
