# Updating Sinter

## Update a clone

Run `python sinter.py update` in the Sinter folder. It fetches from origin and shows the plan: the branch it updates,
the commit it moves to and why, the new commits, the git steps, and the installs that follow. It changes no branch.

Then run `python sinter.py update --apply`. It moves the clone onto origin's line and runs `sinter.py install --apply`
for each install made from this folder, so the machine matches the updated folder.

If your Claude plan changed, run `python sinter.py profile --tier <level> --apply` after the update, with `economy`,
`standard`, `full` or `extended` as the level. [INSTALL.md](INSTALL.md) says what each is for, under "Machine lists".

The update refuses, and changes nothing, while the clone has uncommitted changes, commits of its own that origin does
not have, or a merge or rebase under way. The refusal says what to do. If origin's history was replaced, `--apply`
first keeps your old line as a branch named `sinter-before-update-<date>-<time>`.

A clone from before `sinter.py update` existed updates by hand: run `git -C "<sinter>" pull`, then `sinter.py
install`, then `sinter.py install --apply`. `--apply` refuses while a shipped file has uncommitted changes, since
install copies the folder as it is: commit the change, or pass `--uncommitted` to send it anyway. If the pull says
`refusing to merge unrelated histories`, the history on origin was replaced: clone Sinter again into a new folder and
install from there (the install then records the new folder). Keep the old folder until you have copied out anything
of yours.

## Update from a zip

Rename the old Sinter folder away, unpack the new zip at the same path, then run `sinter.py install` and
`sinter.py install --apply`. Unpacking over the old folder leaves deleted files behind, and the install would copy
them. The path matters because the install records it and the mods are read from it.

## After an update

- An update first backs up everything it replaces, to `<claude>/sinter/backup/`.
- A changed mod needs `/reload-plugins` in each open session. A newly installed one loads in open sessions by itself
  on Claude Code 2.1.339 and later; to make sure, run VS Code's "Developer: Reload Window", or restart the session.
- Every install checks itself when it is done. Its last line is `Check: pass` or `Check: FAIL`, and the lines above a
  FAIL say what is wrong.
- A machine file with a `"base"` now takes its kind's settings and deny lines on the next install, and its own deny
  lines add to them. To drop one of the kind's deny lines, list it in `settings.permissions.deny_remove` ("Machine
  lists" in INSTALL.md).

## Go back to an older Sinter

Versions from before usage levels know only `standard` and `full`, and refuse a list that names `economy` or
`extended`. Before you go back to one, run `python sinter.py profile --tier standard --apply` (or `full`).

## Undo an install

`sinter.py rollback` shows how it would undo the last install, and `sinter.py rollback --apply` undoes it. A file or
setting you edited since that install is kept: rollback refuses and names it. `--discard <id>` rolls that one back
too, and your edit stays in the backup.

An install can upgrade a project's session store to a newer layout, which older code refuses to open. The rollback plan
lists each such store with the backup it would go back to. `sinter.py rollback --apply --restore-stores` rolls back the
files and then those stores. Each store is copied aside first, and the writes made since its backup stay only in that
copy. Stop started runners and Pi sessions first. After a rollback of the files alone, `sinter.py restore-stores`
shows the same list and `sinter.py restore-stores --apply` restores them. A store with no upgrade record on this
machine may have been upgraded on another one, so it is restored only with `--include-elsewhere`.

An install made under Sinter's earlier name updates as [INSTALL.md](INSTALL.md#a-machine-with-an-older-install), "A machine with an older install", describes.

## Updates are proven on one machine first

Sinter's maintainer installs every change on one machine first: the machine marked with `"canary": true` in its
`machine.local.json`. When that install ends with `Check: pass` on a commit that is on GitHub, the install marks the
commit as proven on the branch `good`. Other installs from the same folder on that machine, such as the
Antigravity one, take the proven commit at once. The proven commit then soaks for the time `SOAK_SECONDS` sets in
`sinterlib/proven.py`, counted from that install. Only after the soak does `sessions.py push-main` move `good` on
GitHub to it, and `python sinter.py publish` (a plan first, then `--apply`) copy it to the public repository, as one
new commit on `main`. A problem found during the soak stops it: the maintainer shares nothing more, and publish keeps
to the older soaked commit. An urgent fix may skip the soak only on the maintainer's recorded yes (`--good-now`).

Everything on the public repository's `main` has been proven this way. The public repository has no `good` branch,
so a clone of it installs without this check.

If you cloned the public repository while it still had a `good` branch, an install may say that `origin/good` is left
from a replaced history. Run `python sinter.py update`, then `python sinter.py update --apply`: it moves the clone to
the new history, keeps your old line as a branch, and installs again.

The check applies to clones of a repository that has a `good` branch, such as a development repository with a canary
machine of your own. There, the other machines install only what the canary installed cleanly and what has soaked
since. When a clone is ahead of that, the plan says so and `--apply` refuses. Once `good` on the repository you cloned
holds the same commit (after the canary's install and the soak), `git fetch origin good` (or a plain `git pull`) lets
the install go ahead.
`--apply --unproven` installs it anyway, only when you mean to.
