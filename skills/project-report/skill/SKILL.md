---
name: project-report
description: Write a status report on a project, or on every open project, for people outside the sessions - a boss, a team - from CIDE's own numbers - state, % done by task count, phases, the due date and its reason, done since the last report, in progress, held and blocked work, decisions needed, next. Use for "status report", "how is p<id> going", "weekly update for my boss", "all projects". Not for pushing a project into Asana or another tracker (project-tracker).
---

# project-report: a project's or the portfolio's status, from the numbers

Read-only on every project: any session runs it, on request only; never `go`. Spec: CIDE
`docs/2026-10-17-project-report-and-tracker-design.md`. Built-in shape: `report-template.md`.

## Rules

- Numbers are copied from `project p<id> --json`, never recomputed or rounded differently. Every task counts one.
- No effort, no estimate, no ETA, no task dates, anywhere: the project's start and due, with its reason, are the
  only dates. Dropped and merged tasks appear nowhere.
- State is the date check's word: on track, at risk, late, no date, no tasks yet, done or dropped. Colours or emoji
  only when the house template maps them. At risk or late: say why in numbers (time gone against done).
- Honest: new tasks lower the percent; say "scope grew" with the counts, never hide it.

## Steps

1. **Scope.** One project (`p<id>`) or the portfolio; the reader if said. The house template:
   `<workspace>/.claude/templates/report.md`, the template itself or a pointer file `template: <path>`; its sections,
   labels, colours and file name bind. Absent: `report-template.md`.
2. **Facts.** `project p<id> --json`; the portfolio: `projects --json`, then `project p<id> --json` for each open one.
   The docs folder (`docs`, resolved against the workspace root, the folder holding `.claude/rules/sessions.md`,
   never the current directory): the analysis (its decision, decisions asked), the design (open decisions, parked
   items), `rollout.md` (changes and outcomes), the earlier reports.
3. **Period.** From the previous report's `Reported:` stamp (UTC) to now. The first report covers "to date": a task
   linked after it closed counts, so a period from the project's start would disagree with the percent.
4. **Write** to the shape. Scope: the previous report's `Progress:` line against this one, both numbers
   ("done 5 -> 7, counted 24 -> 31: scope grew"); a done rise larger than the tasks listed as done is work done
   earlier and linked in the period: say so. Changes to the plan: history rows in the period that change the due
   date, start, name or lead, or reopened it, with the reason (`due 2027-03-01 -> 2027-04-15 (hardware late)`). A
   project with no lead: the header says no lead. Waiting on: a task's `after` entries still open, with
   owner and stage. Risks: held tasks, blockers, parked design items, backed-out changes, the date check's reason,
   each with what is being done. Decisions needed: from the docs and the user, each with a recommendation.
   Then the humanizer skill on its prose (embedded mode): numbers, ids, labels and the template's sections stay.
   Language: the `language` setting's (none = English), the template's headings translated; humanizer only on
   English prose: another language skips it, and the recap says so.
5. **Save**: `<project docs>/reports/<date>-status.md`; the portfolio: `docs/reports/<date>-portfolio.md` in the
   workspace root when it is a git repo, else ask once where. A second report the same day: suffix `-2`. No docs
   folder: propose one (`project p<id> --docs <folder>`, the lead's to set), or print only.
6. **Recap**: the path, the headline, the paste-ready text. Post it through a connected tool (an Asana project status
   update, a chat channel, an email) only on the user's word, the text shown first.
