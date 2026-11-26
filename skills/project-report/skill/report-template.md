# <Project>: status <date>

Project: p<id> · Lead: <session, or no lead> · Period: <from> to <to> (first report: to date) · State: <state>
Reported: <UTC stamp>
Progress: <done>/<counted>; analysis <d>/<c> · design <d>/<c> · build <d>/<c> · rollout <d>/<c> · other <d>/<c>

> Built-in shape (CIDE project-report). The `Reported:` and `Progress:` lines keep this fixed form: the next report
> reads them. `Reported:` is the export's `as_of`. Phases with no task are left out of the Progress line. No effort,
> no estimate, no ETA, no task dates.

## Headline

> At most three sentences: the state, the percent done, the due date and its reason, and the one thing that needs
> attention.

## Progress

> <percent>% done (<done> of <counted> tasks) · <elapsed>% of time gone · due <due> (<reason>), <n> days left. A
> phases table (phase, done, counted). Scope: counted against the previous report's ("24 -> 31: scope grew").

## Changes to the plan

> History rows in the period that change the due date, start, name or lead, each with its reason. None: leave the
> section out.

## Done in the period

> Jobs with `closed_how` done and `closed_at` in the period, each as `<title> (j<id>)`, by phase; change outcomes from
> `rollout.md`. Dropped
> and merged tasks: none.

## In progress

| Task | owner | phase | waiting on |
|---|---|---|---|
|  |  |  |  |

> Open tasks; waiting on = the `after` entries still open, with their owner and stage.

## Risks and blockers

| Risk or blocker | impact | what is being done |
|---|---|---|
|  |  |  |

> Held tasks and what they wait on, blocker rows, parked design items, backed-out changes, the date check's reason.

## Decisions needed

| Decision | context | recommendation |
|---|---|---|
|  |  |  |

## Next

> The open tasks not held, at most five.

---

# Portfolio: status <date> (the portfolio shape)

Reported: <UTC stamp>

| Project | lead | state | % (done/counted) | phase now | due (reason) | top risk |
|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |

## Needs attention

> One line each: late, at risk, no date, no tasks yet.
