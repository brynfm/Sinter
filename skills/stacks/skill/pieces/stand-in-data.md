---
name: stand-in-data
kind: piece
realm: office
status: suggested
proven_by:
description: Confidential data: the private-data skill makes a stand-in on the user's PC; Claude builds on it, the user swaps the real rows in locally.
---

## Pick it when

- The data is confidential, or nobody has said it is not: the `private-data` skill first, before any file is asked for.

## Pros

- Real rows never reach Claude: no upload, no AI run on them.
- Same sheets, headings and column kinds as the real file: what is built on the stand-in fits the real rows.

## Cons

- The last step is the user's, locally: paste the real rows and refresh, or type the real values in a deck.
- Every value is made up: no conclusion is drawn from the stand-in's figures.

## Lessons

None yet.

## Proven by

Not yet used by a project of the user's.

## Instead

- Upload the real file: only when it is not confidential.
- The columns described by hand: no file read; error-prone (names, kinds and empty cells guessed).
