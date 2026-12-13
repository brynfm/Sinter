# What each mod does

Release {{release}}. The source is in `marketplace/`, as TypeScript that Claude Code loads directly, so there is no compiled code to trust. `CALLS.txt` lists every engine call each mod's source makes; `VALIDATE.txt` holds the validator's view.

Terms: a session is one running Claude conversation. A subagent is a helper Claude that a session starts for one job. A worktree is an extra Git checkout. "Claude folder" means `~/.claude`.

## guard

Stops mistakes in shared Git checkouts and limits subagents. Its limits are Sinter's own and add to your policy.

- Refuses `python` started with no program, a search over a whole drive, and in projects set up for Sinter's sessions: sweeping `git add`, commits with no path, and tree-wide restores.
- Warns a subagent at 80% of its context cap and refuses its tool calls at the cap. The default cap is the `agentContextCap` option in `guard/.claude-plugin/plugin.json`.
- Stops background commands a subagent left running when it reports.
- After an Agent call, says which agent worktrees can be removed.

Hooks: `agent.spawn`, `tool.call`, `turn.step`, `turn.complete`.

Processes it starts: `python ~/.claude/skills/sessions/sessions.py worktrees --brief`, which only reports.

Files: reads project files to judge a command; writes its log, `~/.claude/mods/guard-errors.log`.

## coordinator

Keeps one project's sessions in step, using the state Sinter already stores on the machine.

- Reads the session board every two minutes and wakes the user's coordinator session when something needs it. The wake is a prompt submitted to that session, with no one typing.
- Sends messages between that user's sessions on the machine, through Claude Code's own session messaging.
- Registers a `sessions` tool that Claude can call and a matching command, and opens a side pane.
- Raises desktop notifications when a session needs the user, held while a program the user named in its options is running.
- Feeds a local status page in the project's `.claude/session-roles/dashboard/`. The page can drop request files there that `sessions.py requests` applies.
- While the user has turned on remote mode, refuses the question dialog in their sessions so that questions reach them another way. Switches remote mode on when the user's phone attaches to the coordinator session. It never switches it off when the phone leaves: remote mode ends when the user types a prompt in another session or turns it off.
- Once a day deletes that user's old subagent transcripts and sets `cleanupPeriodDays` in their settings if configured. Options: `subagentDays` and `conversationDays` in `coordinator/.claude-plugin/plugin.json`.

Hooks: `session.start`, `session.attach`, `session.measure`, `session.send`, `session.receive`, `turn.start`, `turn.step`, `turn.complete`, `agent.spawn`, `tool.call`, `prompt.submit`, `command.run`, `ui.render`.

Processes it starts:

- `python ~/.claude/skills/sessions/sessions.py` with `agents`, `job`, `backup` (a daily copy of the sessions database inside the project), `tokens --update --detach` (a background count of token use), `board` (may start a background `gh issue list`), `advance`, `requests`, `usage`, `here`, `asked`, `remote --check`, `remote on`, `spoke` and `tidy` (the deletion above)
- an extra `sessions.py here --json` on a prompt after start or compaction, in the calling session's project with its session and process IDs. The reminder shows the unread note count and the command to read the notes. It includes no note text and leaves the notes unread.
- `tasklist` on Windows or `ps` elsewhere, to see whether a named program is running
- `uname -s`, and `python -c` to read a process id
- a notification command: on Windows `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File scripts/toast.ps1` from its folder; elsewhere the system's own

Network: none from the mod's own code. The page `dashboard/index.html` uses the installed JetBrains Mono. If that font is missing, the page uses the copy bundled with the roadmap page where it can read it (a browser tab, after the roadmap page has been written). Anywhere else, the VS Code side bar included, it uses a system monospace font. The page loads nothing from the internet.

Files: reads and writes under the Claude folder and the project's `.claude/`. Writes nothing to its install folder.

## screen-share

Hides personal text while the user shares their screen. It is off until the user runs `/screen-share`, and the switch holds for every session on that computer.

- Hides emails, the home folder's user name, names the user lists, keys and tokens, IP addresses, amounts and phone numbers in what Claude Code draws.
- The model still reads everything. This changes the display only, so it is no data-loss control.

Hooks: `session.start`, `turn.start`, `command.run`, `ui.render`.

Processes it starts: `git config` to read the user's name and email, so it can hide them.

Files: reads its options; writes its on or off flag to the Claude folder.
