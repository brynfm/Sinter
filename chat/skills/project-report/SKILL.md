# project-report: a project's or the portfolio's status, from the user's figures

Read-only: it writes a report, changes nothing else, on request only. Shape: `<skill folder>/report-template.md`
(`<skill folder>` = the folder this file was read from); the user's own template, if they name one, binds instead:
its sections, labels and file name.

## Input

The user's figures, a table or CSV. Nothing is looked up or invented; a missing field is asked for once, then marked
unknown.

- Project line, one per project: `project`, `start`, `due`, `due_reason`, `last_report`.
- Task rows, one per task: `project` (when there are several projects), `task`, `state` (todo, doing, done, held or
  blocked), `owner`, `done_on`, `note`. Leave dropped tasks out of the rows: they count nowhere.

## Rules

- Numbers are copied or counted from the user's rows, never rounded differently or estimated. Every task counts one.
  Percent done = done tasks / all tasks, whole percent rounded down, shown with both counts. Held and blocked tasks
  count, and are not done. Share of time gone = (today - start) / (due - start), kept between 0 and 1; start equal to
  due: 0 before that day, 1 from it.
- No effort, no estimate, no ETA, no task dates beyond `done_on`: the project's start and due, with its reason, are
  the only plan dates.
- State is derived from the rows, never taken on trust, in this order: no tasks -> no tasks yet; all counted tasks
  done -> done; no `due` -> no date; today past `due` -> late;
  share of time gone (start to due) ahead of the share done by more than 20 points -> at risk; else on track. At risk
  or late: say why in numbers (time gone against done). Colours or emoji only when the user's template maps them.
- Honest: new tasks lower the percent; say "scope grew" with the counts against the previous report's `Progress:`
  line, never hide it. A rise in done larger than the rows with a `done_on` in the period: work done earlier, say so.

## Steps

1. **Scope.** One project or several (the portfolio shape); the reader, if said. Check the figures add up: every row
   has a task and a known state; list what is missing.
2. **Period.** From `last_report` to today; empty = the first report, "to date".
3. **Write** to the shape. Done in the period: rows with a `done_on` in it. In progress: `doing` rows. Risks and
   blockers: `held` and `blocked` rows with their `note`, and the state's reason. Waiting on: from `note`, a person
   (a decision, an answer) split from another team; an unclear note goes under a person, marked unclear. Decisions
   needed: the person waits first, then the notes and the user, each with a recommendation. Portfolio: projects
   counted by state and both waiting lists. Then the humanizer skill's pass on the prose (embedded mode), where
   installed: numbers, labels and the template's sections stay. Language: the one the user
   writes in, the template's headings translated; humanizer only on English prose: another language skips it, and
   the recap says so.
4. **Recap**: the headline and the paste-ready text. Post it elsewhere (a tracker, a chat channel, an email) only on
   the user's word, the text shown first.

## In chat

The figures arrive pasted or as an uploaded CSV or sheet. The previous report, or its `Progress:` line, arrives too;
without it, say the scope comparison is unavailable. Save the report as a download in the outputs folder
(`<date>-status.md`; several projects: `<date>-portfolio.md`), and give the headline in the reply.

## In Claude Code

The figures come from a repo file the user names. The previous report file is the latest one in `docs/reports/`: read
its `Progress:` line for the scope comparison. Save the report to `docs/reports/<date>-status.md` (several projects:
`<date>-portfolio.md`; a second report the same day: suffix `-2`). Commit it by pathspec on the user's word, and push
the working branch.
