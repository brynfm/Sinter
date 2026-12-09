<picture>
  <source media="(prefers-color-scheme: dark)" srcset="mods/sinter-extension/resources/necks-dark.svg">
  <img src="mods/sinter-extension/resources/necks-light.svg" alt="Sinter logo" width="96">
</picture>

# Sinter

Sinter turns Claude Code into a small team that works the same way on every machine you use. Each part of a project gets
its own Claude session with a clear role, a coordinator session keeps them in step, and nothing counts as done until a
check proves it.

It suits anyone directing a project with Claude, on their own or in a small team, who wants the work organised and
checked.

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

## What the session team costs and buys

Sinter runs a project as a team of Claude sessions, each owning one part, with a coordinator pacing them. It does not
promise lower token use: each session carries its own instructions, so total use can be higher than one long chat. What
it buys: each session's context stays on its own part instead of filling with everything; tests, security and backups
have an owner from the first day instead of after something breaks; you open each session once, then the coordinator
passes work between them; jobs, decisions and handovers are recorded, so work survives restarts and new chats.
Preliminary measurements suggest it holds up at scale: over 28 days to 2026-12-07 on one machine, a game project's 20
working sessions finished 789 jobs (about 200 a week), and Sinter's own 5 sessions finished 248. You can decline any
session; the default is the full team because one added later rarely gets added.

## What it gives you

- A team of sessions. A new project starts with a coordinator, a project manager and sessions for tests, security and
  backup, plus sessions for the parts its stack needs. Each keeps its own context, and they hand work to each other.
  A session board shows what each one is doing and what needs you: in VS Code's side bar, elsewhere in a browser.
- Checks that prove work done. Builds, tests and gates run before anything is called finished. Tests run when a change
  could affect them, and the full suite runs at milestones such as a merge or a release.
- Review gates. Specs, plans and finished work get independent reviews, and the effort scales with the risk: history,
  data, deployments and security get a spec, reviews and a plan, while smaller work is built, shown and improved from
  use.
- Guards. A guard refuses unsafe commands and caps how much each helper agent can load, and setup never reads or copies
  login or credential files.
- Sensible spending. Usage is spread evenly across the week, using the cheapest method that does each job well.
- One setup everywhere. Install it on each machine and every session follows the same rules, skills and settings.

## What is in it

- Skills: written instructions for a kind of work, such as new projects, testing, backups, security audits and
  project reports.
- Sessions: the skill and script that find each session, carry handovers, and track jobs and projects.
- Pi sessions: Pi is a separate coding agent. A Pi session you run yourself, in its terminal or in Zed, can join a
  project's board like a Claude session. It gets its own work folder, takes queued work when the coordinator allows
  it, and its file edits are limited to that folder (shell commands are not checked).
- Mods: changes to Claude Code itself. Guard refuses unsafe commands and caps each agent's context. The coordinator
  keeps the session board. It moves work off Fable once the week's Fable use passes its share (`SINTER_FABLE_SHARE`).
  In an autonomous project it also runs the key sessions (the leads, else the coordinator) on Fable; without the mod
  those sessions keep their own model. Other mods add screen share, the VS Code side bar and the look
  ([mods/README.md](mods/README.md)).
- Stacks: starter languages, tools and hosting for a new project, with the pros and cons of each.
- Rules and settings: the shared instructions, agent types, hooks and settings each machine gets.
- Benchmarks: the owner's kit in `benchmark/` for measuring what Sinter costs and whether a change improved it. A clone
  has it; a zip leaves it out.

