# testing: run what a change can affect; reuse a passed run on identical content

Three tiers: when a job is finished, once, the tests a change can affect (none while building; after a failure only
what failed); the main run, the top seam tests (`main: true` in the map, at most half of all; none marked: the whole
suite), for a release, before irreversible work, or when the user asks; the whole suite only before production. A test checks one behaviour at the least cost: an injected clock, a small
input; whole-system tests (a real server, a full app) belong to the full tier only.

## In chat

No repository or test runner here: choose tests by reading the change.

- List what changed: files, functions, data, config.
- For each, the tests that exercise it: its own tests, then tests of anything that imports or reads it (a shared
  helper or config file reaches every test that loads it). A change you cannot place -> the whole suite.
- Name the tests chosen and why, run them where the sandbox can (a test file the user uploaded, run with its own
  command), and report each result. Not run -> say so: unverified.
- A doc-only change runs no tests, unless a test reads that doc.

## In Claude Code

`<skill folder>` = the folder this file was read from; every path below is relative to it. Runner:
`python <skill folder>/testing.py` (`python3` where `python` is absent), from the repo root. The map is the repo's
`.claude/tests.json`; none yet -> read `<skill folder>/adopt.md` and write one.

- `python <skill folder>/testing.py run --since <BASE>`: the targets the paths changed since BASE (dirty and untracked
  included) can affect; once, when the job is finished. BASE = the commit the work started from.
- `python <skill folder>/testing.py run --target NAME...`: exactly these targets, never escalates.
- `python <skill folder>/testing.py run --one TARGET TEST`: one named test through the target's `one` command; unrecorded.
- `python <skill folder>/testing.py run --plan`: what would run, what is reused, the expected time; runs nothing. Use
  it before a long run.
- `python <skill folder>/testing.py run --main`: the targets marked `main: true`; an error when none is.
- `python <skill folder>/testing.py run --full`: every target (a pass on identical code is reused), before production, or
  as the main run when no target is marked `main: true`.
- `python <skill folder>/testing.py check-map`: every file's category; exit 1 while any path matches no target,
  `full_on` or `no_tests`.
- `python <skill folder>/testing.py status`: last runs, times, slowest tests, flags.
- `python <skill folder>/testing.py sizes`: code files past the soft or hard line limit (`fileLines` in the map);
  exit 1 when a file new or grown since HEAD (`--since REF`) is past hard: split it along a seam first.
- `python <skill folder>/testing.py shape`: comment share, history and function growth a change adds (`codeShape`);
  exit 1 on a FAIL (`--since REF`, `--job ID`; `--all`: standing files).
- `python <skill folder>/testing.py findings --review R... --ledger L...`: each review finding id fixed (an
  existing commit) or ruled (a commit or path); exit 1 when one is open, unproven or has no id.
- `python <skill folder>/testing.py done-when FILE`: plan or brief items naming no command+exit, file or number;
  exit 1 when a task names none. (`models` is left out: it reads this machine's subagent transcripts.)

Exit codes: 0 = PASS, REUSED, or NOTHING TO TEST (no target reads the paths: nothing proven). 1 = a failure or
timeout: fix it. 2 = map error, bad `--since`, nothing changed, or NOT COVERED paths: the reason says which.
3 = CANNOT RUN (a program missing): unverified, report it, never "fix the tests".

Record: kept in the home folder, outside the repo; nothing to set, and it goes with the machine when the session
ends. REUSED = this content passed earlier in this session: quote that line as the proof, never run it again.

Shallow clone: a cloud session's clone may hold one commit, so `--since HEAD~1` finds no parent and the full tier runs
(the output says shallow clone). Use `--since origin/<default branch>` (`git symbolic-ref --short
refs/remotes/origin/HEAD` names it), or deepen first with `git fetch --deepen 20`; `--since HEAD~1` on one commit =
the full tier.

Flags in a run's output:
- OVER BUDGET: the full run took longer than `budget_minutes`, or a target longer than its `budget_seconds`. Name the
  slowest tests (`status`) and make them cheaper; change a budget only from a fresh measurement.
- SLOWER: a target took 1.5x its recent median. Compare its log with an earlier one: a new slow test, or a busy
  machine (run it again once).
- FELL BACK: changed paths no target claims forced the full tier. Map them (a target's `paths` or `inputs`,
  `full_on`, `no_tests`), then `check-map` until it exits 0.
- CHECK DUE: 30 days or many test minutes since the map's last routine check, or a flag raised since. Fix what the other flags name; say
  in the report that it is due. In a cloud session no routine check has run, so CHECK DUE means a flag above was
  raised in this session: fix what it names; say in the report that it is due.
