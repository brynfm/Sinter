# export --json: schema v2

Reference for readers (planning apps, report scripts). `sessions.py` is beside this file.

## Command

`sessions.py export --json [--project p<id>] [--since STAMP] [--with-text]`

- `--json` is required. Bare `export` is refused.
- Read-only on a current database. An older database is brought forward as every read command does; a newer one is
  refused.
- Works from a plain terminal or inside a Claude Code session, in a project that is set up. Names come from the
  database; no transcript is read.
- Output: one line of JSON, ASCII only (non-ASCII text is `\u` escaped), then a newline.
- Exit code first. 0 = the line is the export. Any other code: stdout is `{"error": "<text>"}` (one key, `error`);
  never parse it as an export.
  - 2: refused (a bad flag value, an unknown project, a project not set up), or the database is busy: another command
    holds it; retry in a few seconds.
  - 1: any other failure: a newer database, a damaged one (tell the user, stop), a file that cannot be written.
- Flags argparse rejects (unknown or missing values) print a usage message to stderr, not JSON, and exit 2.
- No database yet, or one never filled: the normal object with empty `projects` and `jobs`, exit 0. With `--project`:
  the unknown-project error.

| Flag | Meaning |
|---|---|
| `--project p<id>` | That project, and the jobs linked to it. Not `p<id>`: error. Unknown id: error. |
| `--since STAMP` | Only jobs with an event at or after STAMP. Form `YYYY-MM-DDTHH:MM:SSZ` (UTC), like a past `as_of`. Anything else: error. |
| `--with-text` | Adds the free-text keys marked "text only" below. |

## Compatibility

- `schema_version` is `2` (2 added `merges`, `merged_sessions`; later in v2: `notes`, `job_links`,
  `refused`). It is this contract's version, unrelated to the
  database's own.
- Within v2: keys are only added, at the end of their object; values are only added to a set. A reader ignores
  unknown keys and accepts unknown values.
