# Projects

A project: a delivery date and why (an audit, a hardware delivery), and the tasks (jobs, `j<id>`) from any session
that count toward it. No effort, no estimates, no per-task dates: progress is tasks done of tasks counted.

## Commands

- `project new "<name>" --due YYYY-MM-DD --why "<reason>" [--start YYYY-MM-DD]`: you lead it. No date yet: leave out
  `--due`. The coordinator never leads: it names one, `--lead <session>`. A stack choice, or an architecture
  change across two or more sessions' parts: the `architect` session leads (suggest.md), when one is open.
- `project p1`: its numbers, phases, tasks by session (held ones marked), history.
- `project p1 --due YYYY-MM-DD --why "<reason>"` (a new date always says why; `--due none` too), `--name`, `--start`,
  `--lead <session>`: its lead or the coordinator.
- `project p1 --rank N` · `--rank none`: its place on the roadmap. Alone, any session; history names who. With another
  flag: as that flag.
- `project p1 done` (refused while tasks are open; `--anyway` leaves them open and linked) · `drop` · `reopen` (an
  open project took its name: `reopen --name "<name>"`).
- `projects [--all]`: one line each, by rank (none last), then due date.
- `job j14 --project p1` · `--project none`: an open job, any session (link, move, unlink); its history names who. Its
  own project again keeps its phase; a move clears it.
- `job j14 --phase build`, `--project p1 --phase build`, and a closed job's link: by the job's owner, the project's lead
  or the coordinator. A closed job links too: work done before the project counts. Phases: `analysis`, `design`, `build`
  (spec, plan, implementation, testing), `rollout`.
- `job j14 --after j12` (repeat, or `j12,j13`; replaces its list) · `--after none`: j14 waits until j12 closes.

## Phase skills

- `/project-analysis`: a need to a recorded decision (requirements, options, cost, the user's decision).
- `/project-design`: a chosen product, or a feature built across sessions, to ordered build tasks. The lead designs
  the whole and the seams between pieces, makes, links and orders each piece's task, hands it over by `j<id>`; each
  owner designs, plans and builds its piece.
- `/production-change`: one production change (gated record, runbook, outcome) for any ITSM or none, and a
  project's rollout.

## Reports and outside trackers

- `/project-report`: a project's or every open project's status for a boss or a team, from the numbers; any session.
- `/project-tracker`: the lead mirrors a project one way into Asana, Jira and the like; drift reported, never applied.
- `project p1 --json`: the project, its whole history and every task with its order, as data.
  `projects --json [--all]`: every project's numbers. Read-only; `--json` takes nothing else.
- Outside readers: `sessions.py export --json`; contract in export.md.
- `project p1 --docs <folder>` (or `none`): where its documents live. `project p1 --note "<text>"`: one history line
  (a decision, a close); never one that reads as a change the script writes (`done`, `due ...`).

## Handovers

- Project work handed over carries a line `Project: p1 <name> (<phase>)`.
- Receiving it: `backlog add ... --work --project p1 --phase <phase>`. No such line: no link; the lead links it later.
- The coordinator queues it linked: `queue SESSION --job "..." --work --project p1 --phase <phase>`.

## Counting and the date

- Counted: linked tasks not dropped or merged. Done: closed done. Every task counts one, whatever its plan's size.
- States: `on track`; `at risk` (the share of time gone passes the share done by `AT_RISK_GAP`); `late` (past due, open);
  `no date`; `no tasks yet`; `done`; `dropped`.
- New tasks lower the percent: the scope grew. Say so; never pad or weight to hide it.

## Held tasks

- A task is held while a task it comes after is open. `go` refuses it (STOP), coordinator or none: start another.
- The user says start it anyway: `job j14 current` (it notes the hold).
- A task of a dropped project: `go` refuses it (STOP); the user decides: `job j<id> drop`, or
  `job j<id> --project none` to keep it. Any session can clear that STOP so.
- Closing the earlier task, done or dropped, frees it. A routine drop (next list) never closes a task
  another comes after: the output says `j12 kept: j14 comes after it`. Once nothing waits on it, the next such write
  drops it.
