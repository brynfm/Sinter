# routine: a repeated task becomes a saved routine with a check

## In chat

- Hand-over: the zip `routine-<name>.zip` goes to the outputs folder (`/mnt/user-data/outputs` when it exists), offered
  as a download; the user uploads it under Settings, Capabilities, Skills.
- Uploads blocked: hand over `routine-<name>-instructions.md` the same way, for a Project's instructions.
- `routine.md` is the user's working file: keep it in the outputs folder too, so the next change starts from it.

## In Claude Code

- Add `--folder`: `routine-<name>/` is written unzipped beside the zip. Copy it into the project's skills folder on the
  user's word, never unasked.
- Never scheduled: Claude Code's `/schedule` is not used for a routine. Each run is started by hand.
- `routine.md`, the zip and the instructions file go to a folder the user names; never a guess.

## Both surfaces

`<skill folder>` = the folder this file was read from; every path below is relative to it.

Task repeats -> walk the user from the task to a skill zip `routine-<name>`: steps, checks that can fail, one proving
run, a short guide. `scripts/make_routine.py` turns a filled `routine.md` into the zip and refuses what is not allowed.
Format: `routine-template.md` (beside this file). Non-confidential data only (v1).

### Rules

1. Confidential first, before any file is asked for; no answer = yes. A file that arrived before the answer:
   never opened, listed or previewed until the answer is no. Yes -> it already reached the server: say so
   plainly, then the private-data skill.
2. No routine without a check; each check says what a wrong result looks like (`fails if ...`). The script refuses
   otherwise: never build the zip by hand.
3. Never built unproven: `last proven` = the date of the proving run, every check recorded `pass`.
4. Every routine starts by hand. Never offer a schedule, never use Claude Code's `/schedule` (not part of v1).
5. Words for the user are plain: no repo, test, gate, commit or command-line terms.

### Steps

1. Confidential? Unknown -> ask first; no answer = yes. Yes -> no routine: point to the private-data skill for the
   one-off work, say confidential routines come later, stop.
2. Intake, one question at a time: the job; how often (daily, weekdays, weekly, monthly, quarterly, yearly, when
   needed); the input (connector, upload each time, a file on the user's computer); the output; who reads it.
3. Checks first, before any step is built: write them with the user, at least one, each `<what is checked>; fails if
   <what a wrong result shows>`. A check that cannot fail (`looks fine`) -> ask what a wrong result would look like.
4. Build the steps. Prove: run them once on the last real case; show each check with its result; record each under
   `## Proving run` as `- <check text up to the ;>: pass`. All pass -> `last proven` = today's date. A fail -> fix
   the steps or the check, prove again.
5. Fill `routine.md` from `routine-template.md` (every field, `## Steps`, `## Checks`, `## Proving run`, `## Guide`
   with 3 to 5 lines; `guide.md` shows the tone). Use the exact field values `routine-template.md` lists, not the
   intake words (`upload`, not "upload each time"; `file on my computer`; `when needed`); the file holds
   `confidential: no`. Run `python "<skill folder>/scripts/make_routine.py" <routine.md> <out folder>` (`python3` where `python` is
   absent).
   - Exit 1 -> relay its one line word for word, fix `routine.md`, run again. Never edit the zip.
   - Exit 2 -> the call was wrong; re-read the command line above and run again.
   - Exit 0 -> hand over `routine-<name>.zip` (chat: upload it under Settings, Capabilities, Skills). Uploads blocked
     -> hand over `routine-<name>-instructions.md` for a Project's instructions.
6. Change (a new step, a new check, a new date): `routine.md` goes back through this skill, re-prove, a new zip
   replaces the old. Never edit a saved routine in place.
7. Close with the lines of `guide.md`: starts by hand, checks run every time, how to change it.