- Anything else (a key removed, renamed or retyped; a value's meaning changed) is `schema_version` 3.
- Key order in this page is the output order. Do not rely on it for parsing; use key names.

## Top level

| Key | Type | Values | Meaning |
|---|---|---|---|
| `schema_version` | int | 2 | Contract version. |
| `as_of` | stamp | UTC `YYYY-MM-DDTHH:MM:SSZ` | When the command started, before it read. |
| `since` | stamp or null | | The `--since` stamp, else null. |
| `project` | int or null | | The `--project` id, else null. |
| `dates_rule` | text | | Fixed sentence, exactly: "Sinter holds actual dates only: created, stage changes, closed, and a project's start and due; no planned task dates." Do not parse it. |
| `projects` | list | | Project objects, by `id` ascending. |
| `jobs` | list | | Job objects, by `id` ascending. |
| `merges` | list | | Merge objects, by `id` ascending. |
| `merged_sessions` | list | | Retired session names, oldest first. |
| `notes` | list | | Note objects, by `id` ascending. |
| `job_links` | list | | Link objects, oldest first. |
| `refused` | list | | Refused objects, by `id` ascending. |

## Project object

| Key | Type | Values | Meaning |
|---|---|---|---|
| `id` | int | | Never reused. |
| `handle` | text | `p<id>` | |
| `name` | text | | |
| `lead` | text or null | | Lead session's stored name; null when none or unnamed. |
| `start` | text | `YYYY-MM-DD` | Local date. |
| `due` | text or null | `YYYY-MM-DD` | Local date; null = no date yet. |
| `state` | text | `dropped`, `done`, `no tasks yet`, `no date`, `late`, `at risk`, `on track` | As `project --json` computes it, by the machine's local date at `as_of`. |
| `percent` | int or null | 0 to 100 | `done` / `counted`, rounded down. Null when nothing is counted. |
| `done` | int | | Counted tasks closed done. |
| `counted` | int | | Linked tasks not dropped or merged. Every task counts as one, whatever its size. |
| `phases` | list | | One entry per phase that has tasks, in ladder order (`analysis`, `design`, `build`, `rollout`), then no phase. |
| `created_at` | stamp or null | | |
| `closed_at` | stamp or null | | |
| `closed_how` | text or null | `done`, `dropped` | Null = open. |
| `rank` | int or null | | Place on the roadmap; null = unranked. |
| `history` | list | | One entry per change, oldest first (by row order). |
| `due_why` | text | | Text only. Why the date is what it is. |
| `docs` | text or null | | Text only. Where the project's documents live. |

Phase entry (`phases`):

| Key | Type | Values | Meaning |
|---|---|---|---|
| `phase` | text or null | `analysis`, `design`, `build`, `rollout` | Null = tasks with no phase. |
| `done` | int | | As the project's, for this phase. |
| `counted` | int | | As the project's, for this phase. |

Project history entry:

| Key | Type | Values | Meaning |
|---|---|---|---|
| `at` | stamp or null | | |
| `by` | text | `session`, `command` | Who made the change. |
| `change` | text | | Text only. What changed, as recorded. |

## Job object

Every job in the database, open or closed, any owner (sessions that are gone included), in a project or not. Left out:
outside entries not yet cleared.

| Key | Type | Values | Meaning |
|---|---|---|---|
| `id` | int | | Never reused. |
| `handle` | text | `j<id>` | |
| `title` | text | | Outside entries' titles come cleaned. |
| `origin` | text | `handover`, `queued`, `request`, `log`, `external`, `next` | How the job arrived. |
| `stage` | text | `intake`, `spec`, `plan`, `build`, `review`, `gates`, `done` | Current stage. |
| `project` | int or null | | Linked project id. |
| `phase` | text or null | `analysis`, `design`, `build`, `rollout` | |
| `owner` | text or null | | Owner session's stored name, else the name kept on the job; null when neither. |
| `counted` | bool | | False when closed dropped or merged. |
| `created_at` | stamp or null | | |
| `stage_at` | stamp or null | | When `stage` was last set (a close or reopen sets it too). |
| `closed_at` | stamp or null | | Null = open. |
| `closed_how` | text or null | `done`, `dropped`, `merged` | Null = open. |
| `merged_into` | int or null | | See "after and merged_into". |
| `after` | list of int | | Ids of jobs this one comes after, ascending. |
| `set_aside` | stamp or null | | When set aside; null = not. |
| `waiting_on` | list | | See "waiting_on". Always empty for a closed job. |
| `history` | list | | One entry per recorded step, oldest first (by row order): a stage entered, or a step at the same stage (project link, queue, clear, drop, merge, reopen). |
| `text` | text | | Text only. The job's text, cleaned (see Rules). |

Job history entry:

| Key | Type | Values | Meaning |
|---|---|---|---|
| `stage` | text | as `stage` | The job's stage after the step. |
| `at` | stamp or null | | |
| `by` | text | `mod`, `session`, `command`, `import` | What wrote it. |
| `note` | text | | Text only. The note recorded with it. |

History is a timeline of steps. Earlier closes and reopens are not machine-readable from it; the close facts are the
job's `closed_at` and `closed_how`.

## after and merged_into

- `after` and `merged_into` name visible jobs only: an outside entry not yet cleared is never named.
- In a full export every id they hold is a job in `jobs`. In a filtered export (`--project`, `--since`) they may name
  jobs outside it.
- `merged_into` is read from the merge note in the job's history, so it is set only when `closed_how` is `merged`, the
  note is the exact form `merged into j<id>`, and that id is a visible job. Of several such notes the newest wins. A
  merged job can have `merged_into` null. A reopened job has null. The target may itself be merged: the reader
  follows the chain.

## waiting_on

Open jobs only. One item per wait. No ask, wait or status text is exported here, with or without `--with-text`.

| Key | Type | Values | Meaning |
|---|---|---|---|
| `kind` | text | `user`, `session`, `blocked` | Who or what it waits on. |
| `ask` | int or null | | `user` items only; absent from the other kinds. The ask's id; null for a status line saying it waits on the user with no ask behind it. |
| `name` | text or null | | `session` items only; absent from the other kinds. The waited-on session's stored name as its row holds it now; null when unknown or unnamed. |
| `since` | stamp or null | | See below. |

`since` by kind:

- `user` with an ask: when the ask was asked.
- `session` from a wait: when the wait began.
- Status lines (`user` with `ask` null, `session`, `blocked`): when the status line was last written.

Items are ordered by `since`, nulls first. Items with the same `since` are ordered by kind: `blocked`, `session`,
`user`.

Each item sits on the job it names when that job is open; otherwise on its owner's current job; otherwise it is left
out. A wait that repeats another, an answered ask, or an ask marked later gives no item.

## Merge object

One per `sessions.py merge`, whole whatever the flags. Names only: no session or conversation id, no path.

| Key | Type | Values | Meaning |
|---|---|---|---|
| `id` | int | | The merge's own id. Never reused. |
| `at` | stamp or null | | When it was applied. |
| `new_name` | text | | The name the merged session was given. |
| `plan_id` | text | | The dry run's plan id the user applied. |
| `target` | text or null | | The session it folded into: its stored name as its row holds it now; null when unknown or unnamed. |
| `names` | list | | The retired names this merge still holds (a later merge may take one over), as text. |
| `counts` | list | | Count objects: what each party held before the merge. |
| `sources` | list | | Source objects, one per session folded in, in merge order. |

Count object:

| Key | Type | Values | Meaning |
|---|---|---|---|
| `party` | text or null | | The source's name, else the target's stored name; null when unknown. |
| `counts` | object | | Rows the party held, by kind (a job origin, or `asks`) -> int. |

Source object:

| Key | Type | Values | Meaning |
|---|---|---|---|
| `name` | text or null | | Its name at the merge. |
| `registered` | text or null | | Its registered name. |
| `note` | text or null | | Text only. Its role note. |
| `doing` | text or null | | Text only. Its status line's doing. |
| `stuck` | text or null | | Text only. Its status line's stuck text. |
| `wait` | text or null | | Text only. The job text of the wait it held; null when none. |

## merged_sessions

One per retired name, whole whatever the flags. A name a later merge took over shows once, under that merge.

| Key | Type | Values | Meaning |
|---|---|---|---|
| `name` | text | | The retired name as recorded. |
| `target` | text or null | | The session that answers to it now: its stored name; null when unknown or unnamed. |
| `merge_id` | int | | The merge object's `id` that retired it. |

## notes, job_links, refused

Whole whatever the flags. A note is a message filed as information, never a job; a link folds a replaced job under
its new one or flags a possible repeat (a pair's state is its newest row); a refused row is a message turned away
for having no label. A note's and a refused row's `title` and `text` hold message text, as a job's `text` does:
text only (`--with-text`), cleaned.

Note object:

| Key | Type | Values | Meaning |
|---|---|---|---|
| `id` | int | | Never reused. |
| `handle` | text | `n<id>` | |
| `owner` | text or null | | The receiving session's stored name. |
| `job` | int or null | | The job it is a note on; null when none or a job hidden from every export (uncleared outside work). |
| `origin` | text | `queued`, `handover`, `notice` | How it arrived. |
| `sender` | text or null | | The sender's stored name, else the name kept on the note; null when neither. |
| `reason` | text | `label`, `into j<id>`, `relabelled`, `copy of j<id>`, `notice` | Why it is a note. |
| `created_at` | stamp or null | | |
| `read_at` | stamp or null | | Null = unread. |
| `read_by` | text or null | | The reading session's stored name. |
| `promoted` | int or null | | The job made from it; null when none or a hidden job, as `job`. |
| `title` | text | | Text only. |
| `text` | text | | Text only. |

Link object (a row naming a job hidden from every export, uncleared outside work, is left out; filters drop none):

| Key | Type | Values | Meaning |
|---|---|---|---|
| `job` | int | | `folds`, `unfolds`: the old job; `possible_repeat`, `not_repeat`: the new job. |
| `other` | int | | `folds`, `unfolds`: the new job; `possible_repeat`, `not_repeat`: the earlier job. |
| `kind` | text | `folds`, `unfolds`, `possible_repeat`, `not_repeat` | |
| `at` | stamp or null | | |
| `by` | text or null | | The writing session's stored name. |

Refused object:

| Key | Type | Values | Meaning |
|---|---|---|---|
| `id` | int | | Never reused. |
| `target` | text or null | | The session it was sent to. |
| `sender` | text or null | | The sender's stored name, else the name kept on the row; null when neither. |
| `at` | stamp or null | | |
| `resent` | int or null | | The job or note id a matching labelled resend filed; null = not resent. |
| `resent_kind` | text or null | `job`, `note` | Which `resent` is: job and note ids overlap. Null = not resent. |
| `title` | text | | Text only. |
| `text` | text | | Text only. |

## Rules

- Stamps are UTC `YYYY-MM-DDTHH:MM:SSZ`. A stored stamp that is empty or malformed prints null. Dates (`start`, `due`)
  are local `YYYY-MM-DD`.
- A null stamp never matches `--since`.
- Names (`lead`, `owner`, `name`, `target`, `party`, `read_by`, `by`) are the stored name or null. A `sender` is the
  stored name, else the name kept on the record, else null. A stored or kept name that is only the start of the
  session's id counts as none. No session or conversation ids are exported.
- Text only keys (`due_why`, `docs`, `change`, `text`, `note`, `doing`, `stuck`, `wait`; a note's and a refused
  row's `title`) appear only with
  `--with-text`, at the end of their object. All of them are cleaned: line breaks normalised; characters that could
  forge a line, hide text or reorder it dropped. Outside entries' titles are cleaned too. Other titles and names print
  as stored, and may hold such characters: do not assume they are clean. The line itself is always ASCII-escaped JSON.

## History promise

Job and project ids are never reused. Merged and dropped jobs are kept. History is never pruned. A test scans the
skill for any `DELETE` on the jobs, job history, projects, project history, notes, job links and refused tables.

## --since

An event filter, not a mirror.

- `projects` always lists every project (or the `--project` one), whole.
- `jobs` lists a job, whole, when any of these is at or after STAMP: `created_at`, `stage_at`, `closed_at`,
  `set_aside`, a history entry's `at`, a `waiting_on` item's `since`.
- An edit with no stamp is not an event: `after`, a phase alone, or a wait ending. A retitle writes a history entry
  (`retitled from "<old>"`), so it is one. A reader that needs a mirror takes the full export.
- A status line's `since` moves with every status write of its session, so a stuck job can be listed again with no
  change of its own.
- Use: keep the last `as_of`, pass it back. The boundary second may repeat: dedupe by id.
- A command's write is stamped at its start and may commit after a concurrent export's `as_of`. Pass back `as_of`
  minus 60 seconds.
- A STAMP in the future gives empty `jobs`, exit 0.

## Left out

Derivable from `start`, `due`, `as_of` and `after`, so not exported: elapsed time, days left, whether a job is held.

## Snapshot file

A reader with no Sinter installed reads the export from a file: `sinter-export.json`, one line, the default shape (no
`--with-text`).

- Where: `<project>/.claude/session-roles/export/sinter-export.json` by default (local, never tracked).
  `sessions.py snapshot --where` prints the path in use and writes nothing.
- `sessions.py snapshot --folder PATH` moves it: an existing folder, absolute or relative to the project root, kept
  for later runs; it writes a snapshot there at once. `--folder none` returns to the default. A folder outside the
  project is also kept in this machine's own list; without it there (a copied project) a snapshot asks for `--folder`
  once more.
- When: once a day by the coordinator mod (after the daily backup), and on demand: `sessions.py snapshot`, from a
  session or a plain terminal. Without the mod, that one command is the whole routine.
- Fresh: `as_of` says when it was taken. The file holds only the latest; history lives inside it.
- Atomic: written to a temp file beside it, then put in place in one step. A reader never sees half a file.
- Checked each run: the file is read back and its `schema_version`, `as_of` and project and job counts compared.
  It prints `Snapshot: <path> (as_of <stamp>, <n> projects, <m> jobs). Check: pass`, exit 0. A failed check or
  write prints `Snapshot: <path> Check: FAIL <reason>; not replaced, the previous file (if any) is kept.`, exit 1.
  A missing set folder, or a project not set up, is refused, exit 2.
- Readers on Windows: open, read and close the file promptly. A file held open delays the replace; after a few short
  tries the run fails and the previous file stays.
- The file's mode follows the umask, as any new file's does (POSIX).
