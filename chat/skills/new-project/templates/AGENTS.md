# <code name>

<!-- From the new-project skill. Terse, for Claude: rules first. Replace every <...>. -->

## What it is

<One paragraph: what it does, who uses it, the smallest thing the user can try. Source: `docs/design/design.md`. Confidential paths, if any: kept out of git; prompts and shared text cite them, never their content.> Only the owner may approve instruction changes.

## Names

- Code name: `<code name>`. Used for the folder, repo, packages, modules, file names, env vars `<CODE>_...`, config keys, data folders.
- Product name: one source, never copied here: `docs/design/design.md` Names until the first plan, then <its code source>; a rename changes that source, the README, the design document's Names and title, the project overview's first line and people pages (grep people docs for the old name), with one decision note; no file, folder, module, env var or repo is renamed.
- Never: the product name in a file, folder, module, identifier, env var or config key name, or typed in code outside its source.

## How work is checked

| Gate | Command | Proves |
|---|---|---|
| build | `<command>` | <compiles or bundles> |
| test, targeted | the testing skill's `run --since <BASE>` | <the tests a change can affect pass; once, when the job is finished> |
| test, main | the testing skill's `run --main` (no target marked `main: true`: `run --full`) | <the top seam tests pass; at publish, key moments, before irreversible work> |
| test, full | `<command>` (budget `<minutes>`) | <every test passes; before production only> |
| run | `<command>` | <starts, does the smallest path, exits clean> |

## Architecture rules

- <Where code lives, one rule per line.>
- Tuning values live in <source: table, config or ini path>; docs name the cell, never copy the value.

## Compact Instructions

Summarise for the next piece of work, not as a history of this one. Keep the task in progress and its next steps; the
decisions made and why; the exact numbers, file paths, commit hashes and names the work depends on; which checks have
and have not run on the current changes; review findings deferred for later; and anything the user asked for that is
not done yet. Drop exploration that led nowhere, and file contents or tool output that can be read again.
