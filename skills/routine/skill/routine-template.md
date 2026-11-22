# routine.md

A routine starts as one file, routine.md. Copy the example at the end and change every value. The routine skill
checks the file and turns it into a saved routine.

## The fields at the top

All nine are needed, one per line, between the two `---` lines. Capital letters in a field's name do not matter.

- name: lowercase letters, digits and single hyphens, like `weekly-note`. The saved routine is called
  `routine-weekly-note`. It cannot hold `claude` or `anthropic`.
- purpose: one sentence on what the routine does. No `<` or `>`.
- frequency: one of daily, weekdays, weekly, monthly, quarterly, yearly, when needed.
- input: where each run's data comes from, one of connector, upload, file on my computer.
- output: what each run hands over.
- readers: who reads the output.
- owner: who looks after the routine.
- confidential: `no`. Any other answer, or none, means no routine is built: use the private-data skill for that work.
- last proven: the date of the proving run, year-month-day, like 2026-03-31.

## The sections below

- `## Steps`: numbered steps, at least one.
- `## Checks`: at least one, each on its own line: `- what is checked; fails if what a wrong result shows`. A check
  that cannot fail is refused.
- `## Proving run`: run the routine once on a real case, then one line per check: `- what is checked: pass`. Every
  check must pass.
- `## Guide`: 3 to 5 short lines telling the reader how to use the routine.

Every routine is started by hand. Do not write anything in routine.md about running on a timer or a schedule.

## Example

```markdown
---
name: weekly-note
purpose: Turns the week's sales sheet into a one-page note for the team
frequency: weekly
input: upload
output: a one-page note
readers: the sales team
owner: the sales lead
confidential: no
last proven: 2026-03-31
---

## Steps

1. Read the uploaded sales sheet.
2. Total the sales for each region.
3. Write a one-page note with the totals and the three biggest changes since last week.

## Checks

- The region totals add up to the sheet's grand total; fails if the regions sum to a different number
- The note names every region in the sheet; fails if a region in the sheet is missing from the note

## Proving run

- The region totals add up to the sheet's grand total: pass
- The note names every region in the sheet: pass

## Guide

Upload this week's sales sheet and ask for the weekly note.
The note comes back as one page you can paste into an email.
If a check fails, fix the sheet and ask again.
```
