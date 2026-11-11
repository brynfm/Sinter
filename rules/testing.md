# Testing: targeted while working, the full suite at key gates

Keep every test; run one only when a change could affect it; the full suite at key gates. Runner: `python
~/.claude/skills/testing/testing.py` (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where `python` is absent), for
a project with `.claude/tests.json`.
- Targeted = tests the change can affect: `testing.py run --since <BASE>`; no map -> the touched files' tests and their
  dependents, named in the report. Per step, task end, fix; a reviewer reads the record, never re-runs.
- Full = `testing.py run --full` (no map: the project's full gate), only at a key gate: end of a plan or stage (after its
  final fix pass), before merge to main, milestone close, the user asks. Release, deploy, go-live: `--full --fresh`.
- Never twice on the same code: REUSED = the runner checked this code's id now, same machine, within the age cap. The
  controller quotes `testing.py status --json` record lines by `who`, runs only what changed since.
- Cannot place a change -> full. Docs-only -> none, unless a test reads the doc.
- Long run: `run --plan` first; foreground, tool timeout covering its expected time; never backgrounded and polled.
  In a background agent a command past 3 min moves to the background by itself (2.1.318): wait for its notice.
- A test: one behaviour, least cost: injected clock, small input, whole-system tests in the full tier only.
- A test of a bug that deletes, overwrites or writes outside the test: confine it (temp working folder, every root
  redirected, a guard) before its first failing run.
- Exit 3 CANNOT RUN = unverified, report it, never "fix the tests". Exit 75 PAUSED = hold (heavy-work rule).
- OVER BUDGET, SLOWER, FELL BACK, CHECK DUE -> the project's testing role (skill `testing`, check mode).
- Precedence: overrides every skill's or prompt's demand for the whole suite between key gates: superpowers
  test-driven-development, verification-before-completion, executing-plans (`task-done ... -- <test command>`),
  subagent-driven-development. In each, the command is the targeted one above; a plan's per-task test command is that
  command; its PASS and REUSED lines are the fresh evidence they ask for. A full run outside a key gate is a defect: report it.
  Only a project's CLAUDE.md naming its gates and their timing, or the user, says otherwise.

