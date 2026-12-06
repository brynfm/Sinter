---
name: project-report
description: Write a status report on one or every open project for people outside the sessions (a boss, a team) from Sinter's numbers - state, % done, due date, done since last, in progress, blocked, decisions, next. Use for "status report", "how is p<id> going", "weekly update for my boss", "all projects".
---

# project-report: a project's or the portfolio's status, from the numbers

Not for pushing a project into Asana or another tracker (project-tracker).

Read-only on every project: any session runs it, on request only; never `go`.
Built-in shape: `report-template.md`.

## Rules

- Numbers (`percent`, `done`, `counted`, `phases`, `state`) are copied from the export, never recomputed or rounded
  differently; field names as `skills/sessions/skill/export.md` spells them. Every task counts one.
- No effort, no estimate, no ETA, no task dates, anywhere: the project's start and due, with its reason, are the
  only dates. Dropped and merged tasks (`counted` false) appear nowhere.
- State is the export's `state`: on track, at risk, late, no date, no tasks yet, done or dropped. Colours or emoji
  only when the house template maps them. At risk or late: say why in numbers (time gone against done).
- Honest: new tasks lower the percent; say "scope grew" with the counts, never hide it.

## Steps

1. **Scope.** One project (`p<id>`) or the portfolio; the reader if said. The house template:
   `<workspace>/.claude/templates/report.md`, the template itself or a pointer file `template: <path>`; its sections,
   labels, colours and file name bind. Absent: `report-template.md`.
2. **Facts.** One project: `export --json --project p<id>`; the portfolio: `export --json` (one call: every project
   and job; the portfolio covers only projects with `closed_how` null). Exit code first: not 0 = `{"error"}`, never
   parsed (2 can be busy: retry). Add `--with-text` only for `due_why`, `docs` and project history `change`; job
   `text` and history `note` never reach the report. A project's tasks = `jobs` with `project` = its `id` and
   `counted` true. An `after` id missing from `jobs` (a filtered export): look it up in a plain `export --json`.
   Not exported, derived as export.md's "Left out" says: elapsed % = whole percent of `start` to `due` gone at the
   local date of `as_of`, kept 0 to 100 (start = due: 0 before that day, 100 from it); days left = `due` minus that
   date; with no `due`, elapsed % and days left are left out (state: no date); held = an open job with an open job in
   `after`.
   The docs folder (`docs`, resolved against the workspace root, the folder holding `.claude/rules/sessions.md`,
   never the current directory): the analysis (its decision, decisions asked), the design (open decisions, parked
   items), `rollout.md` (changes and outcomes), the earlier reports.
3. **Period.** `Reported:` = the plain call's `as_of` (UTC). Period = the previous report's `Reported:` stamp to
   now. The
   next report also runs the same scope with `--since <previous Reported: stamp minus 60 s>` (export.md's margin):
   read only for "done since last report" = jobs with `closed_how` done and `closed_at` at or after (previous
   `Reported:` stamp minus 60 s), leaving out any job already listed as done in the previous report; dedupe by job
   id: each done task is written as `<title> (j<id>)` (step 4), and the next report matches the previous report's
   Done section by those ids. Everything else (in progress, waiting on, numbers) comes from the plain call: `--since`
   lists only jobs with an event. The first report covers "to date", no `--since`: a task linked after it closed
   counts, so a period from the project's start would disagree with the percent.
4. **Write** to the shape. Scope: the previous report's `Progress:` line against this one, both numbers
   ("done 5 -> 7, counted 24 -> 31: scope grew"); a done rise larger than the tasks listed as done is work done
   earlier and linked in the period: say so. Done in the period: each done task as `<title> (j<id>)`. Changes to the
   plan: project `history` entries with `at` in the period that change the due date, start, name or lead, or reopened it, with the reason
   (`due 2027-03-01 -> 2027-04-15 (hardware late)`). A project with `lead` null: the header says no lead. Waiting on:
   a task's `after` jobs still open (`closed_at` null), with their `owner` and `stage`. Risks: held tasks, blockers,
   parked design items, backed-out changes, the date check's reason, each with what is being done. Decisions needed:
   the `kind` `user` items first, then the docs and the user, each with a recommendation. Waiting on a person =
   `waiting_on` items with `kind` `user`; on a session or team = `kind` `session` (its `name`) or `blocked`; each
   with its job, project, `since` and `ask` id, never ask text (not exported). One project: its `session` and
   `blocked` items go in Risks. Portfolio: projects counted by `state` and both waiting lists, from its projects'
   jobs only.
   Then the humanizer skill on its prose (embedded mode): numbers, ids, labels and the template's sections stay.
   Language: the `language` setting's (none = English), the template's headings translated; humanizer only on
   English prose: another language skips it, and the recap says so.
5. **Save**: `<project docs>/reports/<date>-status.md`; the portfolio: `docs/reports/<date>-portfolio.md` in the
   workspace root when it is a git repo, else ask once where. A second report the same day: suffix `-2`. No docs
   folder: propose one (`project p<id> --docs <folder>`, the lead's to set), or print only.
6. **Recap**: the path, the headline, the paste-ready text. Post it through a connected tool (an Asana project status
   update, a chat channel, an email) only on the user's word, the text shown first.
