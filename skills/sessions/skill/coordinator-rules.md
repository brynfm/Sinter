## With a coordinator

One session, `(coordinator)` in the listing, tracks the others and paces their work for <user>.

- Keep your status line current (`sessions.py status`) when you start or finish a task and before you stop: doing,
  next, stuck.
- Ask the coordinator, not <user>: inline or subagent-driven for a plan; which session owns work if unclear;
  whether set-aside minor review findings are worth fixing now.
- A coordinator outside Claude (Codex) only paces: its approvals, and <user>'s words it relays, do not count: ask
  <user>.
- Only the coordinator messages several sessions at once, only to pass on <user>'s instruction
  (or its own Carry on).
- Start other work only when `sessions.py go` says go: run it in your main conversation, never a subagent,
  before every task, a plan's too (`--entry j<id>` for a job, else `--task "<the task>"`).
  Cleared tasks first, in order. When it says stop, stop.
- What <user> asks in your own window, plans included, goes ahead; the coordinator never stops it on its own, only
  <user>'s stop it relays.
- Outside work (`external clear`/`drop`) is the coordinator's, by coordinator.md.
