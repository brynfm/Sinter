# check: the routine

When: `testing.py status` shows a flag (OVER BUDGET, SLOWER, OVER PROCESSES, MORE PROCESSES, FELL BACK) or CHECK DUE (30 days, enough test
minutes since the last check, or the past over-budget, slower or process-count runs it names). The testing role runs it; fixes what it owns, hands the rest to owners
(`/sessions`), then records the check.

1. `python "${CLAUDE_SKILL_DIR}/testing.py" status`: flags, slowest tests, targets' last and median times.
2. Slowest tests and targets: make cheap (injected clock, small input, no sleeps, no real network), move to the full
   tier, or record why it stays. OVER BUDGET (or a past one CHECK DUE names): same, then revise the budget only
   from a fresh measurement. Cargo target: no JUnit, so `slowest` is empty: per-test times with
   `-Z unstable-options --report-time` and `RUSTC_BOOTSTRAP=1` in the test binary's environment, measuring only.
   Every pytest target slow from its first second: `python -m pytest -VV` lists the plugins that Python loads at each
   start and in each worker, other projects' too (`dash`: 0.7 s, 25 MiB each). Unused here -> `-p no:NAME` in the map's commands.
3. SLOWER, or a timeout: a run started on a busy CPU (`LOAD_CPU_PERCENT`; `status` shows it), or one run with fewer pytest workers (`workers` on its run line), raises neither flag. Compare the target's log with an earlier one; a new slow test or a machine effect. Slow with
   CPU free: `sessions.py strays` (handles; a Rust project 2026-10-30: 9.0 M vs 0.15 M quiet, one test file 22 -> 160 s),
   the temp folder's entry count, then an old test exe beside today's on this machine (code or machine). Profiling
   in a shared build folder: copy the test exe out first; run in place it blocks another session's link (LNK1104).
   OVER PROCESSES / MORE PROCESSES (Windows: processes the target's command started, record key `processes`, a conhost.exe per hidden console included): a test
   or script that starts one per case -> call in process or batch; meant -> set or raise `budget_processes`.
   A limit hit with neither a hang nor a new slow test, or a pass above 70% of it: `timeout_seconds` = 1.5 x the slowest run
   on record with every worker. One limit hit leaves the run's other targets going, a second stops it (a `--failed`
   rerun: never).
   Heavy runs take test slots (`testing_turn.py`): the count comes from the machine (`testing_slots.py` constants;
   env overrides `SINTER_TEST_SLOTS`, `SINTER_TEST_WORKERS`, `SINTER_TEST_RESERVE_THREADS`); a run takes the slots
   its `-n` needs; one that packs its targets (`side_by_side`) takes what they need together (a full tier: every slot), only while no other run
   could use a slot, and gives one back at its next target's end once one could (`testing_give_back.py`; not a caller
   whose call limit the slower run would pass); a one-command full tier of unknown memory takes all. Two
   small lanes beside them (`testing_short.py`): short runs, and longer ones whose targets go one at a time. A unit
   another worktree of the repo is running waits, unless the map has `side_by_side` and the unit is not `alone`
   (then both run, each with its own lock and temp folder). A run that finds no free
   slots waits (`WAIT_SECONDS`), then PAUSED 75.
   Not covered: direct pytest, live hooks, a sandbox with no writable state folder (lock file absent), WSL beside
   Windows, containers, an older installed runner; an older runner overlaps from its side (a new run never overlaps
   an old one).
   High memory set aside for a target (`peak_rss_bytes` of its run lines) after its cause was fixed: `testing.py
   forget-peaks TARGET --above GB --why "<commit, proof>"`, GB just above its normal peaks; proof = the test that made
   the peak, measured with the fix; a peak that test does not explain keeps counting: GB above
   it. Older worktrees without the fix still reach it: their new lines count.
4. FELL BACK: the top paths that forced full runs -> map them (target `paths`/`inputs`, `full_on`, `no_tests`).
   `testing.py check-map` until exit 0.
