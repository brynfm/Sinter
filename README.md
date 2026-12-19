<picture>
  <source media="(prefers-color-scheme: dark)" srcset="mods/sinter-extension/resources/necks-dark.svg">
  <img src="mods/sinter-extension/resources/necks-light.svg" alt="Sinter logo" width="96">
</picture>

# Sinter

Sinter helps you run a software project with a team of AI assistants. You set the direction. A coordinator
keeps track of the work, brings decisions to you and asks for evidence before calling a job done.

Imagine you're building **Summit Trail**, a pocket guide for hikers. Design has a question.
**Should the map show the summit height in both metres and feet?** You can answer while Cartography
draws the route and Accessibility checks the reading order.

![The Summit Trail board shows the question about units beside the work still in progress.](guide/images/sinter-board.png)

Suppose you choose both. Design adds the label, then checks that it fits on a phone. A week later,
you can pick up the same job, see why the label changed and find the contrast check still to do.
The screenshots here use fictional data from the same project.

**[Take the guided tour](guide/index.html)** · **[Install Sinter](#install)** · **[See where it runs](#where-it-runs)**

To view the tour locally, open `guide/index.html` in a browser or run `python sinter.py guide`.
It works offline and includes a slide show.

## Is it worth installing?

Sinter is most useful when work spans several conversations or weeks. Give each role a clear
responsibility. A session is the conversation where an assistant works on it. Record decisions,
hand off unfinished jobs and keep the checks with the project so you can start a fresh conversation
without explaining the project all over again.

The full team workflow runs in Claude Code. In VS Code on Windows, Sinter Workspace can also open
Pi, Codex and Antigravity terminals in one trusted local project folder.
[See the workspace and roadmap](#inside-a-project).

You review an installation plan before anything changes. Sinter backs up what it replaces.
Running several sessions uses more tokens. [WHY.md](WHY.md) covers measured costs, enforced checks
and the rules assistants follow by instruction.

Sinter began in October 2026 and is licensed under the [Apache License 2.0](LICENSE).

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

## What it gives you

- A team for each project. It starts with a Coordinator; a building session joins once the brief is agreed.
  See who's responsible for security, backups and checks, and bring in specialists as the work takes shape. Track their work and questions in VS Code or a browser.
- The rules have each session run builds, tests and gates before it calls work finished: tests a change could affect,
  and the full suite at milestones such as a merge or a release. These are rules the model is asked to follow;
  [WHY.md](WHY.md#what-is-advice) says which parts code enforces.
- The rules call for independent reviews of specs, plans and finished work, scaled to the risk: history, data,
  deployments and security get a spec, reviews and a plan, while smaller work is built, shown and improved from use.
- A guard refuses commands known to be costly and caps how much each helper agent can load. Setup never reads or
  copies login or credential files.
- An optional rule paces usage: the cheapest method that does each job well, spread across the week.
- Each machine gets its rules, skills and settings from the same Sinter folder, by its machine list.

## Inside a project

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

![Sinter Workspace shows the Design role, its question and open jobs below three project terminals.](guide/images/sinter-workspace.png)

**See what comes next.** Select *Label the summit* on the roadmap. The height and distance scale have
been checked. The label is in progress. Checking the contrast comes next.

![The Summit Trail roadmap shows the selected label and the tasks that come before and after it.](guide/images/sinter-roadmap.png)

## What is in it

- Skills: written instructions for a kind of work, such as new projects, testing, backups, security audits and
  project reports.
- Sessions: the skill and script that find each session, carry handovers, and track jobs and projects.
- Pi sessions: the Pi coding agent, run by you, can join a project's board; its file edits stay in its folder (shell not checked).
- Mods: changes to Claude Code itself, such as the guard and the session board ([mods/README.md](mods/README.md)).
- Stacks suggest roles, languages, tools and hosting for a new project and explain the trade-offs.
- Rules and settings: the shared instructions, agent types, hooks and settings each machine gets.
- Benchmarks: a kit in `benchmark/` for measuring what Sinter costs and whether a change improved it. A clone has it;
  a zip leaves it out.

Sinter supports Claude Code, Google Antigravity, Codex and Pi. The full setup runs in Claude Code, Coder workspaces
included; Claude chat, Claude Code on the web, Antigravity, Codex and Pi take a part of it, as the table below shows.

## Where it runs

| Where | Rules | Skills | Sessions | Mods | How to install |
| --- | --- | --- | --- | --- | --- |
| Claude Code in a terminal or VS Code (Windows, macOS, Linux) | Yes | Yes | Yes | Yes | "Install" below |
| Claude desktop app, Code tab | Yes | Yes | Yes | Yes; whether the coordinator mod loads there is not yet checked | "Install" below. The board opens in a browser; without the coordinator mod, `sessions.py board --publish --loop` in the coordinator's session writes it |
| Claude Code on the web | As the working-habits skill (not yet checked live) | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md. Or `sinter.py install --machine cloud` from the environment's setup script: INSTALL.md, "Claude Code cloud sessions" |
| Claude chat (claude.ai, desktop app's Chat tab) | Pasted into a Project, and the working-habits skill | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md |
| Coder workspaces (Linux) | Yes | Yes | Yes | Yes | INSTALL.md, "Coder workspaces" |
| Google Antigravity | Most, in one AGENTS.md | Most | No | A guard only (stops bare `python`, whole-drive searches and shell reads of Claude's login file and history; not yet checked live) | INSTALL.md, "Google Antigravity" |
| OpenAI Codex | A short set (optional install) | Two (optional install) | Project messages and roles | A command guard (optional install) | Messages: in the project, a Codex chat runs `sessions.py msg join`. The smaller optional install: INSTALL.md, "OpenAI Codex" |
| Pi | No | No | Joins the project's board; waking it for messages works | No | "Pi and local models" below |

Chat, the web and Antigravity leave out the skills that need Claude Code on your own machine, such as sessions.
chat/HOW-TO.md lists the chat skills, and INSTALL.md lists what Antigravity leaves out.

## Using it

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

## Install

1. Install Git and Claude Code. The setup tells you if Python 3.10 or later is missing, and how to get it.
2. Choose a folder you can keep. The default is `~/sinter` in your home folder. An AI agent asks where first, following
   "For an AI agent asked to install Sinter" above. Run `git clone <url> "<your folder>"` with this repository's link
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

## Every day

- `sinter.py status`: how this machine differs from Sinter. A session start says so in one line when it does.
- `sinter.py adopt <id>`: keep this machine's edit (copies it into Sinter). `sinter.py keep-local <path>`: this machine's
  only.
- `sinter.py profile` shows what Sinter knows about you and your Claude plan. Changed plan? `sinter.py profile --tier
  full --apply` (or `standard`) updates it and installs again.
- `sinter.py rollback` shows how it would undo the last install, and `sinter.py rollback --apply` undoes it. Add
  `--restore-stores` to also put back a project's session store that is too new for the older code.

## Pi and local models

After the install, Sinter can offer to set up Pi and models. Ask a session to set up Pi; it scans the machine
(read-only), shows the local model servers and API keys it found, and proposes what to adopt or add. Skipping leaves the
machine on Claude only, and you can ask again later: new hardware, a company endpoint, another API key. Every change is
applied from your own terminal after you confirm it. Limits on downloads and memory are in `local-limits.json`.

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

Marks have three levels, `own`, `personal` and `restricted`, and a destination (a site or service data may go to)
has a trust of `open`, `org` or `machine`. `sessions.py privacy rules` shows the lowest trust each level may go to,
and `sessions.py trust` lists the destinations you have set. Both live in a machine store that only an administrator
can change, so Claude cannot loosen them. On Linux and macOS, run `sessions.py store setup` once in your own terminal,
after you publish and install. It asks for one admin prompt and fills in default rules. On Windows the store helper
is not built yet: `store setup` says so, and every mark stays `restricted` until it is.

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

## Problems

Found a problem? Open an issue on this repository, one problem each.

A Claude session can write the issue for you whenever you ask. Contributing back is off until you say yes to it: the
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