The full setup runs in Claude Code, in a terminal, VS Code or the Claude desktop app's Code tab, on Windows, macOS and
Linux, Coder workspaces included. Claude chat (claude.ai and the desktop app's Chat tab) and Claude Code on the web get its skills as a pack, and Google Antigravity
gets its skills and rules.

## Where it runs

| Where | Rules | Skills | Sessions | Mods | How to install |
| --- | --- | --- | --- | --- | --- |
| Claude Code in a terminal or VS Code (Windows, macOS, Linux) | Yes | Yes | Yes | Yes | "Install" below |
| Claude desktop app, Code tab | Yes | Yes | Yes | Yes; whether the coordinator mod loads there is not yet checked | "Install" below. The board opens in a browser; without the coordinator mod, `sessions.py board --publish --loop` in the coordinator's session writes it |
| Claude Code on the web | As the working-habits skill (not yet checked live) | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md. Or `sinter.py install --machine cloud` from the environment's setup script: INSTALL.md, "Claude Code cloud sessions" |
| Claude chat (claude.ai, desktop app's Chat tab) | Pasted into a Project, and the working-habits skill | Most | No | No | Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md |
| Coder workspaces (Linux) | Yes | Yes | Yes | Yes | INSTALL.md, "Coder workspaces" |
| Google Antigravity | Most, in one AGENTS.md | Most | No | A guard only (stops bare `python` and whole-drive searches; not yet checked live) | INSTALL.md, "Google Antigravity" |

Chat, the web and Antigravity leave out the skills that need Claude Code on your own machine, such as sessions.
chat/HOW-TO.md lists the chat skills, and INSTALL.md lists what Antigravity leaves out.

## Using it

A project runs as a team from its first day. In an empty folder, say "new project": the `new-project` skill sets up the
coordinator and the session board from the start, then the project's checks, the core sessions (project manager,
tests, security, backup) and the sessions its stack needs. In an existing project, run `/sessions`: it sets the project
up, makes one session the coordinator and names the sessions to open. Name each session after its part.
`sessions.py ready` says whether the set is complete and what to run for a missing piece.

The VS Code side bar holds the session board, which shows each session, what it is doing and what needs you. Buttons in
its toolbar open the board in a browser and open the roadmap page. That page shows what finished and when, what is
active and what comes next, by project. `sessions.py roadmap` writes it, and a project manager session groups the tasks
and sets their order. Without VS Code, open `<project>/.claude/session-roles/dashboard/index.html` in a browser.

## Install

1. Install Git and Claude Code. The setup tells you if Python 3.10 or later is missing, and how to get it.
2. Get Sinter in a folder you choose. Clone this repository there (`git clone <url> "<your folder>"`, where `<url>`
   is this repository's link), or unpack a zip: GitHub's Download ZIP, or one made with `sinter.py pack`. The default
   is `~/sinter` in your home folder; an AI agent doing this for you asks where first, by the rule in the section at
   the top. A path with a space works. Keep the folder: Claude Code reads the mods from it every time.
3. Open Claude Code in the folder that holds `sinter.py`: in a terminal, `cd` into that folder and run `claude`; or open
   the folder in VS Code and open the Claude panel. Unpacking can nest it one level down: a `sinter.py pack` zip unpacks
   to `Sinter-2026-10-30-abc1234/Sinter/`, so open the inner `Sinter` folder. GitHub's Download ZIP, unpacked with Windows'
   Extract All, gives `Sinter-main/Sinter-main/`: open the inner one there too.
4. Say "set up Sinter on this machine". The session checks the machine first and changes nothing until you answer. It
   asks one thing at a time: where your projects live, VS Code, the mods (all recommended), which of Sinter's working
   preferences to keep (keeping all is recommended). Then it shows the install plan and runs it on your yes. If your Bash is sandboxed, it gives you one command to
   run in your own terminal instead.

The same install step by step, for a machine with no session to run it or an AI session asked to follow it:
[INSTALL.md](INSTALL.md).

A machine that already has an install under the old name, CIDE (its state folders and settings carry it): after the
pull, run `python sinter.py migrate` (it shows a plan and changes nothing), then `python sinter.py migrate --apply`, then the
install, in one sitting. Close every Claude window first, VS Code and Antigravity too. A machine that pulled and did
not migrate keeps working on the old install until it does. [INSTALL.md](INSTALL.md) has the rollback.

## Every day

- `sinter.py status`: how this machine differs from Sinter. A session start says so in one line when it does.
- `sinter.py adopt <id>`: keep this machine's edit (copies it into Sinter). `sinter.py keep-local <path>`: this machine's
  only.
- Update a clone: `git -C "<sinter>" pull`, then `sinter.py install` then `--apply`: bring this machine up to Sinter.
  `--apply` refuses while a shipped file has uncommitted changes, since install copies the folder as it is: commit
  it, or pass `--uncommitted` to send it anyway.
- Update from a zip: rename the old Sinter folder away, unpack the new zip at the same path, then `sinter.py install`
  then `--apply`. Unpacking over the old folder leaves deleted files behind, and the install would copy them. The
  path matters because the install records it and the mods are read from it.
- An update first backs up everything it replaces, to `<claude>/sinter/backup/`. A changed mod needs `/reload-plugins` in each
  open session; a newly installed one, VS Code's "Developer: Reload Window" (or a restart of the session).
- Every install checks itself when it is done. Its last line is `Check: pass` or `Check: FAIL`, and the lines above a
  FAIL say what is wrong.
- `sinter.py rollback` shows how it would undo the last install, and `sinter.py rollback --apply` undoes it. A file or
  setting you edited since that install is kept: rollback refuses and names it. `--discard <id>` rolls that one back
  too, and your edit stays in the backup.

## Home machine first

One machine installs each update before the others: the owner's home PC, marked with `"canary": true` in its
`machine.local.json`. When its install ends with `Check: pass` on a commit that is on GitHub, the install marks that
commit as proven on the branch `good`. Put it on the shared repository with `python sinter.py publish` (a plan first,
then `--apply`). Colleagues read the shared repository only.

The other machines install only what the home PC installed cleanly. When a clone is ahead of that, the plan says so and
`--apply` refuses. Once the home PC has installed the same commit and published it, `git fetch origin good` (or a plain
`git pull`) lets the install go ahead. `--apply --unproven` installs it anyway, only when you mean to. A clone that has
never fetched a `good` branch installs as before.

## Removing Sinter

`sinter.py uninstall` shows what would come out and changes nothing. `sinter.py uninstall --apply` removes the files
and settings Sinter installed. It also puts back your own `CLAUDE.md` and the settings values Sinter replaced, taken from
the backup made before the first install. That backup is never deleted. A machine installed by an older Sinter has no
such backup. There, uninstall restores from the oldest backup only when fewer backups exist than Sinter keeps
(`BACKUPS_KEPT` in `sinterlib/apply.py`), because then none has been pruned and the oldest is the first install's.
Otherwise it restores nothing, only removes, and names the oldest backup so you can check it by hand. A file or setting
you changed since the install stays, and the list names it with the path of your copy from before Sinter. Your backups and
`<claude>/sinter/own.md` stay in `<claude>/sinter/`. The plan also lists what you remove yourself: plugins, marketplaces,
VS Code extensions and, on Windows, the logon task that restores sessions, with the `schtasks` command that deletes it.

## Problems

A Sinter step fails (install, a skill, a mod, a hook), or a session in any project notices work for Sinter: write it up,
one problem each. Where the sessions skill is installed, `sessions.py raise --title "<line>" --text-file <file>` writes
the file below and prints the command that posts it; the user runs that command. Sinter's own board shows these files
and open issues under Needs you, and `sessions.py raised` lists them. They are reports only: nobody works on one until
the user says so.

By hand, a session writes `"<sinter>/issues/<YYYY-MM-DD>-<short name>.md"`. The folder is gitignored, so nothing
reaches a commit. First line `# <title>`, then: the machine (its `--machine` name, OS and version, Claude Code version),
what was run, the full error text, what was expected, and any workaround in use. The session tells the user the file's
path and never posts it. The user reads the file, then posts it: on GitHub's new-issue form, or from their own terminal
with `gh issue create --title "<title>" --body-file <file>` in a clone of Sinter, or with
`sessions.py raised --post <file>`. Delete the file afterwards.
