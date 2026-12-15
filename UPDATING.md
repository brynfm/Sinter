# Updating Sinter

## Update a clone

Run `git -C "<sinter>" pull`, then `sinter.py install`, then `sinter.py install --apply`. The install brings this
machine up to the Sinter folder. `--apply` refuses while a shipped file has uncommitted changes, since install copies
the folder as it is: commit the change, or pass `--uncommitted` to send it anyway.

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

## Undo an install

`sinter.py rollback` shows how it would undo the last install, and `sinter.py rollback --apply` undoes it. A file or
setting you edited since that install is kept: rollback refuses and names it. `--discard <id>` rolls that one back
too, and your edit stays in the backup.

An install made under Sinter's earlier name updates as [INSTALL.md](INSTALL.md#a-machine-with-an-older-install), "A machine with an older install", describes.

## Updates are proven on one machine first

Sinter's maintainer installs every change on one machine first: the machine marked with `"canary": true` in its
`machine.local.json`. When that install ends with `Check: pass` on a commit that is on GitHub, the install marks the
commit as proven on the branch `good`. Only then does `python sinter.py publish` (a plan first, then `--apply`) copy
it to the public repository, as one new commit on `main`.

Everything on the public repository's `main` has been proven this way. The public repository has no `good` branch,
so a clone of it installs without this check.

If you cloned the public repository while it still had a `good` branch, an install may say that `origin/good` is left
from a replaced history. Run `git fetch --prune origin`, then install again.

The check applies to clones of a repository that has a `good` branch, such as a development repository with a canary
machine of your own. There, the other machines install only what the canary installed cleanly. When a clone is ahead
of that, the plan says so and `--apply` refuses. Once the canary has installed the same commit and its `good` branch
is on the repository you cloned, `git fetch origin good` (or a plain `git pull`) lets the install go ahead.
`--apply --unproven` installs it anyway, only when you mean to.
