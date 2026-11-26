---
name: decision-records
kind: piece
realm: any
status: proven
proven_by: data web app, game project, trainer web app, infrastructure-as-code project
description: Numbered decision records with considered options, including "not building X"; or doctrine + evidence.
---

## Pick it when

- Every project: Claude re-reads why, not the user; stops re-litigating settled choices.

## Pros

- Status + "Considered options" per record: reasons survive compaction and new sessions.
- "Not building X" recorded -> reviews stop re-suggesting it.
- A deferral names its reopening trigger (a second consumer, an incident against a stated assumption) -> reviews
  check the trigger instead of re-arguing the decision.
- One file per decision, number + slug stating the decision in words ("defer ...", "X not Y"): found by listing the
  folder or grepping slugs; rule files cite the number next to the mechanism it governs.
- Domain glossary with avoided terms keeps names consistent.

## Cons

- Records to keep current; superseded ones must say so.
- Grows large (158 records, a data web app, 2026-10-21): needs an index. A hand-kept index drifts well before
  that (stopped at 21 of 48 records, an infrastructure-as-code project, 2026-11).

## Lessons

- Reviews kept re-suggesting rejected ideas -> record "not building X" as a decision (a data web app, by 2026-10).
- Whole-topic rule files loaded on any matching file: ~72k tokens per agent context -> one section per file, loaded when a file it names opens; one-line index always loaded; layout check guards it (a game project, 2026-10).
- Rules wrong three times, confident conclusions from correct observations -> grade evidence on capture: one measurement stays a measurement; a rule needs a mechanism (a game project, by 2026-10).
- Each addition to an always-loaded file taxes every session -> add only what prevents a mistake no session could otherwise detect; rest to its area's section (a game project, by 2026-10).
- Doctrine drifts -> periodic audit quotes contradictions and broken citations; script checks cited paths and names (a game project, by 2026-10).
- Hand-kept index table lagged the records by half -> generate the index (number, slug, status line) from the files,
  untried there (an infrastructure-as-code project, 2026-11).
- Status line carried rollout progress ("accepted; build pending") -> Status holds the decision state only; delivery
  state goes to the open-items list or tracker (an infrastructure-as-code project, 2026-11).
- A record superseded in part kept "Accepted"; a slug grep or index row did not show it -> banner at the top
  ("Superseded in part by NNNN" / "Amended by NNNN", dated; banners accumulate), the Status line and the index row
  show it, the newer record names the older in "Relates to" (an infrastructure-as-code project, 2026-11).
- Two parallel sessions each took "the next number": one number used twice -> number bands per workstream (works,
  leaves unused numbers) or a claim-number step before writing, untried (an infrastructure-as-code project, 2026-11).
- A record superseding a rule-file entry or restating an architecture doc left two sources disagreeing when the other
  was not updated -> the record lands with the edit to the rule or doc it changes, untried (an infrastructure-as-code
  project, 2026-11).
- No template: status and date uneven across one repo's records -> a short template per repo (title + number;
  Status, Date, Deciders as roles, Relates to; Context; Decision; Options considered; Consequences; reopening trigger
  for a deferral) (an infrastructure-as-code project, 2026-11).
- Decisions on one topic split across two repos -> each repo's rule file names the other's records, or one search
  covers both (an infrastructure-as-code project, 2026-11).

## Proven by

- A data web app: numbered records with status + considered options, glossary `CONTEXT.md`; 158 records (2026-10-21).
- A game project: doctrine (rules) + evidence docs (proof); since 2026-08.
- A trainer web app: decisions table in its spec + carried-findings notes between plans; 2026-08.
- An infrastructure-as-code project (two repos): ~60 records, one file each, Status/Date/Deciders/Relates to header,
  options considered in nearly every record, deferrals with triggers; since 2026-06.

## Instead

- Commit messages only: not found when choosing; kept for history.