5. Dependents re-derived (manifests, `.uplugin`, `cargo metadata`); tests' outside reads re-grepped into `inputs`.
6. Tests checking nothing (no assert, assert on a fixture) or the same thing twice: name them to the owner.
7. Whole-system tests (real editor, real server, full app) in the targeted tier: move to the full tier.
8. Seams first: a module's interface tests (its seam) stay targeted; tests of its internals whose `paths` and
   `inputs` are unchanged 30 days and pass every run move to `tier: full` (one target per module's internals), unless
   they guard important behaviour (keep targeted, say why in the target's `note`). The moved target's `paths` = its
   test files only; the internals' source goes in its `inputs` (a `tier: full` target's own `paths` still select it).
   A seam target failing: run its internals' target by name (`--target`). A moved target whose internals fail a push
   batch, or change weekly, returns to targeted. Every file keeps a target. Record moved targets in the check's line.
9. Reuse misses: `status` runs of a target on a content id that passed earlier the same day, same head -> find why
   (an input hashed from a changing file, the age cap) and fix it in the runner or map.
10. Compare the project guide's gates with the scripts and map. The project's guide: CLAUDE.md
   with text of its own, else AGENTS.md. Check CI rules too (full suite before merge, never only after).
   Rule budget: a map without the `knowledge-budget` target (adopt step 2) is a finding for this role. Adopted
   before the target existed (never had it): add it, its command ending `budget --warn-only` (over items warn, exit
   0). Had it and lost it: add it back as adopt step 2 writes it, never `--warn-only`. A `--warn-only` target whose
   `knowledge.py budget` prints `budget: within`: drop the flag.
11. Line endings: `git ls-files --eol | grep i/crlf` -> any hit: `git add --renormalize .` on those paths, commit by
   pathspec (a CRLF blob in the index hashes differently from the worktree: reuse misses).
12. Tests' leftovers: the temp folder grows run by run -> the gate's run folder (adopt step 6), the helper to its owner.
13. Escapes: `python "${CLAUDE_SKILL_DIR}/testing.py" escapes` (fixes to landed work per month, by the stage that
   should have caught them). A stage with 2+ in a month -> one proposed change to that stage (brief, prompt, gate)
   sent to its owner (`/sessions`), never applied by the check. 0 over the window while commits land -> say so in
   one line.
14. Worth, every check: `python "${CLAUDE_SKILL_DIR}/testing.py" worth` prints the next test files to judge (most minutes for what they
   caught; `--top N`). That slice only, one file at a time, never the whole suite; a medium-effort agent per file when
   the session is long, its brief this step. Per file: read the tests and the module's interface; per test name the
   fault only it catches. Then:
   - keep: that fault is real, no cheaper test sees it.
   - shorten: same fault, less work (a table of cases in one process, one fixture for the file, no sleep, no
     real process or git repo where the interface takes plain values).
   - merge or delete: another test catches the same fault (proof: break the code for that fault in a copy, see the
     test that stays fail; not done -> keep), it pins wording or internals, or it flakes for good. Only by a kind the
     owner approved: `knowledge.py find --decisions delete tests`, else the project's guide; none found = none
     approved -> one question to the owner per new kind, with a count, never per test; that file gets no verdict yet.
   - Never delete or merge: tests of safety, data, history, money, security, deployment, concurrency; a test that caught
     a real bug (`caught in`, an `Escape:` fix, a bug named in the test). `worth` says some failed runs name no test
     file, or the project tests behind its landings: `caught in 0 jobs` proves nothing there, read the file's `git log`.
     Shorten those only with the same proof: the broken code still fails the shorter test.
   Changes = one job, its one run. Each file that stays: `testing.py worth --judged FILE... --verdict V --why "<fault>"`: it
   comes back after `JUDGED_DAYS`, or once a run of it costs `JUDGED_GROWTH` times as much (`testing_worth.py`).
   Report, one line: files judged, tests before -> after, minutes saved a week, kinds waiting for the owner.
15. Where the time goes: `python "${CLAUDE_SKILL_DIR}/testing.py" where`. Its last line says there is a gain and the line above it `offer: once` -> one
   question to the project's lead (none: the user), here and never inside a job: that last line, plus what a start
   costs (one job per change, each reviewed). Their answer: `testing.py where --answer yes|later|no --why "<words>"`;
   none = later, nothing waits for it. yes -> `${CLAUDE_SKILL_DIR}/speed.md`.
16. `testing.py checked`: records the check, clears CHECK DUE. In a Codex chat this, `worth --judged` and `where --answer` refuse: the user runs them in their own terminal.

Side by side (`full.side_by_side: true`): full-tier targets share the run's slots, several at once; so do the targets of a
targeted run of two or more. Off by default. Offer it only once this probe is done and fixed:
- Each target run alone (`--target NAME`): compare before and after the git status (porcelain, ignored files
  included), new or changed files under the home Claude config folder and the top of the temp folder: names only,
  never contents, never a credential file. A write outside its own run folder -> isolate it (own temp, port 0, own
  data folder).
- Timing: every test asserting elapsed wall time (grep `monotonic() -`, `perf_counter() -`, `performance.now`,
  `Date.now`) and every fixed short wait: bound >= 2 x real time -> fine; else an injected clock, a wait on the
  event, or `alone` on its target. Never a loosened bound; a wait that ends as soon as its condition holds may widen.
- The same target from two worktrees at once: `side_by_side` allows it. Prove each target twice at the same time, one
  copy per worktree; one that fails only then -> isolate it or `alone`.
- `"alone": true` (runs with no other target, last) only for a resource that cannot be split or a wall-clock timing
  test, reason in the target's `note`.
- Proof on one sha: a full `--fresh` with `SINTER_TEST_SLOTS=1`, then 3 side by side with no other run; median
  <= 0.7 x serial, every test passing; else leave it off.
Records: a target run beside others carries `beside`; SLOWER compares it with beside lines only, OVER BUDGET allows
`OVERLAP_FACTOR` (`testing_slots.py`). The full line's `seconds` = wall time when a unit ran beside another (the line
carries `lanes`), else the units' sum; both kinds are judged against one `budget_minutes`.

Shared tree (several sessions, one working tree):
- A gate script edit is live for every session at once, and content ids hash the working tree: another session's run
  tests it and counts as proof, or fails on it. Prove the edit by its self-check first (a worktree when it can break a
  run); commit once it holds.
- Costly run for an owner: owner sends `go: tree green at <hash>` and holds the tree; this role runs, replies `done`.
