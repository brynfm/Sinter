---
name: test-selection
kind: piece
realm: any
status: tried
proven_by: native desktop app
description: Run only the tests a change can affect: the testing skill's map, plus per-stack selectors (pytest, nextest, vitest, jest).
---

## Pick it when

- A suite takes minutes and sessions or agents re-run all of it after every small change.
- Any stack: the map in `.claude/tests.json` (skill `testing`) is the default selector; the tools below are the
  per-stack fallback or a map target's command.

## Pros

- Targeted run = the tests the change can affect (`testing.py run --since <BASE>`); the main run waits for a key gate,
  the full suite for production.
- One map for every stack: a target is a name, paths, a command; no per-tool selection logic to learn.
- Python: `pytest -q`, `--junitxml` for a record, pytest-xdist (`-n auto`) for the full tier; map by package.
- Rust: cargo-nextest with junit output; `-p <crate>` plus its reverse dependents from `cargo metadata`; a dev profile
  `opt-level` for hot crates so a test run does not crawl. `-p` resolves features for those packages alone and can
  rebuild changed crates: where it does, compile `--workspace` and filter which binaries run. Plain `cargo test` has
  no per-test times: `-Z unstable-options --report-time` with `RUSTC_BOOTSTRAP=1` on the test binary, measuring only.
- TS/JS: `vitest related <file> --run` (tests that import the file, transitively) or `jest --findRelatedTests <file>`;
  `vitest --changed` / `jest --changedSince=<ref>` pick by what git changed; junit reporter.
- Unreal: a project router script that reads what changed and runs only the gates it could break (a game project's
  `gates.ps1`), with a full run at checkpoints.

## Cons

- A map can be wrong: a path nobody listed selects nothing. `check-map` lists files no target covers; unplaced
  changes fall back to the full run.
- Import-graph selectors (`related`, `--changed`, `--changedSince`) miss runtime links: data files, config, subprocesses.
- Parallel runs (xdist, nextest) need tests that share no state or port.

## Lessons

- A game project built its own router for Unreal; its failure mode is under-selection, so the full run stays at every
  checkpoint (2026-09).
- 133 h of test waits in 14 days, mostly whole-suite re-runs by agents (Sinter, 2026-10): the cost is in the re-runs,
  not in any one test.
- Rust `-p` measured: shared system-bindings crate lost features other crates add, it and dependents recompiled, test binary hash differed from the workspace build's. Cargo's feature-unification setting gave the same hash as without it: not honoured on stable -> compile `--workspace`, run selected binaries; one build for all targets (a native desktop app, cargo 1.99 stable, 2026-10-30).
- vitest 5 dropped `--findRelatedTests` -> `vitest related <file> --run` (no watch) (a public marketplace web app,
  2026-11).
- A test that SKIPs when its optional tool is missing exits 0 -> recorded pass -> REUSED after the tool is installed:
  key the tool's version in `tool_versions` ([shellcheck](shellcheck.md); a server platform repo, 2026-12).

## Proven by

- A native desktop app: map + runner, targeted runs per task, full run at plan ends, reviewers read the record; full
  tier 116 s across six targets (2026-10-30); days of use, not weeks.
- Other per-stack selectors: the tools' documented options, not tried here. Nearest: a game project's gate router (Unreal).

## Instead

- Full suite after every change: only for a suite under about a minute.
- Skipping tests by hand: no record, no fallback; use the map.
