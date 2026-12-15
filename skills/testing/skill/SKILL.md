---
name: testing
description: "Use when giving a project its test map, when a test run flags OVER BUDGET, SLOWER, FELL BACK or CHECK DUE, when checking review findings, done-when lines or subagent models, or as a project's testing role: adopt mode writes .claude/tests.json, check mode keeps tests cheap and the map whole."
---

# testing: run what a change can affect; reuse a passed run on identical content

Runner: `python "${CLAUDE_SKILL_DIR}/testing.py"` (`python3` where `python` is absent), from the project folder.
Tiers: the `testing` rule.

**Role:** the `tests` session (else the only one) owns `.claude/tests.json`, budgets, slow and flaky tests,
project guide test lines (see adopt.md), CI test rules; feature-test findings go to their owners.

**Commands:**
- `testing.py run`: changed paths -> targets -> run or REUSED. Pick one: `--since REF`, `--files P...`, `--full`, `--target NAME...` (exactly these),
  `--one TARGET TEST` (unrecorded).
  Low priority (`SINTER_TESTS_NORMAL_PRIORITY=1`: normal); a 30 s+ target waits for a free machine. `--fresh` reuses nothing; `--plan`; `--json`; `--no-record`.
- `testing.py status`: runs, times, slowest, flags (`--json`; `--all`).
- `testing.py check-map`: every file's category; exit 1 while any is unmatched (`--tracked`).
- `testing.py checked`: records a check (clears CHECK DUE).
- `testing.py sizes`: code files past the line limits (`fileLines`); exit 1 = one new or grown past hard
  (`--since REF`).

**Review checks** `findings`, `done-when`, `models`: read-only, 1 = flagged; `--help` each. `escapes`: read-only
count, exit 0.

**Exit codes:** 0 = PASS, REUSED, or NOTHING TO TEST. 1 = a failure or timeout: fix it.
2 = map error, bad `--since`, nothing changed, NOT COVERED: the reason says.
3 = CANNOT RUN: unverified, report it, never "fix the tests". 75 = PAUSED, machine busy: held, not failed;
heavy runs go first-come; on `reserved`: `testing.py turn --wait` (foreground), then run at once.

**Map** `.claude/tests.json`, version 1: `full` (`budget_minutes`; no `command` = every target), `targets` (name,
paths, argv `command`, `one`, `tier: full`, `inputs`, budgets, `junit`), `no_tests`, `full_on` (full tier; keys every id), `shared_inputs`.
`tier: full`: `inputs` wait for the full tier, `paths` still select. Placeholders: `{python}` = the running Python; `{junit}` = the report file
(`junit: true`); `{node}` = `SINTER_NODE`, else `node` on PATH, else VS Code's runtime (`ELECTRON_RUN_AS_NODE=1`); none found -> CANNOT RUN.

**Record** (per machine): `{claude}/sinter/tests/<repo>/` (`SINTER_TESTS_DIR`). Reuse = same content id within `reuse_max_age_hours`. `SINTER_TESTS_NOW`: test clock, never in a real run. Pauses add `kind: paused`; runs `peak_rss_bytes`.

**Flags** -> check mode: OVER BUDGET, SLOWER, FELL BACK, CHECK DUE.

**Modes** (read only the job's file):
1. `${CLAUDE_SKILL_DIR}/adopt.md`: the project has no `.claude/tests.json`.
2. `${CLAUDE_SKILL_DIR}/check.md`: a flag is raised, or CHECK DUE.
