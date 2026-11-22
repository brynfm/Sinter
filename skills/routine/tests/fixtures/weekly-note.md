---
name: weekly-note
purpose: Turns the week's sales sheet into a one-page note for the team
frequency: weekly
input: upload
output: a one-page note
readers: the sales team
owner: the sales lead
confidential: no
last proven: 2026-11-20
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
