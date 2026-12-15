# Sinter mods

Mods change Claude Code itself. Sinter's mods are built for projects run with the sessions skill (`/sessions`), where
each part of a project has its own Claude session and the sessions hand each other work.

## The mods

### guard

The guard refuses commands that can do damage and says what to do instead. It also sends a broad `pytest` run, in a project with a test map, to the test runner; up to three named test files and single tests run as typed.

In projects `/sessions` has set up, it refuses git commands that are unsafe in a working tree several sessions share:
`git add -A`, a commit of the whole index, and a revert that can discard another session's edits. In an autonomous
project (its CLAUDE.md holds `## Decisions: autonomous project`) it also refuses a push that skips the pre-push secret
scan (`--no-verify`, `core.hooksPath`).

In every project it refuses:

- Python started with no program.
- A search over a whole drive or home folder (`find /`, `grep -r x ~`, `Get-ChildItem -Recurse C:\`, Glob or Grep
  there). Such a search can run for hours and slow the whole machine; the refusal says where to look instead.
- `claude`, with `-p` or without, unless it names a non-Fable model outright (`--model opus`). A tool call has no
  terminal, so every run from one is headless, and a headless run on Fable bills usage credits without asking.
  `--model $VAR` is refused because the guard cannot read it.
- A shell command naming Claude's login file (`.credentials.json`), its conversation history or `~/.claude.json`. The
  machine's Read deny covers only the Read tool.
- A model's write into a board's request folder (`.claude/session-roles/dashboard/requests/`): by a file tool, or by
  any shell line naming it except one plain read, optionally piped into filters. The same goes for Sinter's Pi budget
  file (`models.json` in Sinter's Pi state folder) and for `sessions.py pi models budget` or `apply`. Only you raise a
  paid spending cap: the board's Set cap types the command into a terminal and you press Enter, or you run it in your
  own terminal.

In every project it also watches subagents:

- When a subagent reports, the guard stops any background command that agent left running.
- It caps each subagent's context (option `agentContextCap`; a brief's `Context cap: Nk` line overrides it). Past the
  warning share (`WARN_FRACTION` in `guard/hooks/cap.ts`) the agent is told its context; at the cap its tool calls are
  refused and it reports.
- After each Agent call of the main conversation, it tells the controller which agent worktrees
  (`.claude/worktrees/agent-*`) have nothing unmerged, are removable, or have been kept a day or grown too many, with
  the command that removes the merged ones (`sessions.py worktrees --clean [NAME]`). Agent worktrees left behind can
  fill a disk.

### coordinator

The coordinator mod is the coordinator session's heartbeat. On a regular beat, as plain code with no model call, it
reads the board, raises a desktop notification when a session needs you, wakes the coordinator only when something
needs it, and writes the session board page.

It also guards Fable spend. Once the week's Fable use passes the share in `SINTER_FABLE_SHARE`, each Fable step and
agent runs on Opus until the week resets; the session is told once and the board marks it. At a share of 100, a
session someone is watching keeps Fable, and Claude Code asks before it spends extra usage. Key sessions keep their
own model in their main loop; `sessions.py key` shows or changes which sessions are key. Your own terminal can always
change that flag. A session can change it only in an autonomous project: the coordinator for another session, a lead
for the coordinator. The board notes when use is ahead of an even pace, and that note changes nothing.

Without this mod the main loop keeps the session's own model. On a plan with no Fable window, the Fable share has no
effect.

### screen-share

Screen-share mode, for every project, off by default. `/screen-share` (or `on`, `off`) hides personal and secret text
in what Claude Code draws, in every session on the computer; the model still reads everything. See "Screen share"
below.

### sinter-extension

One VS Code extension, `sinter.sinter`. It includes seven colour themes, the session board in the secondary side bar
and a local Windows workspace with native agent terminals. The board can also run on a remote extension host.
The fonts go where VS Code runs.

The board is one page, `<project>/.claude/session-roles/dashboard/index.html` (in a workspace, the folder's), written
by the coordinator. VS Code shows it in Sinter's side bar. Elsewhere (a terminal, the desktop app's Code tab) open it
in a browser. Claude Code on the web has none. That page is the board; Sinter has no other board page.
To move the board or the chats list, or open the board in an editor tab, see "Where Sinter sits" in
`sinter-extension/README.md`.

## Working in a local Windows project

### VS Code

1. Open one trusted local project folder. After an update, save your work and finish commands before
   using **Developer: Reload Window**. If the **Sinter** icon is hidden, right-click the Activity Bar
   and tick **Sinter**. For a project without handoffs, open your tool’s own session list.
2. If you have a handoff, choose **Continue a role** under **Chats and roles** or press **Ctrl+Shift+P**
   and run **Sinter: Continue a Role**. Select the role and check the note. Under **Local jobs**, use
   **Refresh** and follow a job number to the latest record. Select **Handoffs** to return.
3. Check that the previous writer has paused. Choose **Copy prompt**, then **Claude sessions** when
   available, or open your chat tool’s own panel. Check the project before pasting into the original chat
   or a fresh one. The button opens Claude Code’s own view. Sinter sends nothing to it.
4. Choose **Open Workspace** or run **Sinter: Open Workspace** for the project overview. In the sidebar,
   **Owners with work** shows local records with activity. **Other records** includes the rest.
   A record alone cannot tell you whether a chat is running. Keep **Board** in the secondary side bar for
   the coordinator’s saved page.
5. For the command line, choose **Start a chat in a terminal** for Pi, Claude Code, Codex or Antigravity.
   **Continue a past chat in a terminal…** opens the picker for Pi, Claude Code or Codex. Check the folder because they may
   list chats from other projects. **Open in this window** lists terminals created here. Select one to
   focus its tab, or use its menu to label or close it. Closing a terminal preserves roles and jobs.

Choose **Sinter: New Project** in an empty window or a trusted local folder. You can also select
**New project** in the workspace. Pick a template and a Coordinator preference. Select an existing
parent outside the current project and Git. Check the new folder name and choose **Read Starter Note**
to see the handoff before you decide. **Create Project** writes one file in a fresh folder.
**Open in New Window** is a separate choice. Start one Coordinator chat there with the suggested
opening message. Security, Backup and Tests can stay on the plan until needed. See
[Project templates](../skills/new-project/skill/project-templates.md) for the timetable and checks.

**Theme Studio** in the workspace, or **Sinter: Open Theme Studio**, keeps a palette for this project.
Choose **Use for project** on a built-in, **Make a copy** to start from it, or **Blank canvas**.
Give the copy a distinct name and edit the colour swatches. Preview the board, roadmap and workspace.
The readability check shows which pairs need attention before you can choose **Save and use**.
**Follow editor** returns to the editor's colours and keeps the copies. Up to 32 copies fit per project.
**Delete copy** asks before removing one. The seven shipped themes and editor settings stay intact.

Click the mark by the project name to choose a still PNG or JPEG up to 4 MiB, 8192 pixels per side
and 16 megapixels. VS Code keeps a square 192-pixel copy in local workspace storage. **Use generated icon**
restores the emblem. Changing a project image is independent of choosing a theme.

When the project holds its board and roadmap, the extension shares the base and page colours through
the pages' generated `theme.js`. Names, images and the collection stay in local storage. A browser can
pick another built-in or return to **Custom**. Reload the roadmap after a change. An older copy of a
page gains the control when its owner next refreshes the page files.

To share a palette, choose **Export** on a copy and save the JSON in a plain local folder. A teammate
can paste it into **Import**, review the colours and save another copy. For a team distribution, run
these from the Sinter clone on Windows or a supported local Linux filesystem. The first command checks
the palette and shows the outputs. The second creates a new folder. Use your own absolute paths.

```powershell
python scripts/sinter_theme.py C:\Themes\Harbor.json --out C:\Themes\Harbor
python scripts/sinter_theme.py C:\Themes\Harbor.json --out C:\Themes\Harbor --apply
```

`theme.sinter.json` is the original palette. `theme.vsix` contributes just a VS Code colour theme.
`theme.zed.json` goes in [Zed's themes directory](https://zed.dev/docs/themes) if you choose to install it.
The exporter leaves editor installation, team deployment and theme selection to you.

To export every built-in colour scheme for Zed in one file, choose a new directory in a trusted local
folder. The first command checks the themes and shows the plan. The second creates the directory.

```
python -I -B -S scripts/sinter_theme.py --zed-builtins --out C:\Themes\Sinter
python -I -B -S scripts/sinter_theme.py --zed-builtins --out C:\Themes\Sinter --apply
```

Copy `sinter.zed.json` into [Zed’s themes directory](https://zed.dev/docs/themes) under your user
profile. Restart Zed, open the theme selector and search for **Sinter**. On Windows you can press
**Ctrl+K** then **Ctrl+T**.

**Images** opens one or two PNG or JPEG images from this project. **Connections** shows CLI detection,
native setup instructions and a local list for GitHub, Google Drive and custom MCP. Click **Scope & steps** to see
the route and open an official guide. **Add to list** saves a preference for this project on this machine.
It does not sign in, grant permissions, contact the provider or give a worker access. Refresh after changing
the list from another window.

**Machine** takes a local reading when opened. Use **Refresh** for another. Choose CPU or available physical
memory and use the arrow keys to compare readings. The panel keeps up to 60 samples in memory until you close
it. **Watch 10 min** checks about every 15 seconds while the panel stays visible. Stop early with **Stop
watching** or switch to a different tab. The chart shows readings in sequence, so the time between columns
can vary. No service, network connection or process inventory is needed. It never starts or ends a chat.

**Check hardware** takes a separate snapshot. On Windows it checks physical RAM, available commit,
the system volume and graphics adapters that Windows reports as present. Available commit is how much more
memory Windows can promise this process. It can exceed free physical RAM. GPU sizes are per adapter.
An unknown reading stays unknown. A dedicated memory estimate uses one GPU, preferring NVIDIA.
These figures cannot tell you whether a particular model will run. Check again to update the snapshot.

For the same one-time report from the Sinter folder run `python -B sinter.py hardware`. Add `--json`
for the values in MiB. The installed sessions skill includes the same reader. Run
`python -I -B -S "<sessions skill>/hardware/sinter_capacity_report.py"` to use that copy.
On Linux the reader checks physical memory only. Other systems currently report unknown readings.
The report needs no account or model. It saves no readings and starts no background collection.

### Zed and terminals

For a local Windows Git project run the following from its root with the path to your trusted Sinter clone.
The first command prints a plan. Add `--link-live` to each command only if the project already has a Sinter
job database that you want to view. Use `--upgrade` for plan and apply when replacing unchanged generated tasks.

```powershell
python -I -B -S "<sinter>/scripts/sinter_workspace.py"
python -I -B -S "<sinter>/scripts/sinter_workspace.py" --apply
python -I -B -S "<sinter>/scripts/sinter_workspace.py" --verify
```

The installer keeps its runtime and previous generated tasks under the local Windows profile. Keep the
machine-specific `.zed/tasks.json` out of Git. It refuses to replace custom tasks. A moved folder, altered
installation or replaced linked database requires another review.

In [Zed tasks](https://zed.dev/docs/tasks) use **task: spawn** and pick **Sinter: Workspace**. Press
**S** for the saved board, **J** for jobs, **A** for requests, **C** for connections, **M** for Machine or **Q** to return.
Press **N** for a new project. Pick a template and a Coordinator preference, enter a short code name,
then the absolute parent folder. Press Enter at an empty prompt to cancel. To confirm, type the exact
phrase shown. The new folder contains only the starter note. Start its first chat separately.
Machine shows the last six readings. Press **R** to refresh or **W** to watch for up to ten minutes
in an interactive Windows terminal. A reading appears about every 15 seconds. Press any key to stop watching.
**H** shows up to 60 readings. **C** inside Machine checks hardware once. **Q** clears the readings
and returns to the workspace.
In Connections, use **G**, **D** or **M** to choose a service. Use **1**–**4** to read the steps and **T1**–**T4**
to change the setup list. Use the same runtime in an ordinary terminal from the project root with
`python -I -B -S "<workspace runtime path printed above>" menu`.

### Reading the board

**Saved board** shows the coordinator's last publication, including its age. With a verified local database
link, the workspace also shows **Local jobs**. The local view reads a consistent snapshot on refresh. It shows
owner records, open jobs and request references, omitting commands, answers and job bodies. An owner record
does not establish that a chat is running. Use the source switch to inspect the saved board. If a write is in
progress the workspace can temporarily fall back to that board with a warning. Refresh to retry.

These local controls require native Windows and a supported installation. For the workspace, the VS Code
adapter tries the per-user python.org installer folder first, then the all-users one, then the Python install
manager, and takes the newest usable Python in the first place that has one. The kit's general
Python requirement is in [Install](../README.md#install). Tool discovery finds Claude Code at its native install,
or its npm package when there is no native install. It also finds Antigravity CLI and the Windows npm
installations of Pi and Codex with system Node.
**Sinter: Check tools** in Zed reports which it found. Remote, multi-root and untrusted
windows do not offer these local launch controls. A VS Code terminal tab uses the native CLI. Desktop-only
features and account entitlements remain with their respective apps.

## Needs

- Claude Code 2.1.296 or later, the version the mods were first built on.
- Python 3 and the /sessions skill (`sinter.py install` puts it in place).
- Notifications: built in on Windows and macOS; `notify-send` on Linux.
- The side bar: the VS Code version `sinter-extension/package.json` names under `engines`, or later.

## Install on a computer

1. The mods come with Sinter. Follow "Install" in `../README.md`. Claude Code reads the mods
   from that folder every time, so keep it.
2. Those steps run the commands below for the mods, with `python3` in place of `python` on macOS and Linux.
   `"<sinter>"` stands for the folder that holds `sinter.py`, wherever it is; keep the quotes.

```
claude plugin marketplace add "<sinter>/mods"
claude plugin install guard@sinter-mods --scope user
claude plugin install coordinator@sinter-mods --scope user --config "heavyPrograms=<programs>"
claude plugin install screen-share@sinter-mods --scope user
python "<sinter>/mods/sinter-extension/install.py"
```

3. Reload each VS Code window, and run `/reload-plugins` in sessions already running.

With no heavy programs to name, leave out `--config`: an empty value is refused, and with none set the coordinator's
defaults hold. For a machine with no `claude` command, or a policy that blocks the marketplaces, see `../INSTALL.md`
step 5.

Installing the guard says `1 userConfig option not yet set`. That option is its context cap, and there is nothing to do:
unset, the cap is `agentContextCap`'s default in `guard/.claude-plugin/plugin.json`. To change it, run
`/plugin configure guard@sinter-mods`.

For VS Code on one machine and Claude Code on another (Remote-SSH; Windows, Linux or macOS on either side), install on
the remote host first: everything there, with the last line run as `--part board` in a VS Code terminal connected to
the host (its `code` installs there). Then, on the machine running VS Code, run
`python "<sinter>/mods/sinter-extension/install.py"` for the extension and the fonts. A machine used both ways takes
both in one go, with no `--part`.

Each mod installs once per computer and acts in every project /sessions has set up there. A project needs nothing of
its own.

## Options

Defaults live in each mod's `.claude-plugin/plugin.json`.

coordinator, `heavyPrograms`: process names, comma-separated, without `.exe`; a trailing `*` matches any name it
starts (`blender, Resolve, obs64`). While one runs (a render, an edit, anything full screen), notifications wait and
then come as one, and `sessions.py busy` says busy, so sessions hold costly work. Set it at install (`--config`), or
change it later in `/config`.

coordinator, `subagentDays` and `conversationDays`: once a day, from any session in a /sessions project,
`sessions.py tidy` deletes subagent transcripts last written more than `subagentDays` ago (they are never reopened,
and are mostly screenshots) and sets Claude Code's `cleanupPeriodDays` to `conversationDays`. Change either in
`/config`; a change applies at once.

guard, `agentContextCap`, in thousands of tokens (0 turns it off): each subagent's context cap. The guard reads the
context from each model step's usage. Past the warning share, the agent's next tool result tells it its context; at
the cap every tool call is refused with "report now". A brief or a resume prompt sets its own cap with a line
`Context cap: Nk`. The cap never applies to the main conversation, a fork, or the engine's own forks (memory,
compaction).

## Screen share

Type `/screen-share on` before you share your screen and `/screen-share off` afterwards. `/screen-share` on its own
switches it. The command takes effect at once, even while Claude is working, and applies to every session on the
computer: the others follow within seconds and show `screen share on` under the prompt. It never turns itself off.

Rows are hidden as they are drawn, so turn it on before the content appears. A plain terminal keeps what it already
printed above the prompt, so clear it or open a new one after turning screen share on.

Each hidden piece is replaced by a label:

- keys and tokens: `[secret]` (for a `password=`-style setting the key stays and the value is hidden)
- emails: `[email]`
- the home folder's user name, in paths, in `~/.claude/projects` folder names and as a word anywhere: `[user]`
- names: `[name]`
- card numbers: `[card]`
- IP addresses: `[ip]`
- amounts of money: `[amount]`
- phone numbers: `[phone]`

Some harmless text gets hidden too: a shell `$10` reads as an amount, a four-part version such as `is 1.2.3.4` as an
IP address, and a zero-padded id as a phone number. After a password, secret or token name, a value of any length
hides when it is quoted, follows `=` with no space, or follows a flag (`--token x`), so `password: "none"` hides too.
In prose (`secret: none`) a value shorter than 8 characters stays.

Names come from your git `user.name` and `user.email`, both the global ones and a project's own when it sets others,
plus the words in the option `screenShareWords`: names, companies or hosts, comma-separated, matched as whole words in
any case. Set it with `/plugin configure screen-share@sinter-mods`.

It covers your prompts, Claude's replies, command output (`/status` shows your account), question dialogs, the notices
under the logo and the spinner's words. While it is on, tool rows are drawn short: the tool, one line of its input and
the first lines of its result (`MAX_LINES` in `screen-share/hooks/rows.ts`). A folded group shows only counts by tool
(`Read 3 · Grep 2`), and ctrl+o shows no more. A row it cannot draw shows `[hidden]`.

The coordinator mod follows the same switch. While screen share is on, its notifications wait and come as one after
you turn it off, its line under the prompt (your job and what comes next) is gone, and the session pane shows only
`Screen share on: details hidden`. The line and the pane follow a change within seconds.

It cannot hide:

- the prompt box while you type
- a `!` command and its output, or a slash command's arguments and output no command owns: these rows give a mod no
  way in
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

The coordinator writes the page to `<project>/.claude/session-roles/dashboard/index.html`; open that file in a browser
for the full page. The side bar shows the same page for the first workspace folder that has one, or for the project a
workspace folder sits inside. The setting `claudeBoard.dashboardFolder` names another; a repository beside the project
can set it in its own workspace settings.

Click a session to go to its tab in VS Code. For a session in a space whose tab is in another window, VS Code brings
forward the window on the space's first folder, or opens one, and that window shows the tab or reopens the session. A
space folder with its own board inside hides the project's board from a window on that folder, so Open on such a
session times out. The search for a board never goes as high as your home folder.

In the side bar the header's gauges are controls: the day's limit and total (`−` `+`, or `set` when there is no
total). The System fold holds the daily usage budget (`5 d` `7 d` `off`: a fifth or a seventh of the seven-day window
a day, or none). Each click writes a request beside the page; the coordinator mod applies it within seconds
(`sessions.py requests`), and the side bar says `pending` until it has. Once today's share is spent, the coordinator mod
tells you and the coordinator once. It is a warning only: the day runs on, and usage never pauses it. Every session's
mod saves its usage reading for this in the project's sessions database (`sessions.py usage`).

With more than one Claude account, a switch to an account the board does not track shows a row offering to track it
(with its plan), to mark it as a tracked account whose weekly reset moved, `not now` or `never`; the coordinator asks
too. Nothing is tracked without that step. With two or more tracked, the Week line paces all of them weighted by size,
one row each below it, and today's share counts each. `sessions.py account` lists them and changes a plan, size or
name.

Every session's mod also reports the workflow skills, plan scripts and gate commands its main loop runs
(`sessions.py job --event-file`, through `.claude/session-roles/events/`). They move the session's current job through
its stages. `sessions.py gates` holds the project's gate patterns.

Every session's record, the coordinator's included, is in `.claude/session-roles/sessions.db`. The mod redraws the
board within half a minute of a write to it, and backs it up once a day to `session-roles/backup/`. A click on the
page or a message to the coordinator redraws it within seconds.

Each session row has `term`: a terminal of its own, named `<name> [<short id>]`, opened in the project folder (bold
while open). A command a session asks you to run (`sessions.py ask`, when its sandbox refused it) shows under Needs
you. Click it and the side bar brings that session's tab forward and types the command into its terminal without
running it. Read it, then press Enter. A command that changed since the page drew it is not typed.

A closed session under Not running has `reopen`: the side bar opens its conversation in a Claude tab, but only after
`sessions.py state` says it runs nowhere at that moment, since opening a running one would start a second copy.

After a window reload the Claude tabs come back, but each session loads only once its tab is shown. `open all`, in the
System fold, shows every session tab in this window in turn, a second apart, and ends on the tab you were on. Sessions
with no tab in this window are left alone.

Each session also has a pane beside its chat in VS Code: its tasks, what it is doing, and an `Open terminal` button (or
`t`) that opens its terminal as `term` does. It opens by itself once per conversation; `/session-pane` opens it again.

## The look

The extension brings Sinter, a colour theme in the board's palette, and the installer puts JetBrains Mono (SIL Open
Font License 1.1, `sinter-extension/fonts/OFL.txt`) in your user font folder. The Sinter pages use JetBrains Mono. Other themes use bundled
Inter for body text (same licence, `sinter-extension/fonts/Inter-OFL.txt`) and JetBrains Mono for figures and handles.

VS Code supplies its colours to Claude chat. Sinter, Sinter Light and Sinter Dark keep the steel-blue accent.
Sinter Light and Sinter Dark use VS Code's standard chat font. Four more themes keep your chat font.
Sinter Orbit pairs ivory rows with cobalt selections and rounded rails. Sinter SW pairs dark panels with
amber selections, blue completion marks and short striped rails. Sinter Light Side uses a sunset and amber
controls. Sinter Dark Side uses an eclipse and red controls. Both Side themes use dark panels.
For a bright editor, choose **Sinter Light** or **Sinter Orbit**.

Press **Ctrl+K** then **Ctrl+T** and search for **Sinter** to change the editor. **Theme Studio** can
override this for Sinter in one project. A browser choice on the board or roadmap stands until the
project’s theme changes. Status words still tell you what needs a reply and what is stale.

The first time the extension runs on a machine, it sets the look in VS Code's user settings there (`LOOK` in
`sinter-extension/look.ts`): the theme, and the two `chat.*` font settings, since the Claude chat reads its fonts only
from those and not from `editor.fontFamily`. It does this once, and only where you have chosen neither a theme nor a
chat font; otherwise pick Sinter in Preferences: Color Theme. Restart VS Code after a first font install.

In a remote window the extension runs on the remote host when it is installed there, else on the machine whose window
you look at (the theme only). Read from VS Code's source and not yet tried in a remote window: the theme is offered
either way, and the colour theme is written to the user settings of the machine whose window you look at, unless the
remote host's own `settings.json` already sets one (then there).

Dim text stays readable on a poor screen: `sinter-extension/test/contrast.test.js` holds every text and icon colour to
a contrast floor against the ground it sits on, and `sinter-extension/test/tokens.test.js` does the same for the two
pages (a disabled control is the one exception). Edit colours in `build/palette.json`. To add an ordinary variant, append
a lowercase key to `themes` with its button `label` and `kind` (light or dark). Set each role's colour, the
`type.body` stack, `type.bold` weight and any per-theme page and design-system values. The editor label
adds “Sinter ” to the button label. Leave `styled` unset for the standard layout. Orbit, SW, Light Side
and Dark Side use `styled: true` and share `build/skins/{dashboard,roadmap}.css` with refinements
under their own key. The generator checks the two bundled panoramas by digest before embedding them
in the page styles. The roadmap tests require each exact image once, inside its own theme,
and the four local font paths. They reject all other resource links. Theme copies contain colours only.

Raise `design-system.version` when the generated design tokens or fonts change. From `mods/`, run
`python build/make_themes.py`, then `node build/build.mts`. The generator writes the package themes,
page and waiting colours, scoped styles, switch choices and design tokens. Run both commands again with
`--check` and run the extension tests before shipping.

## Updating

A machine with an older install runs `python sinter.py migrate` (plan, then `--apply`) before reinstalling the mods:
see "A machine with an older install" in `../INSTALL.md`. An install from before the coordinator's `heavyPrograms`
option was renamed has it under `games`: rename the key under `pluginConfigs` in `~/.claude/settings.json`.

A marketplace added from a folder is read from the folder itself: replace or edit the folder, then run
`/reload-plugins`. For the extension, run `python sinter-extension/install.py` again; for /sessions, its `install.py`.

Third-party copies, for maintainers: a machine whose policy blocks marketplaces takes the plugins' skills as copies in
`third-party/` (`../INSTALL.md` step 5). Refresh them where the plugins are installed with `sinter.py copy-plugins`,
then commit `third-party/`. `sinter.py packs` says whether every copy in `third-party/` (the plugin copies and the
GitHub ones: mattpocock, cloudflare, humanizer) still matches its source's current text. Install reminds you when that
check is a week old or found one behind.

## Building

The extension (`sinter-extension/*.ts`, the look in `look.ts`) and the board page (`coordinator/dashboard/*.ts`) are
TypeScript. The `.js` beside each is generated and committed, so installing needs no build tools. The board page's
parts become one `app.js`, joined in the order its `tsconfig.json` lists them.

After editing any of those `.ts` files, or `coordinator/hooks/board.ts` (their shared types), run the build from the
Sinter folder before committing:

```
ELECTRON_RUN_AS_NODE=1 "<VS Code>/Code.exe" mods/build/build.mts
```

On Linux, VS Code's binary is `/usr/share/code/code`. With a recent Node (the minimum is in the header of
`build/build.mts`), `node mods/build/build.mts` works too.
The build type-checks with a pinned TypeScript, fetched once into `~/.cache/sinter-build/` (never into this folder),
and writes nothing unless every check passes; `--check` only checks.

## Tests

- `claude plugin test .` in `guard/`, `coordinator/` and `screen-share/`.
  One test file alone: `python mods/tools/modtest.py mods/coordinator register-tick` (from the repository's root).
  Files run side by side, a file's own tests one after another: keep a slow group of tests in its own file.
- The page, side bar and look: `node --test` on the files in `sinter-extension/test/` (with no Node installed, use
  VS Code's own: `ELECTRON_RUN_AS_NODE=1 <VS Code>/Code --test <files>`).
- The extension's installer: `python -m pytest sinter-extension/test/test_install.py`.
- The build: `--test build/lib.test.mts`, run the same way. `tests/test_built.py` in the Sinter root fails when a
  generated `.js` is stale or was edited by hand.
