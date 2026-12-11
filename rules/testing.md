# Testing: targeted while working, the full suite at key gates

Keep every test; run one only when a change could affect it; the full suite at key gates. Runner: `python
~/.claude/skills/testing/testing.py` (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where `python` is absent), for
a project with `.claude/tests.json`.
- Targeted = tests the change can affect: `testing.py run --since <BASE>`; no map -> the touched files' own test files
  plus the dependents a grep names, in the report; never the project's gate script. Per step, task end, fix; a reviewer
  reads the record, never re-runs.
- One named test or target ("run test X") is targeted, never a key gate: `testing.py run --one TARGET TEST` (a target), `--target NAME`, else the stack's
  runner on that test alone. Never `--files <a test file>`: it selects every target that reads the file.
- Full = `testing.py run --full` (no map: the project's full gate), only at a key gate: end of a plan or stage (after its
  final fix pass), before merge to main, milestone close, the user asks for the full suite by name. Release, deploy,
  go-live: `--full --fresh`.
- A task that changes what a person sees or runs (UI, a command's output or effect, a page) ends with one real run of
  that use (the `run` skill, or the command or page itself), its result quoted in the report; tests alone do not close
  it. Docs-only or internal: none. Cannot run here (needs the user's device, account or eyes) -> unverified, and why.
- Never twice on the same code: REUSED = the runner checked this code's id now, same machine, within the age cap. The
  controller quotes `testing.py status --json` record lines by `who`, runs only what changed since.
- Runner exit 2 NOT COVERED = paths no target reads: run the affected targets by name (`--target`) or add the paths
  to the map; full only when the change cannot be placed at all. Docs-only -> none, unless a test reads the doc.
- Long run: `run --plan` first; foreground, tool timeout covering its expected time; never backgrounded and polled.
  In a background agent a command past 3 min moves to the background by itself (2.1.318): wait for its notice.
- A test: one behaviour, least cost: injected clock, small input, whole-system tests in the full tier only.
- A test of a bug that deletes, overwrites or writes outside the test: confine it (temp working folder, every root
  redirected, a guard) before its first failing run.
- Exit 3 CANNOT RUN = unverified, report it, never "fix the tests". Exit 75 PAUSED = hold (heavy-work rule).
- OVER BUDGET, SLOWER, FELL BACK, CHECK DUE -> the project's testing role (skill `testing`, check mode).
- Precedence: overrides every skill's or prompt's demand for the whole suite between key gates: superpowers
  test-driven-development, verification-before-completion, executing-plans (`task-done ... -- <test command>`),
  subagent-driven-development, dispatching-parallel-agents. In each, the command is the targeted one above; a plan's per-task test command is that
  command; its PASS and REUSED lines are the fresh evidence they ask for. A full run outside a key gate is a defect: report it.
  Only a project's CLAUDE.md naming key gates and when each runs (a line giving one command for all work is the full
  gate, not a naming), or the user, says otherwise.

