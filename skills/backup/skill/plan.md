# Plan mode: where each part goes, and the proof

Needs the machine record (`backup.py where`) and project mode's four lists. A worked example of a whole method:
A game project's backup doc and its backup script (an encrypted archive of everything only on that machine).
Take its method, not its numbers.

1. Match each kind to the record's confirmed destinations (confirmed, and leaves the machine):
   - in git: a remote. None: propose one (the user's git host).
   - irreplaceable outside git: an archive, encrypted when it leaves the user's own storage.
   - re-fetchable: only where from, in the method.
   - rebuildable: nothing.

   Propose it to the user; their word decides.
2. Build the project's backup command where an archive is needed, in the project's language rules:
   - it copies everything irreplaceable, and names in its log any ignored file no rule covers, which is kept;
   - it verifies the archive (an integrity test, the planned file list, a wrong password refused);
   - the user types the password in their own terminal; the command refuses inside a session;
   - when the record confirms a mounted destination for these archives (a Google Drive folder), the command copies
     each archive there itself. It prunes there only archives it made (its `.log` beside each), never below
     `Keep`, never after a failed verify. Elsewhere the copy stays by hand.
3. Prove it: a restore into a temporary folder, checking every file and the repository (`git fsck`). Tests pin the
   rules (what goes in, what stays out).
4. Write `docs/backup.md`: the method, in and out, restore steps, how it is proven, how the password reaches 7-Zip
   (stdin, never argv),
   and last a `## Record` block, one `Key: value` per line, for `backup.py check`:

```
## Record

Destination: <mounted folder>          (one line each; or: Destination: by hand: <name>)
Archive: <file name pattern, e.g. Project-backup_*.7z>
Interval: <days>
Keep: <archives kept in a mounted destination; propose 3>
Last restore proof: <YYYY-MM-DD>
Last copy: <by-hand name> <YYYY-MM-DD>     (one per by-hand destination; updated after each copy)
```

5. `backup.py check` must report no record problems. Commit by pathspec.
