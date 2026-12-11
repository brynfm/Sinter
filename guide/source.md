# Sinter guide

## Sinter in one page

<!-- generated: intro -->

Sinter is for people who run Claude Code on real projects and want work proven by checks that ran. It also suits you if you would rather split a project across several Claude sessions than keep one long chat, and if you want to read an install before it runs and be able to undo it.

## Is it worth installing

<!-- generated: worth -->

## What day one gives you

<!-- generated: gives -->

<!-- slide -->

<!-- generated: contents -->

<!-- slide -->

The skills each machine gets. A skill is a written method Claude follows for one kind of work; the text beside each name is the description Claude reads when it decides whether the skill fits.

<!-- generated: skills -->

## Where it runs

<!-- generated: runs -->

## Installing

<!-- generated: install -->

<!-- slide -->

An AI agent asked to install Sinter for you follows the rules in `README.md`, "For an AI agent asked to install Sinter".

## Your session team

A session is one Claude Code conversation. With Sinter, a project runs as a set of them, one per part, and the coordinator passes work between them.

The core roles:

<!-- generated: roles -->

Jobs, decisions and handovers are recorded, so work carries over a restart or a new chat.

<!-- slide -->

<!-- generated: using -->

## A day's work

1. You open the day in the coordinator's window: it proposes what to work on and in what order, and you say yes or change it.
1. The coordinator clears each session for its tasks. Work the coordinator hands a session starts when `sessions.py go` says go; what you ask in a session's own window goes ahead.
1. Sessions work through their tasks, with the checks and reviews described under [Is it worth installing](#is-it-worth-installing).
1. Anything only you can decide lands on the board under Needs you. Answer it there or in that session's window; the rest of the work carries on.
1. When you say the day is done, the coordinator closes it. The roadmap page shows what finished.

## Project types

The `new-project` skill sets a project up from its first day. The `stacks` skill suggests the languages and tools, grouped by kind of project:

<!-- generated: types -->

<!-- slide -->

How proven each stack is:

<!-- generated: statuses -->

## Use cases

- A multiplayer game in Unreal: the `unreal-multiplayer-game` stack.
- A local data app for your own use: the `local-data-web-app` stack.
- A small tool or a Claude Code add-on: the `claude-tooling` stack.
- A report you write again each week or month: the `recurring-report` stack and the `routine` skill.
- A change to a production system at work: the `production-change` skill writes a gated change request and runbook.
- A security test of a web app you run: the `security-test` skill attacks a local copy only, and runs read-only checks on the live site with your OK.

## Using it, lightly

- Open the day: tell the coordinator to start the day. It proposes the order; you approve.
- Answer questions: they wait on the board under Needs you.
- Step away: tell a session you are heading out. While remote mode is on, questions go to the board, and those that block work reach your phone through Remote Control.
- Report a problem with Sinter: a session with the `sessions` skill writes it up with `sessions.py raise`; you read the report and post it yourself.

## Updating and undoing

<!-- generated: daily -->
