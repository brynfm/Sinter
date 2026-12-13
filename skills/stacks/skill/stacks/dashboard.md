---
name: dashboard
kind: stack
realm: office
status: suggested
proven_by:
description: Figures read at a glance from a table, once or on a refresh: a Data artifact by default; an Excel workbook when readers filter or the data is confidential.
---

## Pick it when

- People read figures from a table at a glance, once or on a refresh.
- Data artifact: the default. Data not confidential, readers have Claude, the data may live on Claude's side.
- Excel workbook: readers filter in Excel themselves; or the data is confidential -> built on the stand-in, real rows pasted in locally by the user. Travels with its data.
- Hand HTML page (one self-contained file): must open with no account. Confidential with no Excel work -> the offline HTML dashboard, a gap (below).
- Power BI: advice only. Source large or live, many viewers, row-level access.
- Fallback: Data artifact missing on the account -> an Excel workbook or a plain HTML page.

## Not for

- A site's public pages: the website skill.
- Figures watched as they change (live monitoring).

## Pieces

- [data-artifact](../pieces/data-artifact.md): the default; not confidential, shared by link.
- [excel-workbook](../pieces/excel-workbook.md): readers in Excel, or confidential data today.
- [power-bi](../pieces/power-bi.md): advice only; large or live source, many viewers.
- [stand-in-data](../pieces/stand-in-data.md): confidential data, before any other piece.

## Roles

- dashboard author (suggested): keeps the dashboard files, notes and stand-in together. Use one chat Project per output so the next dashboard starts in its own Project.

## Tools

- private-data skill (suggested): confidential data -> a stand-in first; the real rows never reach Claude.
- built-in xlsx skill (suggested): the Excel workbook.
- website skill (suggested): a hand HTML page's checks.
- Data artifact (suggested): the default dashboard type.

## Proven by

Not yet used by a project of the user's. Added 2026-11-12 with the private-data skill.

## Gaps

- Confidential data with no Excel work: the offline HTML dashboard (one file that reads the real workbook in the user's browser, no upload). Not built yet.
