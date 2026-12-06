---
name: testing
description: "Use when giving a project its test map, when a test run flags OVER BUDGET, SLOWER, FELL BACK or CHECK DUE, or as a project's testing role: adopt mode writes .claude/tests.json, check mode is the routine that keeps tests cheap and the map whole."
---

# testing: run what a change can affect; reuse a passed run on identical content

Runner: `python "${CLAUDE_SKILL_DIR}/testing.py"` (`python3` where `python` is absent), from the project folder.
Tiers: the `testing` rule. Here: the map, the routine.

**Role:** the project's `tests` session (else the only session) owns `.claude/tests.json`, the budgets, slow and flaky
tests, the test lines in its CLAUDE.md, CI test rules. Hands another session's feature-test findings to their owners.

**Commands:**
- `testing.py run`: changed paths -> targets -> run or REUSED. Pick one: `--since REF`, `--files P...` (folder =
  its files), `--full`, `--target NAME...` (exactly these), `--one TARGET TEST` (unrecorded); bare `run`: error.
  Low priority (`SINTER_TESTS_NORMAL_PRIORITY=1`: normal); a 30 s+ target waits for a free machine; one run per target. `--fresh` reuses nothing; `--plan`; `--json`; `--no-record`.
- `testing.py status`: runs, times, slowest, flags (`--json`; `--all`).
- `testing.py check-map`: every file's category; exit 1 while any is unmatched (`--tracked`).
- `testing.py checked`: records a check (clears CHECK DUE).
- `testing.py sizes`: code files past the line limits (`fileLines`); exit 1 = one new or grown past hard
  (`--since REF`). `run` lists changed ones.

**Exit codes:** 0 = PASS, REUSED, or NOTHING TO TEST. 1 = a failure or timeout: fix it.
2 = map error, bad `--since`, nothing changed, NOT COVERED paths: the reason says.
3 = CANNOT RUN: unverified, report it, never "fix the tests". 75 = PAUSED, machine busy: held, not failed.

**Map** `.claude/tests.json`, version 1: `full` (`budget_minutes`; no `command` = every target), `targets` (name,
paths, argv `command`, `one`, `tier: full`, `inputs`, budgets, `junit`), `no_tests`, `full_on` (full tier; keys every id), `shared_inputs`.
`tier: full`: `inputs` wait for the full tier, `paths` still select. Placeholders: `{python}` = the running Python; `{junit}` = the report file
(`junit: true`); `{node}` = `SINTER_NODE`, else `node` on PATH, else VS Code's runtime (`ELECTRON_RUN_AS_NODE=1`); none found -> CANNOT RUN.

**Record** (per machine, uncommitted): `{claude}/sinter/tests/<repo>/` (`SINTER_TESTS_DIR`). Reuse = same content id, within `reuse_max_age_hours`. `SINTER_TESTS_NOW`: test clock, never in a real run. A pause adds a `kind: paused` line; runs add `peak_rss_bytes`.

**Flags** -> check mode: OVER BUDGET, SLOWER (1.5x
its recent median), FELL BACK (full_on forced full runs), CHECK DUE (30 days since `checked`, or a raised flag).

**Modes** (read only the job's file):
1. `${CLAUDE_SKILL_DIR}/adopt.md`: the project has no `.claude/tests.json`.
2. `${CLAUDE_SKILL_DIR}/check.md`: a flag is raised, or CHECK DUE.
