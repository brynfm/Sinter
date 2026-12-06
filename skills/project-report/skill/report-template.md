# <Project>: status <date>

Project: p<id> · Lead: <session, or no lead> · Period: <from> to <to> (first report: to date) · State: <state>
Reported: <UTC stamp>
Progress: <done>/<counted>; analysis <d>/<c> · design <d>/<c> · build <d>/<c> · rollout <d>/<c> · other <d>/<c>

> Built-in shape (Sinter project-report). The `Reported:` and `Progress:` lines keep this fixed form: the next report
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
By state: on track <n> · at risk <n> · late <n> · no date <n> · no tasks yet <n>

> Counts of the open projects by the export's `state`; a state with no project is left out.

| Project | lead | state | % (done/counted) | phase now | due (reason) | top risk |
|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |

## Needs attention

> One line each: late, at risk, no date, no tasks yet.

## Waiting on a person

| Task (j<id>) | project | waiting since | ask id |
|---|---|---|---|
|  |  |  |  |

> Open jobs' `waiting_on` items with `kind` `user`: a decision or answer only a person gives. Ask id: the item's
> `ask`, blank when null; what is needed comes from the job's title and the docs, never quoted ask text (none is
> exported). `since` null: "unknown". None: leave the section out.

## Waiting on a session or team

| Task (j<id>) | project | waiting on | since |
|---|---|---|---|
|  |  |  |  |

> Items with `kind` `session` or `blocked`. Waiting on: the session's `name`, "unnamed session" when null; a `blocked`
> item: "blocked". `since` null: "unknown". None: leave the section out.
