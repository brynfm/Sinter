---
name: test-selection
kind: piece
realm: any
status: suggested
proven_by:
description: Run only the tests a change can affect: the testing skill's map, plus per-stack selectors (pytest, nextest, vitest, jest).
---

## Pick it when

- A suite takes minutes and sessions or agents re-run all of it after every small change.
- Any stack: the map in `.claude/tests.json` (skill `testing`) is the default selector; the tools below are the
  per-stack fallback or a map target's command.

## Pros

- Targeted run = the tests the change can affect (`testing.py run --since <BASE>`); the full suite waits for a key gate.
- One map for every stack: a target is a name, paths, a command; no per-tool selection logic to learn.
- Python: `pytest -q`, `--junitxml` for a record, pytest-xdist (`-n auto`) for the full tier; map by package.
- Rust: cargo-nextest with junit output; `-p <crate>` plus its reverse dependents from `cargo metadata`; a dev profile
  `opt-level` for hot crates so a test run does not crawl. `-p` resolves features for those packages alone and can
  rebuild changed crates: where it does, compile `--workspace` and filter which binaries run. Plain `cargo test` has
  no per-test times: `-Z unstable-options --report-time` with `RUSTC_BOOTSTRAP=1` on the test binary, measuring only.
- TS/JS: `vitest --changed` or `jest --changedSince=<ref>`, junit reporter.
- Unreal: a project router script that reads what changed and runs only the gates it could break (a game project's
  `gates.ps1`), with a full run at checkpoints.

## Cons

- A map can be wrong: a path nobody listed selects nothing. `check-map` lists files no target covers; unplaced
  changes fall back to the full run.
- Import-graph selectors (`--changed`, `--changedSince`) miss runtime links: data files, config, subprocesses.
- Parallel runs (xdist, nextest) need tests that share no state or port.

## Lessons

- A game project built its own router for Unreal; its failure mode is under-selection, so the full run stays at every
  checkpoint (2026-09).
- 133 h of test waits in 14 days, mostly whole-suite re-runs by agents (CIDE, 2026-10): the cost is in the re-runs,
  not in any one test.

## Proven by

Not yet proven by a CIDE project. The runner is built for CIDE's own suite first; the per-stack selectors are the
tools' documented options, not tried here. Nearest: a game project's gate router (Unreal).

## Instead

- Full suite after every change: only for a suite under about a minute.
- Skipping tests by hand: no record, no fallback; use the map.
