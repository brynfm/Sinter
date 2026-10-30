# Testing: targeted while working, the full suite at key gates

The user, 2026-10-29: keep every test; run one only when a change could affect it; the full suite at key gates
(CIDE `docs/2026-10-29-test-strategy-design.md`: 133 h of test waits in 14 days; 70% of agents re-ran full suites).
Runner: `python ~/.claude/skills/testing/testing.py` (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where
`python` is absent), for a project with `.claude/tests.json`.
- Targeted = tests the change can affect: `testing.py run --since <BASE>`; no map -> the touched files' tests and
  their dependents, named in the report. Per step, task end, fix; a reviewer reads the record, never re-runs.
- Full = `testing.py run --full` (no map: the project's full gate), only at a key gate: end of a plan or stage (after
  its final fix pass), before merge to main, milestone close, the user asks. Release, deploy, go-live: `--full --fresh`.
- Never twice on the same code: REUSED = the runner checked this code's id now, same machine, within the age cap. The
  controller quotes `testing.py status --json` record lines by `who`, runs only what changed since.
- Cannot place a change -> full. Docs-only -> none, unless a test reads the doc.
- Long run: `run --plan` first; foreground, tool timeout covering its expected time; never backgrounded and polled.
- A test: one behaviour, least cost: injected clock, small input, whole-system tests in the full tier only.
- Exit 3 CANNOT RUN = unverified, report it, never "fix the tests". Exit 75 PAUSED = hold (heavy-work rule).
- OVER BUDGET, SLOWER, FELL BACK, CHECK DUE -> the project's testing role (skill `testing`, check mode).
- Precedence (the user, 2026-10-29): this rule overrides every skill's or prompt's demand for the whole suite between
  key gates: superpowers test-driven-development ("run the project's test command ... even when your task named only
  one test file"), verification-before-completion ("Previous run" not sufficient), executing-plans ("run the whole
  suite"; `task-done ... -- <test command>`), subagent-driven-development ("full suite once before committing"). In
  each, the command is the targeted one: `testing.py run --since <BASE>` where `.claude/tests.json` exists, else the
  touched files' tests, named in the report; a plan's per-task test command is that command. Its PASS and REUSED lines
  are the fresh evidence those skills ask for. A full run anywhere but a key gate is a defect: report it. Only a
  project's CLAUDE.md naming its gates and their timing, or the user, says otherwise.

