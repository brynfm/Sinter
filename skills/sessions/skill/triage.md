# Triage your own list

Read this when go, grant, `jobs` or `backlog` says `Triage first`. It comes about weekly (TRIAGE_DUE_DAYS,
sessions_base.py), or sooner when one of your jobs is tagged or flagged. `sessions.py` is the script in this folder, run
as SKILL.md says. Work the user asks for in your own window needs no go: triage never blocks it.

## 1. Your job

Read your own list and decide each close yourself. Code tags, never closes: an intake job untouched UNTOUCHED_DAYS
(sessions_base.py) is tagged to triage; the coordinator may flag one with a reason. Nothing closes until you name it.
Keep the list to real jobs: the board's `N ready` counts them, and the coordinator grants by it.

- **Your jobs only.** Never touch another session's job.
- **A triage turn creates no jobs except by merge.** No new work, no re-planning; nothing built this turn.
- **Little thought per job:** its block in the list; `sessions.py job j<id>` for history. Never read code to judge one.

## 2. The turn

1. `sessions.py triage`: tagged (`untouched D days`) and flagged (`flagged: why`) jobs first, then every open job with
   its stage, age and first text lines; folded jobs under their job. `--hints` adds work landed and possible repeats
   where known; your reading decides.
2. Finished or not needed: `sessions.py triage close jN,jM --why "<reason>"` (`--done` when its work landed). Exactly
   those close; the reason stays in each job's history; `job jN reopen` undoes it.
3. Same work as another of yours: `sessions.py job jN --merge jM`.
4. Still wanted: leave it open. A tagged one you keep: `sessions.py job jN keep --why "<reason>"`.
5. Unsure: leave it open, or ask the user in one line.
6. End: `sessions.py triage done`. It stamps now; triage is due again after TRIAGE_DUE_DAYS, or when a job is tagged
   or flagged after the stamp. A tagged job left as is waits for the weekly read.
7. Reply in a line: closed, merged, kept, left. Then run go again for your task.
