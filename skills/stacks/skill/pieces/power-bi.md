---
name: power-bi
kind: piece
realm: office
status: suggested
proven_by:
description: Power BI, advice only: a large or live source, many viewers, row-level access; the org's owners build and host it, Claude builds nothing.
---

## Pick it when

- Source large or live, many viewers, row-level access per viewer.
- Claude advises and builds nothing: the data model, measures and layout in words; the org's Power BI owners build, host and license it.

## Pros

- Scheduled refresh from the live source; access per row and per viewer.
- Scales past what a workbook or an artifact holds.

## Cons

- Licences, a data gateway and an owner on the org's side.
- Nothing to test here: advice is unchecked until the org's owners build it.

## Lessons

None yet.

## Proven by

Not yet used by a project of the user's.

## Instead

- `excel-workbook`: few viewers; a copy per refresh is fine.
- `data-artifact`: not confidential, readers have Claude.
