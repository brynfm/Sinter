# <Project>

<!-- From the new-project skill. Terse, for Claude: rules first. Replace every <...>. -->

## What it is

<One paragraph: what it does, who uses it, the smallest thing the user can try.>

## How work is checked

| Gate | Command | Proves |
|---|---|---|
| build | `<command>` | <compiles or bundles> |
| test, targeted | the testing skill's `run --since <BASE>` | <the tests a change can affect pass; while working> |
| test, full | `<command>` (budget `<minutes>`) | <every test passes; at key gates only> |
| run | `<command>` | <starts, does the smallest path, exits clean> |

## Architecture rules

- <Where code lives, one rule per line.>
- Tuning values live in <source: table, config or ini path>; docs name the cell, never copy the value.

## Compact Instructions

Summarise for the next piece of work, not as a history of this one. Keep the task in progress and
its next steps; the decisions made and why; the exact numbers, file paths, commit hashes and names
the work depends on; which checks have and have not run on the current changes; review findings
deferred for later; and anything the user asked for that is not done yet. Drop exploration that led
nowhere, and file contents or tool output that can be read again.
