# <Project>: status <date>

Project: <name> · Period: <from> to <to> (first report: to date) · State: <state>
Reported: <UTC stamp>
Progress: <done>/<counted>

> Built-in shape (CIDE project-report). The `Reported:` and `Progress:` lines keep this fixed form: the next report
> reads them. No effort, no estimate, no ETA, no task dates beyond `done_on`.

## Headline

> At most three sentences: the state, the percent done, the due date and its reason, and the one thing that needs
> attention.

## Progress

> <percent>% done (<done> of <counted> tasks) · <elapsed>% of time gone · due <due> (<reason>), <n> days left. Scope:
> counted against the previous report's ("24 -> 31: scope grew").

## Done in the period

> Rows with a `done_on` in the period. None: say none.

## In progress

| Task | owner | note |
|---|---|---|
|  |  |  |

> The `doing` rows.

## Risks and blockers

| Risk or blocker | impact | what is being done |
|---|---|---|
|  |  |  |

> `held` and `blocked` rows with their notes, and the state's reason.

## Decisions needed

| Decision | context | recommendation |
|---|---|---|
|  |  |  |

## Next

> The open tasks not held or blocked, at most five.

---

# Portfolio: status <date> (the portfolio shape)

Reported: <UTC stamp>

| Project | state | % (done/counted) | due (reason) | top risk |
|---|---|---|---|---|
|  |  |  |  |  |

## Needs attention

> One line each: late, at risk, no date, no tasks yet.
