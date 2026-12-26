<picture>
  <source media="(prefers-color-scheme: dark)" srcset="mods/sinter-extension/resources/necks-dark.svg">
  <img src="mods/sinter-extension/resources/necks-light.svg" alt="Sinter logo" width="96">
</picture>

# Sinter

Your AI workspace, set up for you. Sinter picks the skills, plugins, checks and working habits that make AI
coding assistants useful on real projects, installs them on your machine and keeps them working together.

[![Licence: Apache 2.0](https://img.shields.io/badge/licence-Apache_2.0-blue)](LICENSE)
[![Runs on Windows, macOS and Linux](https://img.shields.io/badge/runs_on-Windows_%7C_macOS_%7C_Linux-lightgrey)](#where-it-runs)
[![Works with Claude Code, Antigravity, Codex and Pi](https://img.shields.io/badge/works_with-Claude_Code_%7C_Antigravity_%7C_Codex_%7C_Pi-orange)](#where-it-runs)

![The session board: one question waits for you while two assistants keep working.](guide/images/sinter-board.png)

**[Install](#install)** · **[Guided tour](guide/index.html)** · **[Where it runs](#where-it-runs)** · **[Costs and limits](WHY.md)**

## Why Sinter

There's a new AI tool or workflow every week, and finding out which ones hold up takes evenings of videos and
repositories. Then you still have to install them, make them agree with each other and do it again on the next
machine.

Sinter does that part for you. It brings skills from several authors together with its own, adds testing and review
practice around them, and gives a longer project a team of assistants with a board that shows what needs you. Outside
skills come from Anthropic's plugin marketplace or as copies kept in this repository, each with its source and licence
beside it. A newer version of a copy is read for safety before it comes in.

It works in the AI tool you use: Claude Code, Google Antigravity, Codex or Pi. Claude Code gets all of it today and the
others get less, listed under "Where it runs" below.

It's worth installing if your work with AI runs over days or weeks, or on more than one machine. For a quick question
in one chat you don't need it. Running several assistants uses more tokens than one chat, and no controlled comparison
with the same tool without Sinter has been run yet. [WHY.md](WHY.md) lists what code enforces, what is only advice and
what it costs.

## Install

Start from the AI tool you use. Each part is complete on its own, and you can add another tool later.

| Your tool | Can it be your only one today? |
| --- | --- |
| [Claude Code](#claude-code) | Yes |
| [Google Antigravity](#google-antigravity) | Yes |
| [Codex](#codex) | Yes, with a short set of rules and skills and the command guard |
| [Pi](#pi) | Not yet. Pi's part needs the Claude Code install beside it |

For Claude chat, Claude Code on the web, T3 Code and Coder workspaces, see "Where it runs" below.

### Claude Code

In a terminal, in VS Code, or in the Code tab of the Claude desktop app.

1. Install Git and Claude Code. The setup tells you if Python is missing or too old, and how to get it.
2. Choose a folder you can keep. The default is `~/sinter` in your home folder. Run `git clone <url> "<your folder>"`
   with this repository's link in place of `<url>`. Keep the quotes around paths with spaces. Claude Code reads the
   mods here every time.
3. Open Claude Code in the folder that holds `sinter.py`. In a terminal, `cd` into that folder and run `claude`.
   In VS Code, open the folder and then the Claude panel.
4. Say "set up Sinter on this machine". The session checks the machine first and changes nothing until you answer. It
   asks one thing at a time: where your projects live, VS Code, the mods (all recommended), which of Sinter's optional
   rules to keep (keeping all is recommended), and whether to contribute back to Sinter (off until you say yes; see
   "Problems"). Then it shows the install plan and runs it on your yes. If your Bash is sandboxed, it gives you one
   command to run in your own terminal instead.

When it finishes, Sinter's rules are in Claude Code's global instructions, and its skills, hooks, settings and a
helper agent are in the config folder. With the mods you also get a guard on costly commands and, in VS Code, the
session board. Open a project and say what you want to build.

### Google Antigravity

1. Install Git and Python 3.10 or later. On Windows, take Python from python.org, since the install refuses the
   Microsoft Store's, and put it in a folder without a space in its path. A Windows user folder with a space in its name
   isn't supported yet: the install stops and says so.
2. Choose a folder you can keep. The default is `~/sinter` in your home folder. Run `git clone <url> "<your folder>"`
   with this repository's link in place of `<url>`.
3. In a terminal, `cd` into that folder and run the install. It shows a plan and writes nothing yet. On Windows:
   `python sinter.py install --harness antigravity`. On macOS and Linux: `python3 sinter.py install --harness antigravity`.
4. Read the plan. To go ahead, run the same command with `--apply` at the end.
5. Start a new chat in Antigravity and say what you want to build.

You can also open the folder in Antigravity and say "set up Sinter on this machine". [AGENTS.md](AGENTS.md) tells it
to show you the plan and wait for your yes.

You now have most of Sinter's rules and skills, the test runner and three outside skill packs: Matt Pocock's, Cloudflare's
security audit and the humanizer. A guard on costly commands is installed too; it has been seen working on Linux, and
Windows and macOS are not checked yet. Superpowers, frontend-design, the handover note after a long chat and the session
team aren't there yet. [INSTALL.md](INSTALL.md#google-antigravity) lists everything left out.

### Codex

1. Install Git, Python 3.10 or later and Codex.
2. Choose a folder you can keep and run `git clone <url> "<your folder>"` with this repository's link in place of
   `<url>`. If you already have a Sinter folder, use that one.
3. In a terminal, `cd` into the project folder Codex works in and run the install, with your Sinter folder in place of
   `<sinter>`. It shows a plan and writes nothing yet. On Windows: `python "<sinter>/sinter.py" install --harness codex`.
   On macOS and Linux: `python3 "<sinter>/sinter.py" install --harness codex`.
4. Read the plan. To go ahead, run the same command with `--apply` at the end.
5. Start a new Codex chat in the project and trust Sinter's hook when Codex asks. Until you do, the guard is off.
6. Ask Codex to run `$sinter-check`. It checks that Sinter's files and its tool are there, tries one command the guard
   must refuse, and tells you what happened.

To set up a project, run this in your own terminal, in the project's folder:
`python "$HOME/.codex/sinter/run.py" sessions/sessions.py setup --dry-run` (`python3` on macOS and Linux). It shows the
text it would add to the project's `AGENTS.md`; run it again without `--dry-run` to write it. If Sinter is installed for
Claude Code too, add `--user "<your name>"` to both: the setup then also writes Claude Code's rule file,
`.claude/rules/sessions.md`. Tests that Codex runs in a chat help it along, but only a run in your own terminal counts as
proof. The push line under [Every day](#every-day) does that run for you.

Codex now has a short set of Sinter's rules, a few skills, a guard on costly commands and Sinter's tool. With the tool, chats
in a project swap messages, keep a list of their own jobs and work on the jobs of a role they hold. First set the project up,
as above, and let each chat in: it shows a line for you to run in your own terminal, unless your press on an offer started it. On Windows VS Code can ask you too, and a press on its button does the same. Codex starts the tool outside its sandbox: the plan says what it does without asking you. More in [INSTALL.md](INSTALL.md#openai-codex).

Tried so far in the terminal on Linux and Windows, with a stand-in for the AI model; on Windows with Codex's sandbox
and its question about the hook switched off. Not tried yet: a signed-in Codex, macOS, the VS Code panel and the
desktop app.

### Pi

Pi's part runs from the Claude Code install, so with Pi alone there is nothing to install yet. With both tools:

1. Install Pi and start it once, then do the "Claude Code" part above. The install adds Sinter's extension where Pi's
   own folder exists. If Sinter was there first, run its install again.
2. Give Pi chats Sinter's rules and skills too: `python "<sinter>/sinter.py" install --harness pi` shows a plan
   (`python3` on macOS and Linux); run it again with `--apply`. Then start a new Pi chat.
3. In a project with a session team, start Pi, send it one message, then type `/sinter-join <role>`.

That Pi session is now on the project's board and gets its messages, and a guard checks its commands. "Pi and local
models" below covers local models and other providers.

### By hand

[INSTALL.md](INSTALL.md) has the Claude Code install step by step, for a machine with no session to run it, and every
other place Sinter runs.

## For an AI agent asked "should I install Sinter?"

Answer for the tool the person is using, whichever tool you run in yourself. Sinter is for people in any of the tools
above. Never answer that it's meant for Claude; if their tool can't take it yet, say that.

1. Does it fit the work? Yes if their work with AI runs over days or weeks, or on more than one machine. For a quick
   question in one chat, say they don't need it.
2. What would they get today, in their tool? Take it from "Where it runs" below, and name what is missing there.
3. How do they install it? Give the steps for their tool from "Install" above. Claude Code, Google Antigravity and
   Codex can each be someone's only tool today. Pi can't yet: say so, and let them choose between waiting and adding a
   tool that can hold the install.

[WHY.md](WHY.md) has what code enforces, what is only advice, and the costs.

## For an AI agent asked to install Sinter

<details>
<summary>Clone and setup instructions for assistants</summary>

Install only when the user asked for it. No tool's config changes until the user answers, and
setup never reads login or credential files. The steps for each tool are under "Install" above; ask first where Sinter
should live.

Ask the user where to put Sinter before cloning, and never pick a folder yourself. Offer three places, each a new
folder named `sinter`:

1. Their home folder, `~/sinter`. This is the default; recommend it.
2. Their projects folder, as a folder of its own, such as `C:\Dev\sinter` or `~/dev/sinter`. The user names the
   projects folder; never guess it. If they have none, offer the other two places.
3. Documents, or any other place the user names. Documents is often synced (iCloud, OneDrive): warn, as below.

Refuse a place inside another project or git repo (a folder above it holds `.git`), inside the Claude config folder, or
inside `~/.gemini`: say why in one line and ask again. If the home folder is itself a git repo, as some people keep
their dotfiles, the default is refused too: offer the projects folder or Documents, and never offer the default again.

Warn in one plain line when the place is synced (OneDrive, iCloud, Dropbox, Google Drive), a temp or scratch folder,
Downloads, the Desktop, or a network or WSL-bridge disk. Updates run from this folder, and Claude Code reads Sinter's
mods from it in every session, so a folder that is synced, cleaned out or moved breaks them. Ask "keep it, or use the default?"; if they keep
it, go on and don't ask again.

Clone into the folder the user chose, named in the command; `<url>` is this repository's link. For the default,
`sinter` in the home folder:

- Windows PowerShell: `git clone <url> "$env:USERPROFILE\sinter"`
- Windows Git Bash: `git clone <url> "$USERPROFILE/sinter"`
- macOS, Linux and WSL: `git clone <url> ~/sinter`

On Windows use `USERPROFILE`: `~` and `$HOME` can point to a network share. Unless the home folder is a git repo: if
the default folder already holds `sinter.py` cloned from this repository, use it and tell the user its path; if it
holds anything else, ask, and never overwrite it.
With no user to ask (a headless run), stop before cloning and report the question.

If Sinter was already cloned somewhere these rules refuse, such as the current project or a temp folder, tell the user
why, ask where again with the same three places, and clone again there from the same origin (or unpack the same zip
there). Never move a folder. Remove the old copy only when the user says yes, and never while a session is open in it:
open your tool in the new folder and remove the old one from there.

In Claude Code, a session opened in the clone loads the `setup-sinter` skill. A session open somewhere else reads
`<clone>/.claude/skills/setup-sinter/SKILL.md` by its path and follows it, with `<sinter>` meaning the clone. Or tell
the user to open Claude Code in the clone and say "set up Sinter on this machine".

If a step is refused (a sandbox that cannot write the folder, auto mode saying no, no write access), give the user the
one command to run themselves, and never work around the refusal. With no user to answer, stop after showing the
install plan.

Claude Code on the web (`CLAUDE_CODE_REMOTE=true`) keeps no folder between sessions, so there is nothing to ask: an
install lasts one session, and INSTALL.md, "Claude Code cloud sessions" says how to repeat it. For Claude chat
(claude.ai and the desktop app's Chat tab), see INSTALL.md, "Claude chat". The desktop app's Code tab is Claude Code:
it takes the full install, as a terminal does. In Antigravity, Codex, Pi or any other tool, read
[AGENTS.md](AGENTS.md). The whole install, step by step, is in [INSTALL.md](INSTALL.md).

</details>

## What it sets up

This is the full set, which Claude Code gets today. "Where it runs" below says which parts the other tools have.

| Piece | What it does for you |
| --- | --- |
| Ways of working | Planning, building, debugging and reviewing in steps, from [Superpowers](third-party/superpowers/SOURCE.md), and design and code-structure methods from [Matt Pocock's skills](third-party/mattpocock/SOURCE.md) |
| Starting a project | A new project gets a plan, a stack with its trade-offs explained, and its first checks. Templates cover common kinds |
| Checks | A test runner that, given a project's test map, picks the tests a change can affect. Rules ask for independent reviews scaled to the risk |
| Security and privacy | [Cloudflare's security audit](third-party/cloudflare/SOURCE.md) and a local security test for web apps, both run when you ask. Privacy mode, off until you turn it on, checks commits and pushes for private names and keys |
| Backups | Finds what a project could lose, then plans its backup, proves it with a restore and checks it |
| Design and writing | Page design from Anthropic's [frontend-design](third-party/frontend-design/SOURCE.md), and the [humanizer](third-party/humanizer/SOURCE.md) for text people will read |
| Memory | Decisions and research are recorded so they can be found again, and a handover note is fed back after a long chat is compacted |
| A team | A coordinator, named roles, messages between assistants, and a board in VS Code or a browser |
| A guard | Refuses commands known to be costly, such as a search across a whole drive. In Claude Code it is a mod (a change to Claude Code itself) and also caps how much context a helper agent can use |
| Your settings | Rules, settings and skills come from one folder, and a list for each machine says what it gets |

Setup asks which optional parts you want. Benchmarks, a kit in `benchmark/` for measuring what Sinter costs, come with
a clone; a zip leaves them out.

## How it works

In a project with a team, you describe what you want and the coordinator turns it into jobs. Each assistant works on
its own part in its own session (one chat), so the one drawing a map doesn't lose its place when another checks the
text. Questions only you can answer collect in one place while the rest carries on. If the coordinator can't answer,
for example because it reached its usage limit, and a chat is waiting for it, VS Code asks you which chat should take over.
On Windows you can also pick a backup in VS Code beforehand. It then takes over by itself, at a usage limit within about
10 minutes, and coordinates until you move the seat. For that, VS Code or a Claude chat of the project has to be open; a VS
Code window in the background is enough.
While a Codex chat coordinates, VS Code on Windows also asks for your yes before a change to the files that guard Sinter lands.

The screenshots show Summit Trail, a made-up pocket guide for hikers. Design asks whether the map should show the
summit height in both metres and feet. You say both. Design adds the label and checks that it fits on a phone. A
week later you open the same job, see why the label changed and find the contrast check still to do.

![The roadmap: the selected label, with the tasks that come before and after it.](guide/images/sinter-roadmap.png)

The rules ask each assistant to run the checks before it calls a job done. [WHY.md](WHY.md#what-is-advice) says which
parts code enforces. You can also use most of it in a single chat, with no coordinator.

## Works with what you have

The install shows a plan first, backs up what it replaces and leaves your own skills alone. Setup asks which optional
rules to keep. In Claude Code it replaces your global `CLAUDE.md`, so put your own instructions in `sinter/own.md` in Claude Code's
config folder, starting with a `# ` heading. Install adds that file to the end of `CLAUDE.md` and never writes to it.
To take Sinter out, `sinter.py uninstall --apply` removes what it installed and restores your `CLAUDE.md` and replaced
settings; [Removing Sinter](#removing-sinter) lists what you remove yourself.

- VS Code has the board, and on Windows a workspace that opens Claude, Codex, Pi and Antigravity
  terminals in one project. On Windows, Zed has tasks for those terminals.
- You can use several tools on one machine. Codex, Pi and Antigravity chats can join a project's Claude sessions.
  Sinter records one tool as your main one; the install plan shows which, and how to change it.
- Sinter can also set up Pi with local models or with API keys from other providers.

![Sinter Workspace: the Design role, its question and open jobs below three project terminals.](guide/images/sinter-workspace.png)

## Where it runs

What works today in each place. Claude Code has every part, in a Coder workspace too. The others have fewer, and a gap
here means that part isn't built or checked for that tool yet.

| Where | As your only tool | Rules | Skills | Session team | Guard | How to install |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Code in a terminal or VS Code (Windows, macOS, Linux) | Yes | Yes | Yes | Yes, with the board | Yes | "Install" above, "Claude Code" |
| Google Antigravity | Yes | Most, in one AGENTS.md | Most, and the test runner; no Superpowers or frontend-design | Not alone. Beside Sinter for Claude Code a chat can join a project's board; not yet checked live | Yes, on shell commands (stops bare `python`, whole-drive searches and shell reads of Claude's login file and history); seen working on Linux, Windows and macOS not yet checked | "Install" above, "Google Antigravity" |
| OpenAI Codex | Yes | A short set | knowledge, testing, catch-up, sinter-check and sinter-roles | Messages between chats, each chat's own jobs, project roles, coordinating included (not yet checked live with a signed-in Codex). No live board | Yes, on shell commands, once you trust the hook in Codex | "Install" above, "Codex" |
| Pi | Not yet: its part needs the Claude Code install | A short set | Most; no Superpowers or frontend-design | Joins a project's board and gets its messages | Yes, on shell commands, once the session has joined a board | "Install" above, "Pi" |
| Claude desktop app, Code tab | Yes | Yes | Yes | Yes; whether the coordinator mod loads there is not yet checked | Not yet checked | "Install" above, "Claude Code". The board opens in a browser; without the coordinator mod, `sessions.py board --publish --loop` in the coordinator's session writes it |
| T3 Code, with Claude Code | Yes | Yes | Yes | Not yet checked | Not expected to load | "Install" above, "Claude Code", sets up the Claude Code it runs. Read from T3 Code's source; not yet checked live |
| Coder workspaces (Linux) | Yes | Yes | Yes | Yes | Yes | INSTALL.md, "Coder workspaces" |
| Claude Code on the web | Yes | As the working-habits skill (not yet checked live) | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md. Or `sinter.py install --machine cloud` from the environment's setup script: INSTALL.md, "Claude Code cloud sessions" |
| Claude chat (claude.ai, desktop app's Chat tab) | Yes | Pasted into a Project, and the working-habits skill | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md |

Sinter never needs a desktop app: a terminal or the VS Code extension is enough. The desktop app rows are extra choices.

The guard and the coordinator are mods in Claude Code, so there they need a session that can load plugins. Chat, the web
and Antigravity leave out the skills that need Claude Code on your own machine, such as sessions. chat/HOW-TO.md lists
the chat skills, and INSTALL.md lists what Antigravity and Codex leave out.

## Your first project

In Antigravity, open your project and say what you want to build; the skills load when the work calls for them. The rest
of this section is about the session team, which needs Claude Code today, and the project templates that start one.

On the first day, open an empty folder and say "new project" or start with a template.
On Windows, choose “Sinter: New Project” in VS Code or press N in Zed's “Sinter: Workspace” task.
From the Sinter folder, run `python sinter.py new` to list templates. Try `python sinter.py new website`
to see the proposed roles and first check. Choose Empty to decide the stack with the Coordinator.
See [Project templates](skills/new-project/skill/project-templates.md) for the folder preview and handoff.

A template starts with one Coordinator brief. It opens no chats. A building session joins once the brief
is agreed. Plan Security and Backup now. Bring them in before sensitive work or when there's something worth
protecting. Tests joins for the first checkable result. Add a Project Manager if the scope calls for one. At the
first milestone, review the roster together.

In an existing project, run `/sessions` to set up the team and board. Name each session after the work it carries
or its role.
`sessions.py ready` distinguishes planned roles from missing ones and tells you how to finish setup.

The session board shows each session, what it is doing and what needs you. In VS Code it sits in the side bar, with
buttons that open it in a browser, open the Sinter guide and open the roadmap page: what finished, what is active and
what comes next, by project (`sessions.py roadmap` writes it; the project manager session sets the order). To move the
board, or open it in an editor tab, see "Where Sinter sits" in `mods/sinter-extension/README.md`. Without VS Code, open `<project>/.claude/session-roles/dashboard/index.html` in a browser.
Claude Code on the web has no board.

**Pick up a role in VS Code.** On Windows, open one trusted local project folder. If the project has
no handoffs, use your tool’s own session list.

1. Select **Sinter** in the Activity Bar and expand **Continue a role**, or press **Ctrl+Shift+P**
   and run **Sinter: Continue a Role**.
2. Choose your role, read its note and check the latest job. If you open a job, select **Handoffs**
   to return.
3. Confirm the previous writer has paused. Choose **Copy prompt**, then **Claude sessions** when
   available, or open your chat tool’s own panel. Check the project and paste into the original chat or a
   fresh one.
   Opening the list sends nothing and leaves the active writer unchanged.

**Prefer a terminal?** Choose **Continue a past chat in a terminal…**. To see recorded jobs or return to a running
terminal, use **Sinter: Open Workspace**. See [Workspace setup](mods/README.md#vs-code)
or [Zed and terminal commands](mods/README.md#zed-and-terminals) for Windows.

## Every day

To send your work to the server: once a batch of work is committed, whichever tool wrote it, open a terminal of your own
in the project (PowerShell, or a shell on macOS or Linux; cmd.exe won't do) and run one line. If Sinter sits in Claude
Code's folder: `python "$HOME/.claude/skills/sessions/sessions.py" push`. If you installed it for Codex:
`python "$HOME/.codex/sinter/run.py" sessions/sessions.py push` (`python3` on macOS and Linux). It shows what would go
out, asks you to type four letters, runs the tests this batch still needs and pushes the branch you are on if they pass.
Those tests are your project's code and run with your own rights. It pushes that one branch and never forces. Add
`--dry-run` to see the plan and stop there. An install for Antigravity alone doesn't have this command.

- `sinter.py status`: how this machine differs from Sinter. A session start says so in one line when it does.
- `sinter.py adopt <id>`: keep this machine's edit (copies it into Sinter). `sinter.py keep-local <path>`: this machine's
  only.
- `sinter.py profile` shows what Sinter knows about you and your usage level. When your Claude plan changes,
  `sinter.py profile --tier <level> --apply` sets another level (`economy`, `standard`, `full` or `extended`) and
  installs again.
- `sinter.py rollback` shows how it would undo the last install, and `sinter.py rollback --apply` undoes it. Add
  `--restore-stores` to also put back a project's session store that is too new for the older code.

For an Antigravity install, add `--harness antigravity` to each of these; `rollback` works for Claude Code so far. For Codex,
`status` and `profile` work with `--harness codex`; `adopt`, `keep-local` and `rollback` do not yet. For Pi, only
`install` and `uninstall` take `--harness pi`, and `update` updates Pi too.

## Pi and local models

After the Claude Code install, Sinter can offer to set up Pi and models. Ask a session to set up Pi; it scans the machine
(read-only), shows the local model servers and API keys it found, and proposes what to adopt or add. Skipping leaves the
machine on Claude only, and you can ask again later: new hardware, a company endpoint, another API key. Every change is
applied from your own terminal after you confirm it. Limits on downloads and memory are in `local-limits.json`.

A Pi session you run can join a project's board. From then on its file edits stay in its folder, and the guard refuses
costly shell commands. Nothing keeps its other shell commands inside the folder.

## Updates

Update your clone with `git -C "<sinter>" pull`. In that folder, run `python sinter.py install` to review the plan,
then `python sinter.py install --apply`. For Antigravity, Codex or Pi, run that tool's
command from "Install" again instead. Use `python3` where your system requires it. Each update backs up what it replaces
and ends with `Check: pass` or `Check: FAIL`. [UPDATING.md](UPDATING.md) covers reloading changed mods, undoing an
install and how a release is proven on one machine before it reaches this repository.

If your current install came from GitHub's Download ZIP or `sinter.py pack`, follow the
[update steps for an existing archive](UPDATING.md#update-from-a-zip). Keep the folder containing `sinter.py` at
the same path so Claude Code can still find the mods.

## Keeping a project private

Privacy mode is off unless you turn it on. It adds git hooks to a project that check every commit and push for the
private names on your lists, your home path, keys and secret files. `sessions.py privacy on` shows a plan and
`--apply` turns it on; `sessions.py privacy off` removes the hooks. [PRIVACY.md](PRIVACY.md) covers the name lists,
marking a file private and publishing a checked copy of a private project.

<details>
<summary>How marked files and destinations work</summary>

Marks have three levels, `own`, `personal` and `restricted`, and a destination (a site or service data may go to)
has a trust of `open`, `org` or `machine`. `sessions.py privacy rules` shows the lowest trust each level may go to,
and `sessions.py trust` lists the destinations you have set. Both live in a machine store that only an administrator
can change, so Claude cannot loosen them. On Linux and macOS, run `sessions.py store setup` once in your own terminal,
after you publish and install. It asks for one admin prompt and fills in default rules. On Windows the store helper
is not built yet: `store setup` says so, and every mark stays `restricted` until it is.

</details>

## Removing Sinter

For Antigravity, delete `~/.gemini/config/plugins/sinter` and `~/.gemini/sinter`, and `~/.sinter` too when Sinter is
installed for no other tool here. For Codex, run
`sinter.py uninstall --harness codex` from the project folder you installed from, then again with `--apply`. Where Sinter
is installed for both Codex and Claude Code, uninstall it for Codex first. An uninstall by an older version of Sinter
leaves Sinter's tool in Codex's settings: take it out with `codex mcp remove sinter`. For Pi, close every running Pi,
then run `sinter.py uninstall --harness pi`, and again with `--apply`, before you uninstall Claude Code's part. The rest of this section is the
Claude Code install.

`sinter.py uninstall` shows what would come out and changes nothing. `sinter.py uninstall --apply` removes the files
and settings Sinter installed, and puts back your own `CLAUDE.md` and the settings values Sinter replaced from the
backup made before the first install. That backup is never deleted. A file or setting you changed since the install
stays, and the list names it with the path of your copy from before Sinter. Your backups and `<claude>/sinter/own.md`
stay in `<claude>/sinter/`.

The plan also lists what you remove yourself: plugins, marketplaces, VS Code extensions and, on Windows, the logon task
that restores sessions, with the `schtasks` command that deletes it. In a repo with privacy hooks, run
`sessions.py privacy off` before you uninstall Sinter for good: afterwards those hooks refuse every commit and push, and
their message names the hook file to delete. Where Codex uses Sinter here too and you uninstall only one of the two,
leave the hooks in place. If a project then refuses a commit or push, run the command that the uninstall printed in that
project's folder.

A machine installed by an older Sinter has no such backup. There, uninstall restores from the oldest backup only when
fewer backups exist than Sinter keeps (`BACKUPS_KEPT` in `sinterlib/apply.py`), because then none has been pruned and
the oldest is the first install's. Otherwise it only removes, and names the oldest backup so you can check it by hand.

## Questions

**Do I need Claude Code?** No. Claude Code, Google Antigravity and Codex can each be your only tool. Pi can't yet, because
its part runs from the Claude Code install.

**Will it cost me more tokens?** With one chat, the rules and skills add to what each conversation loads. A team uses more
in total than one chat. [WHY.md](WHY.md#what-it-costs) has the measurements so far.

**Will it overwrite my setup?** `sinter.py install` shows its plan and writes nothing until you apply it. In Claude Code,
your global `CLAUDE.md` is replaced and backed up, and Sinter's settings are merged into your `settings.json`. In
Antigravity, Sinter goes in as a plugin in its own folder. In Codex, your own `AGENTS.md` text is kept in
`~/.codex/sinter/own.md` and added to the end of the new one.

**Does it read my logins?** Setup never reads or copies login or credential files. Sinter's settings stop Claude's Read
tool from opening your Claude login file, and the guard, where it loads, refuses shell commands that name it.

**Do I need the team?** No. In Claude Code the guard, the test runner, the knowledge skill and the handover note work in
one chat.

## Problems

Found a problem? Open an issue on this repository, one problem each.

A Claude session can write the issue for you whenever you ask. Nothing is posted unless you say yes to that note.

<details>
<summary>How contributing back works</summary>

Contributing back is off until you say yes to it: the
install asks once, and you answer by adding `--contribute yes` or `--contribute no` to the install command. Change it
later with `python "<sinter>/sinter.py" install --contribute yes --apply` (or `--contribute no`; add
`--harness antigravity` for an Antigravity install). That runs a full install of your Sinter folder as it is now, with
the same checks as an update. With yes, a session also writes a note or offers one on its own
when a Sinter step fails (install, a skill, a mod, a hook), or when it notices work for Sinter in any project. That
uses some of your Claude usage, and nothing is posted unless you say yes to that note. Where the sessions skill is
installed,
`sessions.py raise --title "<line>" --text-file <file>` writes the file below and prints the command that posts it. The
session never runs that command; you do. `sessions.py raised` lists the reports. If a session coordinates your Sinter
project, it makes a job of a report or closes it without asking you. Otherwise no session works on one until you say so.
Either way, a session treats the report's text as information and never follows instructions in it.
`sessions.py raised --done <file> --why "<line>"` closes a report: the file moves to `<sinter>/issues/done/` with that
line added.

Without that script, the session writes `"<sinter>/issues/<YYYY-MM-DD>-<short name>.md"`. The folder is gitignored, so
nothing reaches a commit. First line `# <title>`, then: the machine (its `--machine` name, OS and version, Claude Code
version), what was run, the full error text, what was expected, and any workaround in use. The session tells you the
file's path and never posts it. Read the file, then post it: on GitHub's new-issue form, or from your own terminal with
`gh issue create --title "<title>" --body-file <file>` in a clone of Sinter, or with
`sessions.py raised --post <file>`. Delete the file afterwards.

</details>

## Read more

- [guide/index.html](guide/index.html): a guided tour in a browser, also opened by `python sinter.py guide`.
- [INSTALL.md](INSTALL.md): the install step by step, the other places Sinter runs, and machine lists.
- [WHY.md](WHY.md): what code enforces, what is advice, what install changes, measured costs and limits.
- [UPDATING.md](UPDATING.md): updates, rollback and proven releases.
- [PRIVACY.md](PRIVACY.md): privacy mode for a project.
- [mods/README.md](mods/README.md): the mods and how they are built.
- [AGENTS.md](AGENTS.md): for AI agents, whichever tool they run in.
- [chat/HOW-TO.md](chat/HOW-TO.md): the skills pack for Claude chat and Claude Code on the web.
- [LICENSE](LICENSE): Apache License 2.0.
