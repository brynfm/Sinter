# project-report: a project's or the portfolio's status, from the user's figures

Read-only: it writes a report, changes nothing else, on request only. Shape: `<skill folder>/report-template.md`
(`<skill folder>` = the folder this file was read from); the user's own template, if they name one, binds instead:
its sections, labels and file name.

## Input

The user's figures, a table or CSV. Nothing is looked up or invented; a missing field is asked for once, then marked
unknown.

- Project line, one per project: `project`, `start`, `due`, `due_reason`, `last_report`.
- Task rows, one per task: `task`, `state` (todo, doing, done, held or blocked), `owner`, `done_on`, `note`.

## Rules

- Numbers are copied or counted from the user's rows, never rounded differently or estimated. Every task counts one.
  Percent done = done tasks / all tasks, whole percent, shown with both counts.
- No effort, no estimate, no ETA, no task dates beyond `done_on`: the project's start and due, with its reason, are
  the only plan dates.
- State, in this order: no tasks -> no tasks yet; all done -> done; no `due` -> no date; today past `due` -> late;
  share of time gone (start to due) ahead of the share done by more than 20 points -> at risk; else on track. At risk
  or late: say why in numbers (time gone against done). Colours or emoji only when the user's template maps them.
- Honest: new tasks lower the percent; say "scope grew" with the counts against the previous report's `Progress:`
  line, never hide it. A rise in done larger than the rows with a `done_on` in the period: work done earlier, say so.

## Steps

1. **Scope.** One project or several (the portfolio shape); the reader, if said. Check the figures add up: every row
   has a task and a known state; list what is missing.
2. **Period.** From `last_report` to today; empty = the first report, "to date".
3. **Write** to the shape. Done in the period: rows with a `done_on` in it. In progress: `doing` rows. Risks and
   blockers: `held` and `blocked` rows with their `note`, and the state's reason. Waiting on: from `note`. Decisions
   needed: from the notes and the user, each with a recommendation. Then the humanizer skill on the prose (embedded
   mode): numbers, labels and the template's sections stay.
4. **Recap**: the headline and the paste-ready text. Post it elsewhere (a tracker, a chat channel, an email) only on
   the user's word, the text shown first.

## In chat

The figures arrive pasted or as an uploaded CSV or sheet. Save the report as a download in the outputs folder
(`<date>-status.md`; several projects: `<date>-portfolio.md`), and give the headline in the reply.

## In Claude Code

The figures come from a repo file the user names. Save the report to `docs/reports/<date>-status.md` (several
projects: `<date>-portfolio.md`; a second report the same day: suffix `-2`) and read the earlier reports in that folder
for the previous `Progress:` line. Commit it by pathspec on the user's word, and push the working branch.
