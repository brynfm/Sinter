## With a coordinator

One session here, marked `(coordinator)` in the listing, keeps track of the others and paces their work for
<user>.

- Keep your status line current (`sessions.py status`) when you start or finish a task and before you stop: doing,
  next tasks, stuck on.
- Ask the coordinator, not <user>: inline or subagent-driven for a plan; which session owns work if unclear;
  whether set-aside minor review findings are worth fixing now. Its answers on these, and <user>'s words it
  relays, stand for <user>.
- Once the project is bound, the coordinator role is held through `sessions.py role claim`.
- Only the coordinator sends one message to several sessions, and only to pass on <user>'s instruction.
- Start other work only when `sessions.py go` says go: run it in your main conversation, never a subagent,
  before every task, each task of a plan its own (`--entry j<id>` for a job, else `--task "<the task>"`).
  Do cleared tasks first, in their order. When it says stop, stop.
- What <user> asks you in your own window, a whole plan included, goes ahead; the coordinator never stops it on its own,
  only <user>'s stop it relays.
- Outside work (`external clear`/`drop`): the coordinator decides, by coordinator.md's clear policy.
