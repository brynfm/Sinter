# Sinter guide

## Sinter in one page

<!-- generated: intro -->

Sinter is for people who run Claude Code on real projects and want work proven by checks that ran. It also suits you if you would rather split a project across several Claude sessions than keep one long chat, and if you want to read an install before it runs and be able to undo it.

This page walks through what you get, how a day with Sinter goes, and what it costs. Every list and figure on it is copied from Sinter's own files when the page is built, so it says what this copy of Sinter does today.

## Is it worth installing

Start here if you are deciding. Each claim names the file that makes it true, so you can check it yourself.

<!-- generated: worth -->

## What day one gives you

<!-- generated: gives -->

<!-- slide -->

What the folder holds:

<!-- generated: contents -->

<!-- slide -->

The skills each machine gets. A skill is a written method Claude follows for one kind of work; the text beside each name is the description Claude reads when it decides whether the skill fits.

<!-- generated: skills -->

## Where it runs

<!-- generated: runs -->

## Installing

<!-- generated: install -->

The full steps, including machines with no session to run them, are in [INSTALL.md](../INSTALL.md). An AI agent asked to install Sinter for you follows the rules in `README.md`, "For an AI agent asked to install Sinter".

## Your session team

A session is one Claude Code conversation. With Sinter, a project runs as a set of them, one per part: each keeps its own context, so a long job on one part does not fill another part's context.

One session is the coordinator. It keeps the board, paces what runs today and passes work between the others. The board shows every session, what it is doing, and what is waiting on you.

A new project starts with these core roles, unless you decline one:

<!-- generated: roles -->

The rest are part sessions named after what they own, such as the game's networking or the web front end. Jobs, decisions and handovers are recorded, so work carries over a restart or a new chat.

<!-- slide -->

<!-- generated: using -->

## A day's work

1. You open the day in the coordinator's window: it proposes what to work on and in what order, and you say yes or change it.
1. The coordinator clears each session for its tasks. A session starts work only when `sessions.py go` says go.
1. Sessions build, review each other's work and run the tests a change can affect. The whole suite runs at milestones, such as the end of a plan or before a merge.
1. Anything only you can decide lands on the board under Needs you. Answer it there or in that session's window; the rest of the work carries on.
1. At the end, the coordinator closes the day and the board shows what finished.

## Project types

The `new-project` skill sets a project up from its first day: checks first, then the sessions its kind of work needs. The `stacks` skill suggests the languages and tools, grouped by kind of project:

<!-- generated: types -->

<!-- slide -->

How proven each stack is:

<!-- generated: statuses -->

## Use cases

- A multiplayer game in Unreal: the `unreal-multiplayer-game` stack, with sessions for gameplay, networking and content, while the `testing` skill runs only the tests each change can affect.
- A local data app for your own use: the `local-data-web-app` stack, a Python app in your browser with no build chain.
- A small tool or a Claude Code add-on: the `claude-tooling` stack.
- A report you write again each week or month: the `recurring-report` stack and the `routine` skill.
- A change to a production system at work: the `production-change` skill writes a gated change request and runbook.
- A security check of a site you run: the `security-test` skill.

## Using it, lightly

- Start a project: open Claude Code in an empty folder and say "new project". In a project that already exists, run `sessions` (the slash command) to set it up.
- Open the day: tell the coordinator to start the day. It proposes the order; you approve.
- Answer questions: they wait on the board under Needs you.
- Step away: tell a session you are heading out. While remote mode is on, questions go to the board, and those that block work reach your phone through Remote Control.
- Report a problem with Sinter: any session can write it up with `sessions.py raise`; you read the report and post it yourself.

## Updating and undoing

<!-- generated: daily -->
