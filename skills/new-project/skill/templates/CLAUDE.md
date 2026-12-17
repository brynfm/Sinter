# <code name>

<!-- From the new-project skill. Terse, for Claude: rules first. Replace every <...>. -->

## What it is

<One paragraph: what it does, who uses it, the smallest thing the user can try. Source: `docs/design/design.md`.>

Confidential paths (kept out of git; prompts, notes and shared text cite them, never their content): <the gitignored paths, or delete this line>.

## Names

- Code name: `<code name>`. Used for the folder, repo, packages, modules, executables, file names, env vars `<CODE>_...`, config keys, data folders, session names.
- Product name: one source, never copied here: `docs/design/design.md` Names until the first plan, then <its code source>; a rename changes that source, the README, the design document's Names and title, the project overview's first line and people pages (grep people docs for the old name), with one decision note; no file, folder, module, env var, session or repo is renamed.
- Never: the product name in a file, folder, module, identifier, env var or config key name, or typed in code outside its source.

## How work is checked

The user reviews no code: nothing is verified until these gates pass; a claim of done names the gate that proved it.

| Gate | Command | Proves |
|---|---|---|
| build | `<command>` | <compiles or bundles> |
| test, targeted | `python ~/.claude/skills/testing/testing.py run --since <BASE>` | <the tests a change can affect pass; while working> |
| test, full | `<command>` (budget `<minutes>`) | <every test passes; a minimum count guarded; at key gates only> |
| run | `<command>` | <starts, does the smallest path, exits clean> |

Each gate exits non-zero on failure, prints only failures and one summary line naming its log, and writes its full
output to `<log folder>`.

Tests run in a temp folder, behind a suite-wide guard (`<the guard: e.g. conftest fixture>`) that fails any test
deleting or overwriting the project's real data. A test of a delete or overwrite bug is confined before its first
run: the red run executes the bug.

## Done means

Built, its targeted tests green (one run, when the job is finished), committed by pathspec; the full gates at
publish, at this project's key moments (name them here) and when the user asks. The first plan writes `.claude/tests.json` (`testing` skill, adopt mode). Docs
and knowledge updated where the work changed them.

## Architecture rules

- <Where code lives, one rule per line.>
- <What the project never does, and why.>
- Tuning values live in <source: table, config or ini path>; docs name the cell, never copy the value.

## Areas

Area rules in `.claude/rules/areas/` load when work touches their files. One line each:

- `<area>.md`: <what it covers>
