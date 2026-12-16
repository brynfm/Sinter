# setup-sinter: update Sinter

Read when the user asks to update, upgrade or pull Sinter. `<sinter>`, `<py>`: SKILL.md top and step 0. Plain words
to the user, short.

1. Plan: `<py> "<sinter>/sinter.py" update`. It fetches origin into a private place; changes no branch.
2. Tell the user what it shows: branch, target and why, number of new commits (a replaced history: "a new history";
   their old line is kept as a `sinter-before-update-<date>-<time>` branch), then that each install runs again.
   Ask: go ahead? `Sinter is up to date` or `ahead of the proven line`: say so; stop.
3. `Refused: ...`: show it, say what it means and the fix it names; stop. Its git commands move their branches: run
   them only on the user's yes, then step 1 again. `is not a git clone`: a zip install, step 6.
4. Yes -> `<py> "<sinter>/sinter.py" update --apply`. It moves the clone, then runs each install's apply.
5. Report:
   - Exit 0: updated to which commit; each install's `Check:` line; changed mods need `/reload-plugins`, then VS Code
     "Developer: Reload Window" in each window.
   - `Stopped: ...`: show it with its `To undo:` line; nothing was installed. Run the undo only on the user's yes;
     never retry unasked.
   - `git is still running (pid N)`: wait for it to end, then `git -C "<sinter>" status`; tell the user.
   - An install failed: SKILL.md `## Stop`.
6. Zip install: rename the old folder away, unpack the new zip at the same path (the install records that path), then
   `<py> "<sinter>/sinter.py" install --harness claude`, read it, then `--apply`.
7. `invalid choice: 'update'` (a clone older than the command): `git -C "<sinter>" pull`, then
   `<py> "<sinter>/sinter.py" install --harness claude`, read it, then `--apply`. Pull says `refusing to merge
   unrelated histories` (origin replaced its history): on a yes, clone afresh into a new folder, install from there
   (the record follows it); old folder kept until the user has copied out anything theirs.
