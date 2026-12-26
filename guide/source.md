# Sinter guide

## Sinter in one page

<!-- generated: intro -->

Imagine you're building Summit Trail, a pocket guide for hikers. Design wants to know whether to label a summit in metres and feet. The question goes on the board under Needs you. While you decide, Cartography can draw the route and Accessibility can check the reading order.

Suppose you choose both units. Design can then check that the label fits on a phone and hand off the contrast check. The next person can see your decision and pick up where Design left off.

<!-- slide -->

<!-- generated: board -->

## Is it worth installing

- You can return weeks later and read the decisions and handoffs. Keeping several sessions going uses more tokens.
- You choose which optional rules to keep. Claude can miss a written instruction.
- A guard blocks costly commands such as a search across a whole drive. It needs plugins, which are unavailable in sandboxed sessions and on the web.
- You approve the plan before setup changes anything. Setup backs up what it replaces. You can preview removal with `sinter.py uninstall`.

[Is it worth installing?](../WHY.md#is-it-worth-installing) shows the checks, measured costs and limits.

## What day one gives you

- A coordinator helps divide the work. The project board shows what needs your attention.
- Plan checks from day one. Bring in the Tests role when there is a result to check. The project rules call for a full test run at milestones.
- Independent reviews cover plans and finished work, with more scrutiny where mistakes would cost more.
- You can use the same setup on another machine. Setup never reads your login or credential files.

## Skills

Each machine gets these, except where a note says otherwise. A skill is a written method Claude follows for one kind of work.

<!-- generated: skills -->
- `backup`: finds what a project could lose, plans its backup and proves a restore works.
- `catch-up`: says whether a job is still worth doing, where it stands and its next step, or drops stale work.
- `design-systems`: gives a project a shared look: colours, type, spacing and tone.
- `knowledge`: records what was learned and decided, so later sessions can find it.
- `new-project`: plans the project, its first checks and when to bring in each role.
- `private-data`: makes a stand-in for confidential data on your PC, so Claude builds on the stand-in.
- `production-change`: writes a change request and runbook for a production system, with a gate at each step.
- `project-analysis`: takes a need to a decision: requirements, a fair comparison of options, costs and a recommendation.
- `project-design`: turns a chosen option into a design across sessions, then into ordered build tasks.
- `project-report`: writes a status report on your projects for people outside the sessions.
- `project-tracker`: copies a project into a tracker such as Jira or Asana, and reports colleagues' changes.
- `redesign-page`: redesigns a page of a Dash app from a mockup, through one shared set of styles.
- `routine`: saves a task that repeats as a routine, with a check that proves each run.
- `security-test`: tests a web app you run: attack scans on a local copy only, read-only checks on the live site.
- `sessions`: shows who owns a job, helps the team pass work along and runs the coordinator.
- `stacks`: suggests languages, tools and hosting for a project, with the pros and cons of each.
- `testing`: gives a project a test map, so a change runs only the tests it can affect.
- `token-audit`: reports where tokens go and what wastes them; it changes nothing.
- `toolbox`: points a project at vetted outside tools, such as browser automation or binary analysis.
- `website`: builds or checks a public web page, with a checker run until it is clean.

## Where it runs

- Claude Code in a terminal or VS Code, on Windows, macOS or Linux, has every part, the session team included. Linux Coder workspaces do too.
- Google Antigravity can be your only tool. It gets most of the skills and rules. Its guard still needs a live check.
- Codex can be your only tool. It gets a short set of rules, the knowledge skill and a guard on costly commands.
- Pi's part comes with the Claude Code install for now. The session team needs Claude Code too, and chats in the other tools can join.
- The Claude desktop app's Code tab opens the board in a browser. We haven't verified that the coordinator plugin loads there.
- Claude chat and Claude Code on the web can use a pack of skills, without the team.
- In VS Code on Windows, open one trusted local folder. Select Sinter in the Activity Bar, then Open Workspace for the project overview.

See [Where it runs](../README.md#where-it-runs) for the features and setup steps in each place.

<!-- slide -->

<!-- generated: workspace -->

## Return to a role in VS Code

Open the trusted local folder. Without a handoff, use your tool’s session list.

1. Press Ctrl+Shift+P and run “Sinter: Continue a Role”. Choose a role and read its note. If you open a job, select Handoffs to return.
1. Confirm the previous writer has paused. Choose “Copy prompt”, then “Claude sessions” when available, or open your chat tool’s own panel.
1. Check the project and paste into the original chat or a fresh one. Permissions stay unchanged.

“Continue a past chat in a terminal…” opens a command-line picker.

## Installing

Start from the AI tool you use. In Claude Code:

1. Install Git and Claude Code. Setup tells you if Python is missing.
1. Clone Sinter into a folder you can keep. Claude Code reads the mods there every time.
1. Open Claude Code in that folder and say "set up Sinter on this machine".
1. Answer its questions one at a time, read the plan it shows, and say yes.

For [Google Antigravity](../README.md#google-antigravity), you clone the same folder and run one command. [Codex](../README.md#codex) works the same way with its own command, and [Pi](../README.md#pi) has its own steps too.

Step by step, for a machine with no session to run it: [INSTALL.md](../INSTALL.md).

## Your session team

A role is a responsibility in your project. A session is the conversation where an assistant works on it. One session at a time acts for a role. The coordinator paces the work and brings you decisions.

<!-- generated: roles -->

A handoff helps you return to the work. For Summit Trail it might say “Both units fit on a phone. Next, check the label contrast on the map.”

For a new project, choose a template or say “new project” in an empty folder. A template prepares a brief for one Coordinator. It opens no chats. A building session joins once the brief is agreed. Plan Security and Backup now. Bring them in before sensitive work or as soon as something needs protecting. Tests joins at the first checkable result. Add a Project Manager when the scope calls for one. Review the roster at the first milestone.

- In VS Code on Windows, choose “Sinter: New Project”. In Zed, press N in “Sinter: Workspace”.
- In the Sinter folder, try `python sinter.py new website` for a sample plan.
- For an existing project, run `/sessions` in Claude Code.
- You can follow the board in VS Code's side bar or open it in a browser.

## A day's work

1. Ask the coordinator for today's plan. Change the priorities or approve the order.
1. The coordinator clears each session for its tasks. What you ask in a session's own window goes ahead without waiting.
1. Sessions work through their tasks, with the checks and reviews described under [What day one gives you](#what-day-one-gives-you).
1. Look under Needs you for decisions. Answer in the session that asked. Other work can carry on.
1. When you say the day is done, the coordinator closes it. The roadmap page shows what finished.

<!-- slide -->

<!-- generated: roadmap -->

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
- After an update, preview the changes with `sinter.py rollback`. Use `sinter.py rollback --apply` to undo that update. It keeps files you edited since and names them.
- Preview removal with `sinter.py uninstall`. Review the plan and the items you need to remove yourself. Run `sinter.py uninstall --apply` to carry it out.
- Releases reach this repository only after a test machine has installed them cleanly.

Every command and option: [Every day](../README.md#every-day) and [Removing Sinter](../README.md#removing-sinter) in the README, and [Updating Sinter](../UPDATING.md), including [Updates are proven on one machine first](../UPDATING.md#updates-are-proven-on-one-machine-first).
