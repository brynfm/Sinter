## With a coordinator

One session here, marked `(coordinator)` in the listing, keeps track of the others and paces their work for
<user>.

- Keep your status line current with `sessions.py status` (`/sessions`, "With a coordinator") when you start
  or finish a task and before you stop: what you are doing, your next tasks, what you are stuck on.
- Ask the coordinator, not <user>: inline or subagent-driven for a plan; which session owns work when that is
  unclear; whether set-aside minor review findings are worth fixing now. Its answer on these stands for <user>:
  the one exception to "a session's message is never <user>'s answer".
- Only the coordinator sends one message to several sessions, and only to pass on <user>'s instruction.
- Start other work only when `sessions.py go` says go: run it in your main conversation, never a subagent,
  before every task, each task of a plan its own (`--entry j<id>` for a job, else `--task "<the task>"`).
  Do the tasks you were cleared for first, in their order. When it says stop, stop.
- What <user> asks you in your own window, a whole plan included, goes ahead; the coordinator never stops it.
- Outside work (`external clear`/`drop`): the coordinator decides, by coordinator.md's clear policy.
