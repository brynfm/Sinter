# Coordinator: another session's job

For the coordinator only: read this before you close, flag, move or undo another session's job, or read its notes.
`sessions.py` = the script in this folder, run as SKILL.md says. Constants: sessions_base.py, sessions_route.py.

- Any open job of another session: `job j<N> --to-triage --why "<line>"` flags it for its owner's triage (listed first,
  triage due at once); closes, moves nothing. A session still active: tell its owner instead (`queue S --note`).
- `--for-owner`: only when the owner is long closed (not running, last active over CLOSED_LONG_DAYS ago; unknown =
  refused) and the job never started (intake, never current, not set aside). Then one job at a time, every form and
  its undo with `--why "<line>"` (the owner reads it; refused without):
  - `job j<N> drop|done --for-owner --because cancelled|landed|repeat --why "<line>"`;
  - `job j<N> --title "<new>" --for-owner --why "<line>"`, `job j<N> --unfold --for-owner --why "<line>"`;
  - `job j<N> --owner S --for-owner --why "<line>"`: moves it, history and notes too; re-owns its day's plan item
    and grant; refused when that plan item names other jobs.
- The owner gets a notice note naming the act, why and its undo. Undo = the inverse command with `--for-owner --why
  "<line>"`, no age check: `reopen`, the old `--title`, `--refold` (an unfold's undo), `--owner` back. Undo rows read
  `coordinator: undo: `; an undo is never itself undone (a redo = a new act). A next-list job's drop undone comes back
  `queued`.
- `notes --for S`: a session's notes, a closed one's too; marks its unread ones read (its unread count drops).
- Board `refused: HH:MM[ resent] | <sender> -> <target>: <title>`: an unlabelled message turned away, kept
  REFUSED_SHOWN_HOURS; the sender was told to resend labelled; `resent` once it did. Nothing to do unless one sender
  keeps hitting it.
