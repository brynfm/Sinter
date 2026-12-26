# private-data: the Pi route (Claude Code only)

Read when `sessions.py pi models` lists a local model, or the machine privacy store trusts a model. Chat: rule 2 whole;
this page is not in the chat pack.

## Rule 2 exception

Pi may read the real file, on a model the private-run gate passes. Claude never does: rules 2-4 hold for Claude, at
every level. Never open, list, search, print, copy or attach the real file or a run's folders, by any tool or shell.
Claude works on what the run hands back: stand-in, headers, result status.

Gate = code, never Claude's judgement: the model's trust >= the rule for the path's level (rules: the machine store's
`privacy-rules.json`); no trusted store -> a model `pi local setup` made, on this machine or the user's own network.

## Level of the file

- Path under marks: highest mark covering it (folder, file, glob). A narrower mark never lowers a wider one.
- Path under no mark, in a project or outside every project (rule 5): `restricted`, always.
- No level flag on the run: a level the user names takes effect only through a mark (`privacy mark <path> --level
  <level>`, below), and marks exist only inside a project. Outside every project: `restricted` holds, whatever the
  user names; say so.
- Confidential by rule 1 -> a model trusted `machine`, unless the user's named level is already marked.

## Marks

- `sessions.py privacy mark [<path|glob>] [--level own|personal|restricted]`, run in the project: marks a path in
  that repo only (no mark outside a project). Plan only; `--apply` does it. No path -> makes `private/` and marks it.
  Default `restricted`; a lower `--level` only on the user's word; never suggest lowering.
- Mark a folder, not a file or a glob. A folder mark gives `result` its `<folder>/pi-out/` place. A file or glob mark
  (e.g. `*.xlsx`) covers every matching path: an `--out` it covers is refused (`refused-out`), and a project file
  under it alone gets no `result` place (`refused-out`).
- Mark = `.claude/privacy.json` `private` entry, `.gitignore` line, Read deny, project-guide block. Already tracked ->
  plan says so; `--untrack` (with `--apply`) only on the user's yes.
- `sessions.py privacy unmark <path|glob>`: the user's own terminal only (plan, then `--apply`). Never run it; give
  the user the line when they ask to take a mark out.

## Run

`sessions.py pi run j<id> --private <path> --want stand-in|headers|result --model <name> --tier <tier> --brief <file>
[--out <folder>]`

- `j<id>`: an open job of this session, first argument, as `j` + its number (`sessions.py jobs` lists yours). None
  open -> make one by the sessions skill first; never a guess.
- `<path>` from the user; never found by listing a folder.
- `stand-in`, `headers`: `.csv` or `.xlsx` only, `--out` needed: a folder outside every mark. Other file kinds: no
  stand-in; structure from the user in words.
- `stand-in` -> `<out>/stand-in.xlsx`, every value made by code from the file's shape. Then step 4 as for the page:
  `python "${CLAUDE_SKILL_DIR}/scripts/check_stand_in.py" <file>` before reading it; exit 0 =
  `Stand-in from Pi generator <version>.` -> build on it (step 5).
- `headers` -> `<out>/headers.json`: sheet and column names, column kinds, shape bands, row counts.
- `result`: Pi applies Claude's build (made and checked on the stand-in; the brief names it) to the real file. Output
  goes to a `pi-out/<run>/` folder, never handed over; the user opens it:
  - file outside every project: beside the file, `<file's folder>/pi-out/<run>/`; no mark needed.
  - file in a project under a folder mark: `<nearest marked folder>/pi-out/<run>/`.
  - file in a project under no mark, or under a file or glob mark only: `refused-out`; mark its folder first.
- `result` status, all Claude gets: per output its name, size and rows per sheet, plus one error class. A name that
  fails the name shape or hits a private-names list (or the lists cannot be read) is withheld; its size and rows stay.
- No `--test` on a private run: refused (a test would run code outside the Pi guard). Check the build on the stand-in
  first; the user checks the result.
- `--resume` refused: start a new run.
- `pi status <run>` prints the record; `pi clean <run>` removes its folders. `pi report`, `pi diff`, `pi verdict`,
  `pi land` refuse a private run.

## Reasons (the record's `reason`, code-chosen)

- `done`: output ready (stand-in, headers) or result status in the record.
- `refused-no-deny`: this machine's run-folder deny is not in its settings: install this machine's Sinter settings,
  then run again. Every private run waits for it.
- `refused-level`: model trusted below the path's rule -> a model trusted for that level. Never lower the level.
- `refused-local-only`: no trusted store and the model is not a local one `pi local setup` made -> a local model.
- `refused-store`: store present, not judged by this version -> no private run; tell the user.
- `refused-out`: `--out` under a mark, or `result` on a project file under no folder mark -> fix as the line says.
- `schema-refused`: Pi's description of the file failed the checks; nothing handed over. Run again, or structure from
  the user in words.
- `model-changed`: the model entry changed after the gate -> run again.
- `worker-failed`, `stopped`: run ended with no output -> `pi status <run>`; run again or tell the user.
- `test-failed`: not produced while private runs take no test command.
