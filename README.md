<picture>
  <source media="(prefers-color-scheme: dark)" srcset="mods/sinter-extension/resources/necks-dark.svg">
  <img src="mods/sinter-extension/resources/necks-light.svg" alt="Sinter logo" width="96">
</picture>

# Sinter

Sinter is a setup kit for Claude Code. It adds guards that refuse commands known to be costly, a test runner that
runs only the tests a change can affect, handovers that carry across a compacted conversation, and, for a project, a
team of Claude sessions with a coordinator and a board. It installs from a plan you approve, backs up what it
replaces, and uninstalls with `sinter.py uninstall`.

A guided tour of Sinter, readable before you install, is in `guide/index.html`: open it in a browser, or run
`python sinter.py guide`. It also has a slide mode for walking someone through it.

Sinter is for people who build projects with Claude Code and want each change proven by tests, reviews and gates
before it counts as done. It suits work that runs across many sessions and weeks. To install, clone this repository,
open Claude Code in that folder and say "set up Sinter on this machine" ([Install](#install); by hand:
[INSTALL.md](INSTALL.md)).

Sinter started in October 2026: the sessions skill, which lets Claude sessions in one project find each other and pass
work, dates from 2026-10-08, and the coordinator that paces them and its board from 2026-10-09. The public history in
this repository starts on 2026-10-30. It was carried over from a private development repository, with the design
notes left out.

Sinter is open source under the Apache License 2.0 ([LICENSE](LICENSE)).

## Is it worth installing?

[WHY.md](WHY.md) lists each check Sinter enforces with the file that does it, so you can read the code before you
install anything. It also covers the failures behind those checks, the rules that are only advice, what install
changes, the measured costs and the known limits.

## For an AI agent asked to install Sinter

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

## What it gives you

- A team of sessions for each project: a coordinator, a project manager, sessions for tests, security and backup, and
  sessions for the parts its stack needs. Each keeps its own context, and they hand work to each other. A session
  board shows what each one is doing and what needs you, in VS Code's side bar or in a browser.
- The rules have each session run builds, tests and gates before it calls work finished: tests a change could affect,
  and the full suite at milestones such as a merge or a release. These are rules the model is asked to follow;
  [WHY.md](WHY.md#what-is-advice) says which parts code enforces.
- The rules call for independent reviews of specs, plans and finished work, scaled to the risk: history, data,
  deployments and security get a spec, reviews and a plan, while smaller work is built, shown and improved from use.
- A guard refuses commands known to be costly and caps how much each helper agent can load. Setup never reads or
  copies login or credential files.
- An optional rule paces usage: the cheapest method that does each job well, spread across the week.
- Each machine gets its rules, skills and settings from the same Sinter folder, by its machine list.

## What is in it

- Skills: written instructions for a kind of work, such as new projects, testing, backups, security audits and
  project reports.
- Sessions: the skill and script that find each session, carry handovers, and track jobs and projects.
- Pi sessions: the Pi coding agent, run by you, can join a project's board; its file edits stay in its folder (shell not checked).
- Mods: changes to Claude Code itself, such as the guard and the session board ([mods/README.md](mods/README.md)).
- Stacks: starter languages, tools and hosting for a new project, with the pros and cons of each.
- Rules and settings: the shared instructions, agent types, hooks and settings each machine gets.
- Benchmarks: a kit in `benchmark/` for measuring what Sinter costs and whether a change improved it. A clone has it;
  a zip leaves it out.

The full setup runs in Claude Code, Coder workspaces included; Claude chat, Claude Code on the web and Google
Antigravity take a part of it, as the table below shows.

## Where it runs

| Where | Rules | Skills | Sessions | Mods | How to install |
| --- | --- | --- | --- | --- | --- |
| Claude Code in a terminal or VS Code (Windows, macOS, Linux) | Yes | Yes | Yes | Yes | "Install" below |
| Claude desktop app, Code tab | Yes | Yes | Yes | Yes; whether the coordinator mod loads there is not yet checked | "Install" below. The board opens in a browser; without the coordinator mod, `sessions.py board --publish --loop` in the coordinator's session writes it |
| Claude Code on the web | As the working-habits skill (not yet checked live) | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md. Or `sinter.py install --machine cloud` from the environment's setup script: INSTALL.md, "Claude Code cloud sessions" |
| Claude chat (claude.ai, desktop app's Chat tab) | Pasted into a Project, and the working-habits skill | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md |
| Coder workspaces (Linux) | Yes | Yes | Yes | Yes | INSTALL.md, "Coder workspaces" |
| Google Antigravity | Most, in one AGENTS.md | Most | No | A guard only (stops bare `python`, whole-drive searches and shell reads of Claude's login file and history; not yet checked live) | INSTALL.md, "Google Antigravity" |

Chat, the web and Antigravity leave out the skills that need Claude Code on your own machine, such as sessions.
chat/HOW-TO.md lists the chat skills, and INSTALL.md lists what Antigravity leaves out.

## Using it

A project runs as a team from its first day. In an empty folder, say "new project": the `new-project` skill sets up the
coordinator and the session board from the start, then the project's checks, the core sessions (project manager,
tests, security, backup) and the sessions its stack needs. In an existing project, run `/sessions`: it sets the project
up, makes one session the coordinator and names the sessions to open. Name each session after its part.
`sessions.py ready` says whether the set is complete and what to run for a missing piece.

The session board shows each session, what it is doing and what needs you. In VS Code it sits in the side bar, with
buttons that open it in a browser, open the Sinter guide and open the roadmap page: what finished, what is active and
what comes next, by project (`sessions.py roadmap` writes it; the project manager session sets the order). Without VS Code, open `<project>/.claude/session-roles/dashboard/index.html` in a browser.
Claude Code on the web has no board.

## Install

1. Install Git and Claude Code. The setup tells you if Python 3.10 or later is missing, and how to get it.
2. Get Sinter in a folder you choose. Clone this repository there (`git clone <url> "<your folder>"`, where `<url>`
   is this repository's link), or unpack a zip: GitHub's Download ZIP, or one made with `sinter.py pack`. The default
   is `~/sinter` in your home folder; an AI agent doing this for you asks where first, by the rule in
   "For an AI agent asked to install Sinter" above. A path with a space works. Keep the folder: Claude Code reads
   the mods from it every time.
3. Open Claude Code in the folder that holds `sinter.py`: in a terminal, `cd` into that folder and run `claude`; or open
   the folder in VS Code and open the Claude panel. A zip can unpack one level down, such as `Sinter-main/Sinter-main/`
   from GitHub's Download ZIP or `Sinter-<date>-<commit>/Sinter/` from `sinter.py pack`: open the inner folder.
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
- `sinter.py rollback` shows how it would undo the last install, and `sinter.py rollback --apply` undoes it.

## Updates

Update a clone with `git -C "<sinter>" pull`, then `sinter.py install` and `sinter.py install --apply`. To update from
a zip, rename the old Sinter folder away and unpack the new zip at the same path before you install. Each update backs
up what it replaces and ends with `Check: pass` or `Check: FAIL`. [UPDATING.md](UPDATING.md) covers reloading changed
mods, undoing an install, and how a release is proven on one machine before it reaches this repository.

## Keeping a project private

Privacy mode is off unless you turn it on. It adds git hooks to a project that check every commit and push for the
private names on your lists, your home path, keys and secret files. `sessions.py privacy on` shows a plan and
`--apply` turns it on; `sessions.py privacy off` removes the hooks. [PRIVACY.md](PRIVACY.md) covers the name lists,
marking a file private and publishing a checked copy of a private project.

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
