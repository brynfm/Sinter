# Testing

- While building: no test runs, no test-first ceremony.
- New test only where none covers the module and a break hurts (data, history, money, timing, security, deployment).
- A failing test is fixed or reported, never loosened or deleted to pass.
- A finished job gets one targeted run: `python ~/.claude/skills/testing/testing.py run --since <BASE> --job j<id>`
  (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where `python` is absent); after a fix `run --failed`. No
  `.claude/tests.json`: the touched files' own tests, once. A review or security look before the landing: fixes and last
  wording edits first, then that run. Waits, exit codes: `{rules}/testing.md`.
- Failures in code you did not touch: report, never fix.
- Risky work (history, data, security, deployments) passes its run before landing.
- What a person sees or runs: use once for real, quote the result.
- A test of a bug that deletes, overwrites or writes outside the test: confine it (temp working folder, every root
  redirected, a guard) before its first failing run.
- Overrides any skill asking for more runs; only the project's guide or user adds.

