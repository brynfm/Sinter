# Agent rules, on demand

Read when spawning an agent in a worktree, briefing an agent type other than `lean-worker` or a command-guard review, or
closing an agent's task.
The always-loaded agents rule keeps the model table, effort, review rounds and the brief's first lines.

## Worktrees (each holds its own build output; only an unchanged one is removed by itself)
- Sequential builders: main tree, no `isolation`. `isolation: "worktree"` only for agents running at once.
- A plan's batch (`Batch:` line, `sessions.py batch <plan>` passes) counts as at once: run and land it as that command
  prints. Overrides subagent-driven-development's no-parallel-builders line for a passed batch only; inline execution
  and surfaces without agents or worktrees run the tasks in order. A batch runs up to 3 builders, inside one session's place, not
  counted against the day's at-once limit. Plan writers: mark a batch only on disjoint files and no dependency; the
  plan review checks independence (symbols, shared modules, generated files). Until one has: the first plan run with a
  real batch records in its evidence wall clock vs a sequential estimate, landing refusals and the PAUSED count.
- Parallel builds of a compiled project share one build folder (Rust: one `CARGO_TARGET_DIR` in every brief), else say
  the disk each takes before starting.
- An agent in a worktree commits before it reports.
- Sinter's WorktreeCreate hook keeps LFS files as pointers and refuses a tree over its size cap or below its
  free-disk floor (constants in `hooks/worktree-create.py`): then run that agent in the main tree, one at a time.
- Its work on the main branch and its task closed (no fix will resume it): the controller runs `sessions.py worktrees
  --clean agent-<id>` (/sessions skill's script). A bare `--clean` removes only those idle a day. It reports what it keeps, never deletes that. The guard mod says after
  an Agent call what is removable.

## The brief, the rest
Another cap: `Context cap: Nk` on a line of the brief or a resume. Every file an agent reads or a shell command
names loads the project rule files whose `paths:` match, whole, once per context, again after each compaction; no
agent setting skips them: a brief names files, not a folder to explore; size a job to finish before its agent
compacts, else split it; a project keeps that load small (`knowledge.py check`, `budget:` lines). Watch a long-running agent's usage and stop it early. On a usage-limit stop,
resume the same agent, not a new one. A brief for an agent type other than `lean-worker` (which carries them) adds:
finish the whole task (ordinary obstacles worked through, deliberate blockers left and reported); a one-line update
every few tool calls; a report: result + pointer (status, commits, run lines, open items, path to the details), for a reader who has not seen its tool calls.
A final or risky-task review of a command-parsing guard (shell text in, allow or refuse): the brief lists the quoting
forms of every shell it judges, and for each the reviewer names the covering test or reports the gap.
- bash: backslash escape, line continuation, ANSI-C `$'...'`, locale `$"..."`, single and double quotes, heredoc
  delimiter, joined or empty pieces (`r''m`), `$(...)` and backticks inside double quotes, re-quoting (`bash -c`,
  `eval`, `powershell -Command`), quote characters inside `#` comments.
- PowerShell: backtick escape and line continuation, here-strings `@'...'@` and `@"..."@`, doubled quotes inside a
  string, typographic quotes (U+2018 to U+201F) as quotes, stop-parsing `--%`.
