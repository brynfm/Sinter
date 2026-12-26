# adopt: give a project its map

Goal: `.claude/tests.json` committed, `check-map` clean, the full run measured, the project guide naming the tiers.

The project's guide: CLAUDE.md with text of its own, else AGENTS.md. Keep the Claude
import and managed sections intact. Guide edits require owner approval. The testing rule still governs gate exceptions.

1. Read the stack's layout, not the code: packages, crates, plugins, modules, each test folder, the gate scripts.
2. Targets: one per package/crate/plugin/module with tests. `command` = argv list, run from the project root, no
   shell, no globs (list files); `{python}`, `{node}`, `{junit}`, `{basetemp}` placeholders. Pytest:
   `--junitxml={junit}` + `"junit": true` (per-test times feed `slowest`); `--basetemp {basetemp}` (own temp
   folder per target: pytest's shared temp cleanup otherwise bills the next run; new and empty each run: no cache there).
   Every map gets the rule-budget target (rule files and guides fit their budgets), `budget_seconds` from step 8:
   `{"name": "knowledge-budget", "beside": true, "paths": [".claude/rules/**", "**/.claude/rules/**", "CLAUDE.md", "**/CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "**/AGENTS.md", "**/AGENTS.override.md"], "command": ["{python}", "{knowledge}", "budget"]}`.
   `{knowledge}` = knowledge.py beside this skill; none there -> CANNOT RUN (step 11). `beside: true`: `covers: "all"`
   leaves it out, the full tier runs it anyway.
3. `keys` (optional) = files that change the target's id without selecting it: a part split off a big suite lists
   the shared code there, so a full run never reuses its old pass. `paths` = the target's own files. `inputs` = files outside it that its tests read or import: grep the tests for
   parent paths, `require(`, imports, fixtures. A doc a test reads goes in that target's `paths`/`inputs`, never
   `no_tests`. A gitignored file never keys an id or selects a target: a test reading one -> un-ignore it, or carry
   its version in `tool_versions`/`env_keys`. A test that skips when an optional tool is missing: add a
   `tool_versions` command printing the tool's version, or `none` when missing (found the way the test finds it):
   installing it changes every id, so the skipped pass is never reused. A JUnit report of only skipped tests passes
   but is never reused.
4. Dependents: derive where the stack can (`cargo metadata`, package manifests' dependencies, `.uplugin` `Plugins`
   arrays: a dependency's paths join the dependent's `inputs`); hand-write else, one line in the map's commit message
   says how. Cargo workspace: `cargo test -p` resolves features for the chosen packages only, so a subset can build
   every changed crate twice: measure; the fix that held: compile `--workspace`, filter which binaries run. Most crates
   in one target: targeted runs save little (a Rust project 2026-10-30: 13 of 17 crates, ~90 s, full tier ~50 s more):
   measure before splitting.
5. `no_tests`: docs, history, plans no test reads. `full_on`: files that change everything (build config, lockfiles,
   `.gitattributes`, CI): a change forces the full tier and joins every reuse id. `shared_inputs`: files every target
   reads (a shared conftest, a toolchain pin).
   `tool_versions` / `env_keys`: tool versions and env values a result depends on (joins every reuse id).
   `first_look` (optional): list of argvs, a few seconds of cheap checks (lists, pins, copies) that often fail a
   job's run: go before a heavy run queues; a failure ends it, unrecorded. Its tests stay in their targets too.
   `risky` (optional): globs of shared code where a missed fault costs most (stores, locks, history, deploys,
   guards): a fix there makes `run --failed` run every test that reads it again, not only what failed.
   An older runner refuses a map with a key it does not know: update Sinter on every machine of the project first.
   `fileLines` (optional): `{"soft": N, "hard": N, "exempt": [globs]}` replaces `testing.py sizes`' line limits
   (defaults: `SOFT_LINES`, `HARD_LINES` in testing_sizes.py); `exempt` adds to its tests, generated, vendored globs.
   `codeShape` (optional): `testing.py shape` limits (defaults: constants in testing_shape.py); `exempt`:
   `[{"glob", "measure", "reason"}]`, a reason each (the map owner's OK).
6. Full tier: the gate script's real command -> `full.command`, `covers` = `"all"` or the target names it runs (read
   the script, not its name; never `knowledge-budget`: a beside target, the map loader refuses it in a list). No such script -> omit `command`: the full tier runs every target. The gate's own checks:
   tests' temp = a folder of the run's (TEMP/TMP or TMPDIR, set after the compile, gone with the run), and a passing
   run fails on anything left in it (a Rust project 2026-10-30: ~281,000 folders had piled up unseen; 8 runs since, no
   false alarm). A self-check script: a case that throws fails it (PowerShell try/finally with no catch skips the
   rest and still prints PASS).
   `full.side_by_side` stays off here: check.md "Side by side" says when to offer it.
7. `python "${CLAUDE_SKILL_DIR}/testing.py" check-map` until exit 0: each UNMATCHED group -> a target, `full_on` or
   `no_tests`. `check-map --tracked` when another session's untracked files are in the tree.
8. Measure: `testing.py run --full` once, foreground, output to a file, read its tail. Exit 75 = held: measure later.
   `full.budget_minutes` = 1.25 x measured minutes, rounded up (no measurement: 5). Each target's `budget_seconds`
   the same from its time. Compiled project: the measured time = this run's tests + the median compile over several runs
   that changed source, never one run's compile (a Rust project 2026-10-30: 23 s measured, 20-56 s that day: OVER BUDGET from
   compile alone). A gate reporting per binary logs each as it ends: a timeout keeps what ran. Timeouts catch a hang: the default is a multiple of the budget with a floor
   (testing.py `TIMEOUT_FLOOR_SECONDS`, `FULL_TIMEOUT_FLOOR_SECONDS`; a timeout FAIL names itself). Set `timeout_seconds` only for a run that can pass slower than
   that on a loaded machine, or a known hang to kill sooner. A target slower than a minute: tier it (cheap targeted
   part, slow part in the full tier only) or record why.
   `budget_processes` (optional, whole number): processes a target may start (Windows count, a conhost.exe per
   hidden console included); leave headroom, xdist workers grow with the cores. Without it a sharp rise flags
   MORE PROCESSES.
   Each target may carry `one`: an argv with `{test}` (pytest: `{python} -m pytest {test} -q`), so `run --one TARGET TEST`
   runs one named test: no selection, no full fallback, nothing reused or recorded. A target reading much of the
   tree (a pack build, an install from a bare clone) takes `"tier": "full"`: its `paths` still select it, its
   `inputs` only wait for the full tier; give its cheap drift check (pins, lists) a target of its own.
   A catch-all target (the tests no named target claims) takes `"fallback": true`: a changed path selects it
   only when no other target matches that path; its paths still count as mapped.
   A check every change needs (secret scan, licence header) takes `"always": true`: any changed path it reads
   (`paths`, default all, plus `inputs`) selects it; it never counts as mapping a path, so check-map still lists
   unmapped files. Never `paths: ["**"]` for this. Name the paths it reads: on all paths, `covered` asks a run of
   every docs-only commit too.
   Seams first: a target per module seam (its interface tests); internals' tests in their own target with
   `tier: full` once stable (check mode step 8).
   A structural check whose `paths` glob every test file (a static scan of them) takes `"batch_shared": true`:
   `sessions.py batch` then never reads two tasks' files under it as one component; the runner ignores it.
9. Project guide (`Done means` and `How work is checked`): targeted once per job (`testing.py run --since <BASE>`);
   the main run (`testing.py run --main`; no target marked `main: true`: `testing.py run --full`) for a publish, a playtest, what the
   project guide names, before irreversible work, or when the user asks;
   the full run (`testing.py run --full --fresh`) only before production; the record replaces re-runs.
   From day one: `"junit": true` on every target whose tool can write a report. A test starts a program only where
   that start, or the program's own behaviour, is its subject; else it calls in process. Set-up is made once per file and
   copied, never a whole install, database or repository per test. The shared set-up file names only what every test
   needs: what it names decides what a change runs. `testing.py where` at the first milestone (speed.md).
10. A project with its own router (a gate script that picks gates from the change) keeps it: the map names its gate
    scripts as targets, or this role records the reason in the same guide.
11. Commit the map by pathspec. A CANNOT RUN target here (no node, no tool) stays in the map: say so in the report.
