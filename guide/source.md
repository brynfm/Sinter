# Sinter guide

## Sinter in one page

<!-- generated: intro -->

Sinter is for people who build real projects with Claude Code and want each change proven by checks that ran. It suits you if you would rather split a project across several Claude sessions than keep one long chat, and if you want to read an install before it runs and be able to undo it.

## Is it worth installing

- Some checks are code, so they hold whatever the model decides: a guard refuses commands that once filled a disk or slowed a machine for hours, and caps how much a helper agent can load.
- The rest is advice: written rules the model is asked to follow. Setup lets you drop the ones you do not share.
- Install shows its plan and changes nothing until you approve it. It backs up what it replaces, and uninstall puts your own files back.
- The session team keeps each session on its own part, but it uses more tokens in total than one long chat.
- Plugins do not load in a sandboxed session or on the web, so the guard is missing there.

The evidence for each check, the measured costs and the limits: [Is it worth installing?](../WHY.md#is-it-worth-installing)

## What day one gives you

- A team of sessions for each project, with a coordinator and a board that shows what needs you.
- Checks before anything is called done: tests run when a change could affect them, and the full suite at milestones.
- Independent reviews of specs, plans and finished work, more of them where a mistake would cost more.
- Guards against unsafe commands. Setup never reads your login or credential files.
- The same rules, skills and settings on every machine you install it on.

## Skills

Each machine gets these, except where a note says otherwise. A skill is a written method Claude follows for one kind of work.

<!-- generated: skills -->
- `backup`: finds what a project could lose, plans its backup and proves a restore works.
- `design-systems`: gives a project a shared look: colours, type, spacing and tone.
- `knowledge`: records what was learned and decided, so later sessions can find it.
- `new-project`: sets up a project, its checks and its session team from the first day.
- `private-data`: makes a stand-in for confidential data on your PC, so Claude builds on the stand-in.
- `production-change`: writes a change request and runbook for a production system, with a gate at each step.
- `project-analysis`: takes a need to a decision: requirements, a fair comparison of options, costs and a recommendation.
- `project-design`: turns a chosen option into a design across sessions, then into ordered build tasks.
- `project-report`: writes a status report on your projects for people outside the sessions.
- `project-tracker`: copies a project into a tracker such as Jira or Asana, and reports colleagues' changes.
- `redesign-page`: redesigns a page of a Dash app from a mockup, through one shared set of styles.
- `routine`: saves a task that repeats as a routine, with a check that proves each run.
- `security-test`: tests a web app you run: attack scans on a local copy only, read-only checks on the live site.
- `sessions`: finds the session that owns a piece of work, passes work between sessions and runs the coordinator.
- `stacks`: suggests languages, tools and hosting for a project, with the pros and cons of each.
- `testing`: gives a project a test map, so a change runs only the tests it can affect.
- `token-audit`: reports where tokens go and what wastes them; it changes nothing.
- `toolbox`: points a project at vetted outside tools, such as browser automation or binary analysis.
- `website`: builds or checks a public web page, with a checker run until it is clean.

## Where it runs

- Everything, the session team included: Claude Code in a terminal or in VS Code, on Windows, macOS and Linux, and in Coder workspaces.
- The same in the desktop app's Code tab, with the board in a browser. One part there is not yet checked.
- Most skills, as a pack: Claude chat and Claude Code on the web. There is no session team there.
- Most skills and rules, and a small guard not yet checked live: Google Antigravity.

The full table, with what each place leaves out: the README, [Where it runs](../README.md#where-it-runs).

## Installing

1. Install Git and Claude Code. Setup tells you if Python is missing.
1. Clone Sinter, or unpack a zip, into a folder you keep: Claude Code reads parts of it every time.
1. Open Claude Code in that folder and say "set up Sinter on this machine".
1. Answer its questions one at a time, read the plan it shows, and say yes.

Step by step, for a machine with no session to run it: [INSTALL.md](../INSTALL.md).

## Your session team

A session is one Claude Code conversation. With Sinter, a project runs as a set of them, one per part, and the coordinator passes work between them.

The core roles:

<!-- generated: roles -->

Jobs, decisions and handovers are recorded, so work carries over a restart or a new chat.

- New project: in an empty folder, say "new project". Sinter sets up the coordinator, the board and the core sessions.
- Existing project: run `/sessions`. It sets the project up and names the sessions to open.
- The board sits in VS Code's side bar and shows each session, what it is doing and what needs you. Without VS Code, it opens in a browser.

## A day's work

1. You open the day in the coordinator's window: it proposes what to work on and in what order, and you say yes or change it.
1. The coordinator clears each session for its tasks. What you ask in a session's own window goes ahead without waiting.
1. Sessions work through their tasks, with the checks and reviews described under [Is it worth installing](#is-it-worth-installing).
1. Anything only you can decide lands on the board under Needs you. Answer it there or in that session's window; the rest of the work carries on.
1. When you say the day is done, the coordinator closes it. The roadmap page shows what finished.

## Project types

The `new-project` skill sets a project up from its first day. The `stacks` skill suggests the languages and tools, grouped by kind of project. Each is marked with how proven it is:

<!-- generated: statuses -->

<!-- slide -->

<!-- generated: types -->
- `local-data-web-app`: a small data app with charts and tables that runs on your own machine.
- `public-web-site`: a web site or web app that many people use.
- `local-desktop-app`: a desktop app; so far only proven as a local web app in the browser.
- `unreal-multiplayer-game`: a multiplayer game in Unreal Engine.
- `claude-tooling`: tools and add-ons for Claude sessions.
- `media-production`: trailers, stills and posts for a project's audience.
- `dashboard`: figures read at a glance, made once or refreshed.
- `presentation`: slides for a meeting or to send.
- `recurring-report`: a report made again on a rhythm, from daily to yearly.

## Use cases

- A local data app for your own use: the `local-data-web-app` stack.
- A small tool or a Claude Code add-on: the `claude-tooling` stack.
- A multiplayer game in Unreal Engine: the `unreal-multiplayer-game` stack.
- A report you write again each week or month: the `recurring-report` stack and the `routine` skill.
- A change to a production system: the `production-change` skill writes a gated change request and runbook.
- A security test of a web app you run: the `security-test` skill attacks a local copy only, and runs read-only checks on the live site with your OK.

## Using it, lightly

- Open the day: tell the coordinator to start the day. It proposes the order; you approve.
- Answer questions: they wait on the board under Needs you.
- Step away: tell a session you are heading out. While remote mode is on, questions go to the board, and those that block work reach your phone through Remote Control.
- Report a problem with Sinter: ask a session to write it up (`sessions.py raise`, with the `sessions` skill); you read the report and post it yourself. Sessions offer this on their own only if you said yes to contributing back at install.

## Updating and undoing

- Update: pull the new Sinter into your folder, then run the install again. It shows what would change before it changes anything.
- Every install backs up what it replaces first, and checks itself when it is done.
- Undo the last install: `sinter.py rollback`. A file you edited since is kept, and rollback names it.
- Remove Sinter: `sinter.py uninstall`. It puts your own settings back and lists what you remove yourself.
- Releases reach this repository only after a test machine has installed them cleanly.

Every command and option: [Every day](../README.md#every-day) and [Removing Sinter](../README.md#removing-sinter) in the README, and [Updating Sinter](../UPDATING.md), including [Updates are proven on one machine first](../UPDATING.md#updates-are-proven-on-one-machine-first).
