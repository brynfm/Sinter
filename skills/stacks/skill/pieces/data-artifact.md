---
name: data-artifact
kind: piece
realm: office
status: suggested
proven_by:
description: Data artifact: Claude's interactive dashboard type, shared by link; the default when the data is not confidential and readers have Claude.
---

## Pick it when

- Data not confidential; shared by link; readers have Claude; the data may live on Claude's side.

## Pros

- Fastest: built and changed in conversation.
- Interactive: filters and charts with no work on the reader's side.

## Cons

- The data lives on Claude's side: never for confidential data.
- Readers need Claude access; no use offline.
- Not on every surface: the dashboard stack's Fallback.

## Lessons

None yet.

## Proven by

Not yet used by a project of the user's.

## Instead

- `excel-workbook`: readers in Excel, or confidential data.
- Hand HTML page: one self-contained file that opens with no account.
