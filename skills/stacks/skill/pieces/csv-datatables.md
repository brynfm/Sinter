---
name: csv-datatables
kind: piece
realm: game
status: proven
proven_by: game project
description: Game tuning in CSV-backed DataTables or .ini, never binary assets: diffable, tunable in conversation.
---

## Pick it when

- Any tunable number in an Unreal game: stats, movement, tuning values.

## Pros

- Text: diffable, reviewable, editable by Claude in conversation.
- One source per value; docs name the row and column, never copy the number.

## Cons

- CSV schema must match the row struct; import step on change.

## Lessons

None recorded.

## Proven by

- A game project: game-data tables; since 2026-08.

## Instead

- Data Assets, Blueprint defaults: rejected; binary, invisible, untunable in conversation.
