# Sinter mods

Claude Code mods for projects run with /sessions (one Claude session per part of a project, the sessions
handing each other work).

- **guard**: refuses commands that are unsafe in a working tree several sessions share: `git add -A`, a commit
  of the whole index, a revert that can discard another session's edits. These git rules act only in projects
  /sessions has set up. In an autonomous project (its CLAUDE.md holds `## Decisions: autonomous project`) it also
  refuses a push that skips the pre-push secret scan (`--no-verify`, `core.hooksPath`). In every project it refuses
  Python started with no program, and a search over a whole drive or home folder
  (`find /`, `grep -r x ~`, `Get-ChildItem -Recurse C:\`, Glob or Grep there), which can run for hours and slow the
  whole machine, and says where to look instead. In every project it also refuses `claude` (with `-p` or without:
  a tool call has no terminal, so every run there is headless) without an explicit non-Fable `--model`
  (`--model opus`): run on Fable, it bills usage credits without asking. The model must be written out: a
  `--model $VAR` is refused as unreadable. In every project it refuses a shell command naming Claude's login file
  (`.credentials.json`), its conversation history or `~/.claude.json`: the machine's Read deny covers only the Read
  tool. In every project it refuses a model's write into a board's request folder
  (`.claude/session-roles/dashboard/requests/`, by a file tool; from the shell any line naming it except one plain read,
  optionally piped into filters), a write to Sinter's Pi budget file (`models.json` in Sinter's Pi state folder,
  the same way) and `sessions.py pi models budget` or `apply`: only
  you raise a paid spending cap: the board's Set cap types the command into a terminal and you press Enter, or you
  run it in your own terminal. When a subagent reports, it stops any background command that agent
  left running. It also caps each subagent's context in every project: past 80% of the cap the agent is told its context, at the cap its tool calls are refused and it reports (option
  `agentContextCap`; a brief's `Context cap: Nk` line overrides it). After each Agent call of the main conversation
  it tells the controller when agent worktrees (`.claude/worktrees/agent-*`) have nothing unmerged, are removable,
  kept a day or too many, with the command that removes the merged ones (`sessions.py worktrees --clean [NAME]`;
  added after uncleaned agent worktrees filled a disk).
- **coordinator**: the coordinator session's heartbeat. Every two minutes, as plain code with no model call, it
  reads the board, raises a desktop notification when a session needs you, wakes the coordinator only when
  something needs it, and writes the session board page. It also guards Fable spend: once the week's Fable use
  passes the share in `SINTER_FABLE_SHARE`, each Fable step and agent runs on Opus until the week resets; the
  session is told once and the board marks it. At a share of 100 a session someone is watching keeps Fable, and
  Claude Code asks before it spends extra usage. Key sessions' main loop keeps the session's own model (`sessions.py key` shows or changes which
  sessions are key; your own terminal can always change a flag, a session only in an autonomous project: the
  coordinator for another session, a lead for the coordinator); the board notes when use is ahead of an even pace,
  which changes nothing.
  Without this mod the main loop keeps the session's own model; on a plan with no Fable window there is no effect.
- **screen-share**: screen-share mode, for every project, off by default. `/screen-share` (or `on`, `off`) hides
  personal and secret text in what Claude Code draws, in every session on the computer; the model still reads
  everything. See "Screen share" below.
- **sinter-extension**: one VS Code extension, `sinter.sinter`: the session board in the secondary side bar, and Sinter, a
  colour theme in the board's palette, with JetBrains Mono. It runs where Claude Code runs (on a remote host,
  there); the fonts go where VS Code runs. The board is one page, `<project>/.claude/session-roles/dashboard/index.html`
  (workspace style: the folder's), written by the coordinator: VS Code shows it in Sinter's side bar; elsewhere (a
  terminal, the desktop app's Code tab) open it in a browser; Claude Code on the web has none; never build another.

## Needs

- Claude Code 2.1.296 or later.
- Python 3 and the /sessions skill (`sinter.py install` puts it in place).
- Notifications: built in on Windows and macOS; `notify-send` on Linux.
- The side bar: VS Code 1.94 or later.

## Install on a computer

1. The mods come with Sinter: follow "Install" in `../README.md` (a clone or a zip). Claude Code reads the mods
   from that folder every time, so keep it.
2. Its steps run these for the mods, with `python3` in place of `python` off Windows. `"<sinter>"` is the folder
   holding `sinter.py`, wherever it is; keep the quotes:

```
claude plugin marketplace add "<sinter>/mods"
claude plugin install guard@sinter-mods --scope user
claude plugin install coordinator@sinter-mods --scope user --config "heavyPrograms=<programs>"
claude plugin install screen-share@sinter-mods --scope user
python "<sinter>/mods/sinter-extension/install.py"
```

3. Reload each VS Code window, and run `/reload-plugins` in sessions already running.

No heavy programs: leave out `--config` (an empty value is refused; unset, the coordinator's defaults hold). No
`claude` command, or a policy that blocks the marketplaces: `../INSTALL.md` step 5.

Installing the guard says `1 userConfig option not yet set`: its context cap. Nothing to do: unset, the cap is
`agentContextCap`'s default in `guard/.claude-plugin/plugin.json`. To change it, `/plugin configure guard@sinter-mods`.

VS Code on one machine and Claude Code on another (Remote-SSH; Windows, Linux or macOS on either side): the
remote host first, everything there, the last line as `--part board`, run in a VS Code terminal connected to it
(its `code` installs there); then the machine running VS Code, `python "<sinter>/mods/sinter-extension/install.py"`:
the extension and the fonts. A machine used both ways takes both in one go (no `--part`).

Each mod installs once per computer and acts in every project /sessions has set up there; a project needs
nothing of its own.

## Options

coordinator, `heavyPrograms`: process names, comma-separated, without `.exe`; a trailing `*` matches any name it
starts (`blender, Resolve, obs64`). While one runs (a render, an edit, anything full screen), notifications
wait and then come as one, and `sessions.py busy` says busy, so sessions hold costly work. Empty by default
(renamed from `games` 2026-10-17: rename the key under `pluginConfigs` in `~/.claude/settings.json`). Set it at
install (`--config`); change it later in `/config`.

coordinator, `subagentDays` (default 30) and `conversationDays` (default 365): once a day, from any session in a
/sessions project, `sessions.py tidy` deletes subagent transcripts last written more than `subagentDays` ago
(never reopened; mostly screenshots) and sets Claude Code's `cleanupPeriodDays` to `conversationDays`. Change
either in `/config`; a change applies at once.

guard, `agentContextCap` (thousand tokens; default in `guard/.claude-plugin/plugin.json`; 0 = off): each
subagent's cap. Its context is read from each model step's usage. Past 80% its next tool result tells it its
context; at the cap every tool call is refused with "report now". A brief or a resume prompt sets its own with a
line `Context cap: Nk`. Never the main conversation, a fork, or the engine's own forks (memory, compaction).

## Screen share

Type `/screen-share on` before you share your screen and `/screen-share off` afterwards. `/screen-share` on its
own switches it. The command takes effect at once, even while Claude is working, and applies to every session on
the computer: the others follow within two seconds and show `screen share on` under the prompt. It never turns
itself off.

Rows are hidden as they are drawn, so turn it on before the content appears. A plain terminal keeps what it
already printed above the prompt, so clear it or open a new one after turning screen share on.

Each hidden piece is replaced by a label:

- keys and tokens: `[secret]` (for a `password=`-style setting the key stays and the value is hidden)
- emails: `[email]`
- the home folder's user name, in paths, in `~/.claude/projects` folder names and as a word anywhere: `[user]`
- names: `[name]`
- card numbers: `[card]`
- IP addresses: `[ip]`
- amounts of money: `[amount]`
- phone numbers: `[phone]`

Some harmless text gets hidden too: a shell `$10` reads as an amount, a four-part version such as `is 1.2.3.4` as
an IP address, and a zero-padded id as a phone number. After a password, secret or token name, a value of any
length hides when it is quoted, follows `=` with no space or follows a flag (`--token x`), so `password: "none"`
hides too; in prose (`secret: none`) a value shorter than 8 characters stays.

Names come from your git `user.name` and `user.email`, both the global ones and a project's own when it sets
others, plus the words in the option `screenShareWords`: names,
companies or hosts, comma-separated, matched as whole words in any case. Set it with
`/plugin configure screen-share@sinter-mods`.

It covers your prompts, Claude's replies, command output (`/status` shows your account), question dialogs, the
notices under the logo and the spinner's words. While it is on, tool rows are drawn short: the tool, one line of its
input and at most 20 lines of its result. A folded group shows only counts by tool (`Read 3 · Grep 2`), and ctrl+o
shows no more. A row it cannot draw shows `[hidden]`.

The coordinator mod follows the same switch. While screen share is on, its notifications wait and come as one
after you turn it off, its line under the prompt (your job and what comes next) is gone, and the session pane
shows only `Screen share on: details hidden`. The line and the pane follow a change within two seconds.

It cannot hide:

- the prompt box while you type
- a `!` command and its output, a slash command's arguments and output no command owns: these rows give a mod no way in
- the permission dialog, which shows a command or a file's whole content
- notifications from anything but the coordinator
- status lines and panes of mods other than the coordinator
- log lines
- the header (folder, account)
- the window or terminal title
- the board and the VS Code side bar
- a teammate's message of several parts
- thinking text, the todo list and the plan-approval dialog
- a name it was not told
- anything a plain terminal printed before you turned it on

## The board

The coordinator writes the page to `<project>/.claude/session-roles/dashboard/index.html`; open that file in a
browser for the full page. The side bar shows the same page for the first workspace folder that has one, or for the
project a workspace folder sits inside; the setting `claudeBoard.dashboardFolder` names another (a repository beside
the project can set it in its own workspace settings). Click a session to go to its tab in VS Code. A session in a
space whose tab is in another window: VS Code brings forward the window on the space's first folder, or opens one,
and that window shows the tab or reopens the session. A space folder with its own board inside hides the project's
board from a window on that folder, so Open on such a session times out; the search for a board also never goes as
high as your home folder.

In the side bar the header's gauges are controls: the day's limit and total (`−` `+`, or `set` when there is no
total). The System fold holds the daily usage budget (`5 d` `7 d` `off`: a fifth or a seventh of the seven-day
window a day, or none). Each click writes a request beside the page; the coordinator mod applies it within ten seconds
(`sessions.py requests`), and the side bar says `pending` until it has. Once today's share is spent, the coordinator
mod tells you and the coordinator once: a warning, the day runs on; usage never pauses it. Every
session's mod saves its usage reading for this in the project's sessions database (`sessions.py usage`).

More than one Claude account: a switch to an account the board does not track shows a row to track it (with its
plan), to say it is a tracked account whose weekly reset moved, `not now` or `never`; the coordinator asks too.
Nothing is tracked without that step. With two or more tracked, the Week line paces all of them weighted by size,
one row each below it, and today's share counts each. `sessions.py account` lists them and changes a plan, size or
name.

Every session's mod also reports the workflow skills, plan scripts and gate commands its main loop runs
(`sessions.py job --event-file`, through `.claude/session-roles/events/`): they move the session's current job
through its stages. `sessions.py gates` holds the project's gate patterns.

Every session's record, and the coordinator's, is in `.claude/session-roles/sessions.db`. The mod redraws the board
within ten seconds of a write to it, and backs it up once a day to `session-roles/backup/` (seven kept).

Each session row has `term`: a terminal of its own, named `<name> [<short id>]`, opened in the project folder (bold
while open). A command a session asks you to run (`sessions.py ask`, when its sandbox refused it) shows under Needs
you; click it and the side bar brings that session's tab forward and types the command into its terminal without
running it. Read it, then press Enter. A command that changed since the page drew it is not typed.

A closed session under Not running has `reopen`: the side bar opens its conversation in a Claude tab, but only
after `sessions.py state` says it runs nowhere at that moment, since opening a running one would start a second copy.

After a window reload the Claude tabs come back, but each session loads only once its tab is shown. `open all`,
in the System fold, shows every session tab in this window in turn, a second apart, and ends on the tab you were on.
Sessions with no tab in this window are left alone.

Each session also has a pane beside its chat in VS Code: its tasks, what it is doing, and an `Open terminal` button
(or `t`) that opens its terminal as `term` does. It opens by itself once per conversation; `/session-pane` opens it
again.

## The look

The extension brings **Sinter**, a colour theme in the board's palette, and the installer puts JetBrains Mono
(SIL Open Font License 1.1, `sinter-extension/fonts/OFL.txt`) in your user font folder. The board and roadmap
pages in Sinter Dark and Sinter Light read in Inter (same licence, `sinter-extension/fonts/Inter-OFL.txt`), from a
copy beside the pages when it is not installed; counts and status words stay in JetBrains Mono. VS Code hands its
theme colours to the Claude chat too, so the sessions take the board's look; Claude's own orange accents, spacing and
code colours stay. The first time it runs on a machine it sets itself in VS Code's user settings there (`LOOK` in
`sinter-extension/look.ts`): the theme, and the two `chat.*` font settings, since the Claude chat reads its fonts only
from those, not `editor.fontFamily`. Once only, and only where you have chosen neither a theme nor a chat font;
otherwise pick Sinter in Preferences: Color Theme. In a remote window the extension runs on the remote host when it
is installed there, else on the machine whose window you look at (the theme only). Read from VS Code's source,
not yet tried in a remote window: the theme is offered either way, and the colour theme is written to the user
settings of the machine whose window you look at, unless the remote host's own `settings.json` already sets one
(then there). Restart VS Code after a first font install. Preferences: Color Theme also offers **Sinter Light** and
**Sinter Dark**, in standard fonts: the chat goes to VS Code's font and the side bar's board follows. All three share
one steel-blue accent, so a state colour means the same in each.
A board or roadmap page in a browser shows the theme chosen in VS Code; its switch overrides that until VS Code's
changes. Dim text stays readable on a poor screen: `sinter-extension/test/contrast.test.js` holds every text and icon
colour to a contrast floor against the ground it sits on, and `sinter-extension/test/tokens.test.js` does the same for
the two pages (a disabled control is the one exception). To change a colour, edit `build/palette.json` and run
`python build/make_themes.py`: it writes the three theme files, the colour block at the top of each page's
`style.css`, and the same block in the board view's waiting note (`sinter-extension/waiting.ts`: build after it).

## Updating

A machine with an older install runs `python sinter.py migrate` (plan, then `--apply`) before reinstalling the mods:
`../INSTALL.md`, "A machine with an older install".

Third-party copies, for whoever maintains Sinter: a machine whose policy blocks marketplaces takes the plugins' skills
as copies in `third-party/` (`../INSTALL.md` step 5). Refresh them where the plugins are installed with `sinter.py
copy-plugins`, then commit `third-party/`. `sinter.py packs` says whether every copy in `third-party/` (plugin copies
and the GitHub ones: mattpocock, cloudflare, humanizer) is still its source's current text; install reminds when that
check is a week old or found one behind.

A marketplace added from a folder is read from the folder itself: replace or edit the folder, then
`/reload-plugins`. For the extension, run `python sinter-extension/install.py` again; for /sessions, its `install.py`.

The extension (`sinter-extension/*.ts`, the look in `look.ts`) and the board page
(`coordinator/dashboard/*.ts`) are TypeScript; the `.js` beside each is generated and committed, so installing needs
no build tools. The board page's parts become one `app.js`, joined in the order its `tsconfig.json` lists them.
After editing any of those `.ts` files, or `coordinator/hooks/board.ts` (their shared types), run the
build from the Sinter folder before committing:
`ELECTRON_RUN_AS_NODE=1 "<VS Code>/Code.exe" mods/build/build.mts` (Linux: `/usr/share/code/code`; or
`node mods/build/build.mts` with Node 22.18 or newer). It type-checks with a pinned TypeScript, fetched once into
`~/.cache/sinter-build/` (never into this folder), and writes nothing unless every check passes; `--check` only checks.

## Tests

- `claude plugin test .` in `guard/`, `coordinator/` and `screen-share/`.
- The page, side bar and look: `node --test` on the files in `sinter-extension/test/` (with no
  Node installed, VS Code's own: `ELECTRON_RUN_AS_NODE=1 <VS Code>/Code --test <files>`).
- The extension's installer: `python -m pytest sinter-extension/test/test_install.py`.
- The build: `--test build/lib.test.mts` the same way. `tests/test_built.py` in the Sinter root fails when a generated
  `.js` is stale or was edited by hand.
