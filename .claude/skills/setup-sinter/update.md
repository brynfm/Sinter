# setup-sinter: update Sinter

Read when the user asks to update, upgrade or pull Sinter. `<sinter>`, `<py>`: SKILL.md top and step 0. Plain words
to the user, short.

VS Code with the Sinter extension offers the same without Claude: status bar item `Sinter update` (and the board's side
bar button) while the daily check found one; click -> VS Code confirm -> step 4 in a `Sinter update` terminal -> reload
offer. Either way works; never start one for the user unasked.

1. Plan: `<py> "<sinter>/sinter.py" update`. It fetches origin into a private place; changes no branch.
2. Tell the user what it shows: branch, target and why, number of new commits (a replaced history: "a new history";
   their old line is kept as a `sinter-before-update-<date>-<time>` branch), then that each install runs again.
   Ask: go ahead? Same message, the plan question (PQ): "Have your AI plans or accounts changed since Sinter was
   installed?", current level shown = the installed one (`<py> "<sinter>/sinter.py" profile`: `Installed now:` line,
   none: `tier:` line; `invalid choice: 'profile'`: `Plan tier:` line of `<claude>/CLAUDE.md`). Yes -> new level by
   SKILL.md step h's question and mapping, run in step 8.
   `Sinter is up to date` or `ahead of the proven line`: say so, ask PQ alone; yes -> step 8; stop.
   Update declined, PQ yes: step 8 now only when `profile` exists here (no `invalid choice`); else say the level
   changes with the next update.
3. `Refused: ...`: show it, say what it means and the fix it names; stop. Its git commands move their branches: run
   them only on the user's yes, then step 1 again. `is not a git clone`: a zip install, step 6.
4. Yes -> `<py> "<sinter>/sinter.py" update --apply`. It moves the clone, then runs each install's apply.
5. Report:
   - `Level standard changed: ...` in an install's output (any exit code, 6 and 7 too): relay it; ask once: "Is your
     largest Claude plan Pro-sized? Then economy fits better." Yes -> step 8 with `economy`; no -> leave it. PQ
     already gave a new level: skip.
   - Exit 0: updated to which commit; each install's `Check:` line; changed mods need `/reload-plugins`, then VS Code
     "Developer: Reload Window" in each window.
   - `Stopped: ...`: show it with its `To undo:` line; nothing was installed. Run the undo only on the user's yes;
     never retry unasked.
   - `git is still running (pid N)`: wait for it to end, then `git -C "<sinter>" status`; tell the user.
   - An install failed: SKILL.md `## Stop`.
6. Zip install: rename the old folder away, unpack the new zip at the same path (the install records that path), then
   `<py> "<sinter>/sinter.py" install --harness claude`, read it, then `--apply`. Ask PQ with the plan; step 8 after.
7. `invalid choice: 'update'` (a clone older than the command): `git -C "<sinter>" pull`, then
   `<py> "<sinter>/sinter.py" install --harness claude`, read it, then `--apply`. Pull says `refusing to merge
   unrelated histories` (origin replaced its history): on a yes, clone afresh into a new folder, install from there
   (the record follows it); old folder kept until the user has copied out anything theirs. Ask PQ with the plan;
   step 8 after.
8. PQ yes: after the install succeeded (5 exit 0, 6, 7), from the updated clone (the old one has no
   `profile`): `<py> "<sinter>/sinter.py" profile --tier <level> --apply`. One more install apply; report its
   `tier:` line, effort line (what the user sets by hand) and `Check:` line. Exit 1: its last lines say whether the
   level changed and what to run: each `--discard`, `adopt` or `rollback` only on the user's yes. `Refused: a Sinter
   update or another level change is running`: wait, same command again.
