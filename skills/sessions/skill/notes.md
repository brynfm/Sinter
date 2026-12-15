# Labels, notes, repeats, folds

Read when `queue` or `backlog add` refuses or warns, a `notes` or `may repeat` line shows, or a job folds. `sessions.py`
= the script in this folder, run as SKILL.md says. Constants: sessions_base.py, sessions_route.py.

## 1. Labels (the sender's call)

- Every message filed for another session carries one label: `--work` (a job), `--note` (information, never a job),
  `--into j<N>` (a note on the receiver's open job j<N>). Or the title's first word: `Work:`, `Note:`, `Into j<N>:`.
  A leading `follow up: ` is skipped (kept in the title): `--job "follow up: <job>" --work`.
- No label -> `Not filed: no label.`; nothing filed; a `refused` line on the coordinator's board for
  REFUSED_SHOWN_HOURS. Resend with a label.
- Refused too: two labels; a flag and first word that disagree; a note to an outside session or to one you wait on
  (work only); `--into` a job that is not the receiver's open job.
- A bare handle (`close j7`, `drop j7`, `j7`) is no work: refused with the close command for its owner and the
  coordinator.
- Warning lines (FYI wording, report shape, add-on to an open job) inform only: the label stands. Wrong label: relabel
  (§3).
- Labels only on `queue` and `backlog add`. `backlog add --job j<id>` takes part of an existing job: no label. `job
  new`, mod events, outside filings: none.

## 2. Notes (the receiver)

- `N unread notes (sessions.py notes)` on backlog, jobs and status. `notes`: the unread ones, NOTE_PREVIEW characters
  each; marks read only what it printed. `--all`: the last NOTES_READ_SHOWN read ones too. `note n<id>`: whole text.
  `Into` notes show under their job (`job j<N>`).
- Coordinator: `notes --for S` (§7).
- A note never counts as work, never closes; its title and text never change. Needs work after all: `relabel`.

## 3. Relabel

- `relabel j<N>|n<N> --work|--note|--into j<M>`: title and text kept. Job -> note: the job closes `dropped`
  (history `relabelled as note n<id>`); `job j<N> reopen` undoes it and marks that note read.
- Who: the owner always; the sender and the coordinator only while untouched (job: intake, not current, not set
  aside; note: unread); the owner gets a notice note.

## 4. Repeats

- `backlog add` copy from the same sender: same title, same or no text -> `Already j<N>`, nothing filed; same title,
  other text, or same text, other title -> a note on j<N> (`copy of j<N>`): text never dropped.
- New work with a title like an open job's (REPEAT_SIMILARITY): filed, flagged `j<new> may repeat j<old>`; sender told.
  Receiver: same work -> `job j<new> --merge j<old>`; else `job j<new> --not-repeat`. A flag closes, merges, moves
  nothing.
- `status --next` rewrite making a job like one it just dropped (CHURN_SIMILARITY): same flag, said to you.

## 5. Fold

- New work that replaces jobs of the same session: `--replaces j<A>[,j<B>]` on `queue`, `backlog add` (work only) or
  `job new`. The old jobs fold under the new one: open, text and history kept, out of ready and open-me counts, listed
  at pickup with their unfold command. A current job never folds. `jobs` and `job jN` tag them `folded under j<new>`,
  the new one `+N folded`.
- `job j<new> done|drop` (or `triage close`) closes the folded ones with it; any other close of j<new> unfolds them.
  `job j<A> --unfold`: separate work again. Every close is undone by `job j<id> reopen`.

## 6. Tagged, kept, reopened, retitled

- An intake job never started, untouched UNTOUCHED_DAYS: tagged to triage (computed, no flag stored; out of ready
  counts; `to triage` on the board). Code never closes it: `triage.md`. Still valid: `job j<N> keep --why
  "<reason>"`: untagged for KEPT_QUIET_DAYS.
- A job at spec or plan is designed, not built: `done` is refused. Its build in another job: `job j<N> done
  --handed-to j<M>` (also `status --job-done --handed-to j<M>`, `backlog done j<N> --handed-to j<M>`; j<M> open, not
  j<N>): closes done, note `handed to j<M>`; j<M> gets `design from j<N>`. Given up: `drop`.
- `job j<N> reopen` undoes any close and makes it current; `--keep-current`: reopened, your current job stays.
- `job j<N> --title "<new>"`: the old title stays in history (`retitled from "<old>"`).
- `job j<N> --owner S`: moves it to another session, history and notes with it (yours only).

## 7. Coordinator: another session's job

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
