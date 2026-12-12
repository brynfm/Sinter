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
- A changed mod needs `/reload-plugins` in each open session. A newly installed one needs VS Code's "Developer:
  Reload Window", or a restart of the session.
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

Sinter's releases reach this repository only after one machine has installed them cleanly: the machine marked with
`"canary": true` in its `machine.local.json`. When its install ends with `Check: pass` on a commit that is on GitHub,
the install marks that commit as proven on the branch `good`. `python sinter.py publish` (a plan first, then
`--apply`) then puts it on the public repository that other machines read.

The other machines install only what that machine installed cleanly. When a clone is ahead of that, the plan says so
and `--apply` refuses. Once that machine has installed the same commit and published it, `git fetch origin good` (or a
plain `git pull`) lets the install go ahead. `--apply --unproven` installs it anyway, only when you mean to. A clone
that has never fetched a `good` branch installs as before.

For your own machines: a clone of this repository has `good` at `main`, so it installs as is. Commits of your own
ahead of `good` need `--apply --unproven`, or a canary of your own.
