---
name: testing
description: Use when giving a project its test map, when a test run flags OVER BUDGET, SLOWER, FELL BACK or CHECK DUE, or as a project's testing role: adopt mode writes .claude/tests.json, check mode is the routine that keeps tests cheap and the map whole.
---

# testing: run what a change can affect; reuse a passed run on identical content

Runner: `python "${CLAUDE_SKILL_DIR}/testing.py"` (`python3` where `python` is absent), from the project folder.
Tiers (targeted per step and task, full only at key gates): the `testing` rule. This skill = the map and the routine.

**Role:** the project's `tests` session (else the only session) owns `.claude/tests.json`, the budgets, slow and flaky
tests, the test lines in its CLAUDE.md, CI test rules. Never changes what another session's feature tests mean: hands
findings to their owners.

**Commands:**
- `testing.py run`: changed paths -> targets -> run or REUSED. Pick one: `--since REF`, `--files P...` (folder =
  its files), `--full`; none = since the last passed full run. `--fresh` reuses nothing; `--plan` prints selection,
  reuse, expected time, runs nothing; `--json` one object; `--no-record` (CI).
- `testing.py status`: last runs, times, slowest, flags (`--json`; `--all` = every project on this machine).
- `testing.py check-map`: every file's category; exit 1 while any is unmatched (`--tracked`: ignore untracked).
- `testing.py checked`: records a routine check (clears CHECK DUE).

**Exit codes:** 0 = PASS or REUSED. 1 = a failure or timeout: fix it. 2 = map error: the reason names the field.
3 = CANNOT RUN (a program missing): unverified, report it, never "fix the tests". 75 = PAUSED, machine busy: held,
not failed; do lighter work (heavy-work rule).

**Map** `.claude/tests.json`, version 1: `full` (`budget_minutes`; no `command` = every target), `targets` (name,
paths, argv `command`, `inputs`, budgets, `junit`), `no_tests`, `full_on` (full tier; keys every id), `shared_inputs`.
An unmatched path -> the full tier. Placeholders: `{python}` = the running Python; `{junit}` = the report file
(`junit: true`); `{node}` = `CIDE_NODE`, else `node` on PATH, else VS Code's own runtime (`ELECTRON_RUN_AS_NODE=1` set
for that case only); none found -> CANNOT RUN.

**Record** (per machine, never committed): `{claude}/cide/tests/<repo>/` (`CIDE_TESTS_DIR` overrides): `runs.jsonl`,
`status.json`, logs. Reuse = same content id, this machine, within `reuse_max_age_hours` (24). `CIDE_TESTS_NOW` =
a test-only clock override: never set it in a real run.

**Flags** -> check mode: OVER BUDGET (full run past `budget_minutes`, a target past `budget_seconds`), SLOWER (1.5x
its recent median), FELL BACK (unmatched paths forced full runs), CHECK DUE (30 days since `checked`, or a flag
raised since: named until `checked`).

**Modes**, read only the file for the job:
1. `${CLAUDE_SKILL_DIR}/adopt.md`: the project has no `.claude/tests.json`.
2. `${CLAUDE_SKILL_DIR}/check.md`: a flag is raised, or CHECK DUE.
