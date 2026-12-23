<picture>
  <source media="(prefers-color-scheme: dark)" srcset="mods/sinter-extension/resources/necks-dark.svg">
  <img src="mods/sinter-extension/resources/necks-light.svg" alt="Sinter logo" width="96">
</picture>

# Sinter

Your AI workspace, set up for you. Sinter picks the skills, plugins, checks and working habits that make AI
coding assistants useful on real projects, installs them on your machine and keeps them working together.

[![Licence: Apache 2.0](https://img.shields.io/badge/licence-Apache_2.0-blue)](LICENSE)
[![Runs on Windows, macOS and Linux](https://img.shields.io/badge/runs_on-Windows_%7C_macOS_%7C_Linux-lightgrey)](#where-it-runs)
[![Built for Claude Code](https://img.shields.io/badge/built_for-Claude_Code-orange)](#where-it-runs)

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

It's worth installing if your work with AI runs over days or weeks, or on more than one machine. For a quick question
in one chat you don't need it. Running several assistants uses more tokens than one chat, and no controlled comparison
with plain Claude Code has been run yet. [WHY.md](WHY.md) lists what code enforces, what is only advice and what it
costs.

## Install

1. Install Git and Claude Code. The setup tells you if Python 3.10 or later is missing, and how to get it.
2. Choose a folder you can keep. The default is `~/sinter` in your home folder. An AI agent asks where first, following
   "For an AI agent asked to install Sinter" below. Run `git clone <url> "<your folder>"` with this repository's link
   in place of `<url>`. Keep the quotes around paths with spaces. Claude Code reads the mods here every time.
3. Open Claude Code in the folder that holds `sinter.py`. In a terminal, `cd` into that folder and run `claude`.
   In VS Code, open the folder and then the Claude panel.
4. Say "set up Sinter on this machine". The session checks the machine first and changes nothing until you answer. It
   asks one thing at a time: where your projects live, VS Code, the mods (all recommended), which of Sinter's optional
   rules to keep (keeping all is recommended), and whether to contribute back to Sinter (off until you say yes; see
   "Problems"). Then it shows the install plan and runs it on your yes. If your Bash is sandboxed, it gives you one
   command to run in your own terminal instead.

The same install step by step, for a machine with no session to run it or an AI session asked to follow it:
[INSTALL.md](INSTALL.md).

When it finishes, Sinter's rules are in Claude Code's global instructions, and its skills, hooks, settings and a
helper agent are in the config folder. With the mods you also get a guard on costly commands and, in VS Code, the
session board. Open a project and say what you want to build.

## For an AI agent asked to install Sinter

<details>
<summary>Clone and setup instructions for assistants</summary>

Install only when the user asked for it. Nothing in Claude Code's config changes until the user answers, and setup
never reads login or credential files.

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
Downloads, the Desktop, or a network or WSL-bridge disk. Claude Code reads Sinter's mods from this folder in every
session, so a folder that is synced, cleaned out or moved breaks them. Ask "keep it, or use the default?"; if they keep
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
open Claude Code in the new folder and remove the old one from there.

In Claude Code, a session opened in the clone loads the `setup-sinter` skill. A session open somewhere else reads
`<clone>/.claude/skills/setup-sinter/SKILL.md` by its path and follows it, with `<sinter>` meaning the clone. Or tell
the user to open Claude Code in the clone and say "set up Sinter on this machine".

If a step is refused (a sandbox that cannot write the folder, auto mode saying no, no write access), give the user the
one command to run themselves, and never work around the refusal. With no user to answer, stop after showing the
install plan.

Claude Code on the web (`CLAUDE_CODE_REMOTE=true`) keeps no folder between sessions, so there is nothing to ask: an
install lasts one session, and INSTALL.md, "Claude Code cloud sessions" says how to repeat it. For Claude chat
(claude.ai and the desktop app's Chat tab), see INSTALL.md, "Claude chat". The desktop app's Code tab is Claude Code:
it takes the full install, as a terminal does. Any other agent: read [AGENTS.md](AGENTS.md). The whole install, step by
step, is in [INSTALL.md](INSTALL.md).

</details>

## What it sets up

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
| A guard | A mod (a change to Claude Code itself) that refuses commands known to be costly, such as a search across a whole drive, and caps how much context a helper agent can use |
| Your settings | Rules, settings and skills come from one folder, and a list for each machine says what it gets |

Setup asks which optional parts you want. Benchmarks, a kit in `benchmark/` for measuring what Sinter costs, come with
a clone; a zip leaves them out.

## How it works

In a project with a team, you describe what you want and the coordinator turns it into jobs. Each assistant works on
its own part in its own session (one chat), so the one drawing a map doesn't lose its place when another checks the
text. Questions only you can answer collect in one place while the rest carries on.

The screenshots show Summit Trail, a made-up pocket guide for hikers. Design asks whether the map should show the
summit height in both metres and feet. You say both. Design adds the label and checks that it fits on a phone. A
week later you open the same job, see why the label changed and find the contrast check still to do.

![The roadmap: the selected label, with the tasks that come before and after it.](guide/images/sinter-roadmap.png)

The rules ask each assistant to run the checks before it calls a job done. [WHY.md](WHY.md#what-is-advice) says which
parts code enforces. You can also use most of it in a single chat, with no coordinator.

## Works with what you have

The install shows a plan first, backs up what it replaces and leaves your own skills alone. Setup asks which optional
rules to keep. It replaces your global `CLAUDE.md`, so put your own instructions in `sinter/own.md` in Claude Code's
config folder, starting with a `# ` heading. Install adds that file to the end of `CLAUDE.md` and never writes to it.
To take Sinter out, `sinter.py uninstall --apply` removes what it installed and restores your `CLAUDE.md` and replaced
settings; [Removing Sinter](#removing-sinter) lists what you remove yourself.

- VS Code has the board, and on Windows a workspace that opens Claude, Codex, Pi and Antigravity
  terminals in one project. On Windows, Zed has tasks for those terminals.
- Claude Code takes the full setup, in a Coder workspace too; the mods need a session that can load plugins. Codex, Google Antigravity, Pi,
  Claude chat and Claude Code on the web take a part, listed under "Where it runs" below.
- Sinter can also set up Pi with local models or with API keys from other providers.

![Sinter Workspace: the Design role, its question and open jobs below three project terminals.](guide/images/sinter-workspace.png)

## Where it runs

The full setup runs in Claude Code, Coder workspaces included. The other tools take the part they can carry.

| Where | Rules | Skills | Sessions | Mods | How to install |
| --- | --- | --- | --- | --- | --- |
| Claude Code in a terminal or VS Code (Windows, macOS, Linux) | Yes | Yes | Yes | Yes | "Install" above |
| Claude desktop app, Code tab | Yes | Yes | Yes | Yes; whether the coordinator mod loads there is not yet checked | "Install" above. The board opens in a browser; without the coordinator mod, `sessions.py board --publish --loop` in the coordinator's session writes it |
| T3 Code, with Claude Code | Yes | Yes | Not yet checked | Not expected to load | "Install" above sets up the Claude Code it runs. Read from T3 Code's source; not yet checked live |
| Claude Code on the web | As the working-habits skill (not yet checked live) | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md. Or `sinter.py install --machine cloud` from the environment's setup script: INSTALL.md, "Claude Code cloud sessions" |
| Claude chat (claude.ai, desktop app's Chat tab) | Pasted into a Project, and the working-habits skill | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md |
| Coder workspaces (Linux) | Yes | Yes | Yes | Yes | INSTALL.md, "Coder workspaces" |
| Google Antigravity | Most, in one AGENTS.md | Most | No | A guard only (stops bare `python`, whole-drive searches and shell reads of Claude's login file and history; not yet checked live) | INSTALL.md, "Google Antigravity" |
| OpenAI Codex | A short set (optional install) | Two (optional install) | Project messages and roles | A command guard (optional install) | Messages: in the project, a Codex chat runs `sessions.py msg join`. The smaller optional install: INSTALL.md, "OpenAI Codex" |
| Pi | No | No | Joins the project's board; waking it for messages works | No | "Pi and local models" below |

Chat, the web and Antigravity leave out the skills that need Claude Code on your own machine, such as sessions.
chat/HOW-TO.md lists the chat skills, and INSTALL.md lists what Antigravity leaves out.

## Your first project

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

- `sinter.py status`: how this machine differs from Sinter. A session start says so in one line when it does.
- `sinter.py adopt <id>`: keep this machine's edit (copies it into Sinter). `sinter.py keep-local <path>`: this machine's
  only.
- `sinter.py profile` shows what Sinter knows about you and your usage level. When your Claude plan changes,
  `sinter.py profile --tier <level> --apply` sets another level (`economy`, `standard`, `full` or `extended`) and
  installs again.
- `sinter.py rollback` shows how it would undo the last install, and `sinter.py rollback --apply` undoes it. Add
  `--restore-stores` to also put back a project's session store that is too new for the older code.

## Pi and local models

After the install, Sinter can offer to set up Pi and models. Ask a session to set up Pi; it scans the machine
(read-only), shows the local model servers and API keys it found, and proposes what to adopt or add. Skipping leaves the
machine on Claude only, and you can ask again later: new hardware, a company endpoint, another API key. Every change is
applied from your own terminal after you confirm it. Limits on downloads and memory are in `local-limits.json`.

A Pi session you run can join a project's board. Its file edits stay in its folder; what its shell does is not checked.

## Updates

Update your clone with `git -C "<sinter>" pull`. In that folder, run `python sinter.py install` to review the plan,
then `python sinter.py install --apply`. Use `python3` where your system requires it. Each update backs up what it
replaces and ends with `Check: pass` or `Check: FAIL`. [UPDATING.md](UPDATING.md) covers reloading changed mods,
undoing an install and how a release is proven on one machine before it reaches this repository.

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

`sinter.py uninstall` shows what would come out and changes nothing. `sinter.py uninstall --apply` removes the files
and settings Sinter installed, and puts back your own `CLAUDE.md` and the settings values Sinter replaced from the
backup made before the first install. That backup is never deleted. A file or setting you changed since the install
stays, and the list names it with the path of your copy from before Sinter. Your backups and `<claude>/sinter/own.md`
stay in `<claude>/sinter/`.

The plan also lists what you remove yourself: plugins, marketplaces, VS Code extensions and, on Windows, the logon task
that restores sessions, with the `schtasks` command that deletes it. In a repo with privacy hooks, run
`sessions.py privacy off` before you uninstall: afterwards those hooks refuse every commit and push, and their message
names the hook file to delete.

A machine installed by an older Sinter has no such backup. There, uninstall restores from the oldest backup only when
fewer backups exist than Sinter keeps (`BACKUPS_KEPT` in `sinterlib/apply.py`), because then none has been pruned and
the oldest is the first install's. Otherwise it only removes, and names the oldest backup so you can check it by hand.

## Questions

**Will it cost me more tokens?** With one chat, the rules and skills add to what each conversation loads. A team uses more
in total than one chat. [WHY.md](WHY.md#what-it-costs) has the measurements so far.

**Will it overwrite my Claude setup?** Your global `CLAUDE.md` is replaced and backed up, and Sinter's settings are
merged into your `settings.json`. `sinter.py install` shows its plan and writes nothing until you apply it.

**Does it read my logins?** Setup never reads or copies login or credential files. Sinter's settings stop Claude's Read
tool from opening your Claude login file, and the guard, where it loads, refuses shell commands that name it.

**Do I need the team?** No. The guard, the test runner, the knowledge skill and the handover note work in one chat.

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
session never runs that command; you do. `sessions.py raised` lists the reports, and no session works on one until you
say so.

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
- [AGENTS.md](AGENTS.md): for AI agents other than Claude Code.
- [chat/HOW-TO.md](chat/HOW-TO.md): the skills pack for Claude chat and Claude Code on the web.
- [LICENSE](LICENSE): Apache License 2.0.
