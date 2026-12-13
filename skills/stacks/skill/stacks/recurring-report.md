---
name: recurring-report
kind: stack
realm: office
status: suggested
proven_by:
description: A report or note made again on a rhythm, daily to yearly: the routine skill saves the steps and checks; a Docs artifact by default, a Data artifact or an Excel workbook when the reader needs figures.
---

## Pick it when

- A report or note is made again on a rhythm (daily to yearly), same job each time, new input each time.
- The `routine` skill carries the repeat: saved steps, a check that fails on a wrong result, one proving run. Started by hand each time.
- Docs artifact: the default output. Text a person reads, not confidential.
- Data artifact: the readers want figures at a glance, not confidential. Same choice as the dashboard stack.
- Excel workbook: readers filter in Excel themselves.
- Fallback: an artifact type missing on the account -> an Excel workbook, or the text in the chat reply.

## Not for

- Confidential data: no routine is built; the `private-data` skill does the one-off work. Confidential routines come later (gap below).
- A one-off report: no routine; figures: the [dashboard](dashboard.md) stack; slides: the [presentation](presentation.md) stack; plain text: a Docs artifact made once.
- A report that must start by itself on a schedule: a gap (below).

## Pieces

- [docs-artifact](../pieces/docs-artifact.md): the default output; text a person reads.
- [data-artifact](../pieces/data-artifact.md): figures at a glance, not confidential.
- [excel-workbook](../pieces/excel-workbook.md): readers in Excel.

## Roles

- report owner (suggested): keeps the report routine, files and notes together. Use one chat Project per output so another report starts in its own Project.

## Tools

- `routine` skill (suggested): turns the repeated task into a saved routine with its checks.
- private-data skill (suggested): confidential input -> no routine; a stand-in for the one-off work.
- built-in xlsx skill (suggested): the Excel workbook.
- Docs artifact (suggested): the default output type.

## Proven by

Not yet used by a project of the user's. Added 2026-11-22 with the `routine` skill.

## Gaps

- Confidential routines (stage 2 of the routines work): not built; today no routine, one-off work through the `private-data` skill.
- Scheduling (stage 4): every routine starts by hand; a `cowork-schedule` piece comes with it.
