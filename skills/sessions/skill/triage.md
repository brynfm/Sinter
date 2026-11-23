# A triage turn

Read this when the coordinator grants you a triage turn ("triage your jobs: read triage.md"), or your board row shows
`triage: NAME holds N open jobs (over M)`. `sessions.py` is the script in this folder, run as SKILL.md says.

## 1. Your job

Shrink your own open jobs to the real ones. A low `N ready` on the board = the coordinator grants the session earlier.

- **Your jobs only.** Never touch another session's job.
- **A triage turn creates no jobs except by merge.** No new work, no re-planning; nothing built this turn.
- **Little thought per job:** title, stage, history (`sessions.py job j<id>`). Never read code to judge one.

## 2. The turn

1. `sessions.py jobs`: your open jobs, each with its stage.
2. Finished (its work landed, commit made): `sessions.py job jN done`.
3. Duplicates (same work as another of yours): `sessions.py job jN --merge jM` closes jN into jM.
4. Dead (superseded, no longer wanted, nothing left to do): `sessions.py job jN drop --why "<reason>"`, one line; it
   stays in the job's history.
5. Intake jobs older than INTAKE_STALE_DAYS (sessions_base.py): never dropped silently. List them to the user, one
   line each (`jN title, age`), and ask keep or drop. Their answer decides; nothing before it.
6. Unsure about a job: leave it open.
7. End: `sessions.py triage done`. It stamps today and your open-job count; the board raises triage again the next day,
   or when the count rises well above it.
8. Reply in a line: closed, merged, dropped, left for the user. Update your status line.
