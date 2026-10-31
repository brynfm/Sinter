---
name: rust
kind: piece
realm: any
status: tried
proven_by: a native desktop app
description: Rust: new tools or apps doing heavy work in their own loops, always-running or instant-start programs, a single binary.
---

## Pick it when

- Heavy work in the program's own loops: per-pixel, per-sample, per-vertex, large text or data passes.
- Always-running or instant-start program: live pipeline, hook on every tool call.
- One standalone binary to hand over, no runtime on the target machine.
- Long-lived code handling untrusted input: memory safety stops a class of bug before it runs.

Not when:
- Work runs inside a host that only takes another language: Unreal, Blender, a browser.
- Program mostly waits: API, another program, disk.
- Hot path already in compiled code (NumPy, SciPy): little left to gain.
- Short script that changes often: compile on every edit, no gain worth it.

## Pros

- Strict compiler = review on every build; agent reads exact error, fixes, repeats. Most useful where no person reviews the code.
- No garbage collector: steady timing for live work.
- Workspace of crates: one per stage, stages testable offline.

## Cons

- Compiler catches memory misuse, not wrong logic: tests and gates still decide done.
- Build folders large; each worktree ~5 GiB (native desktop app, 2026-10-28).
- Compile wait in every edit loop.
- Fewer ready-made data, image and ML libraries than Python.

## Lessons

- 22 agent worktrees, each with its own `target/`, held 114 GiB -> one shared `CARGO_TARGET_DIR`; remove a worktree once merged (native desktop app, 2026-10).
- Debug tests waited on slow numeric crates -> `opt-level` per package, only where measured to help. One slow test: 47 s at start; 28 s hot pipeline crates at 3; 29 s every dependency at 3 too (no gain); 13.7 s main crate also at 1; 9.1 s at 2 or 3. Main crate full rebuild: 29 s at 0, 40 s at 1, 50 s at 2, 54 s at 3 -> main crate 1, level 3 only on small hot crates; assertions and overflow checks stay on (native desktop app, 2026-10-29).
- No person reviews the code -> build gate runs clippy with warnings as errors (native desktop app, 2026-10).
- Testing each crate alone added a guarded start per target, run one after another -> crates sharing one main binary = one test target (native desktop app, 2026-10).
- `cargo test` runs test binaries serially -> list them from a no-run build's JSON output, run in parallel, each with own data folder and log; timing tests alone. ~2,400 tests, 16 logical cores: 105.7 s serial, ~36 s eight at once (2.9x), twelve no faster. Own small runner over cargo-nextest so the gate's data guard stays in charge of each binary; worth it past a minute with many binaries (native desktop app, 2026-10-30).
- MSVC: test binary run in place for profiling held its file; another session's rebuild failed twice at link -> copy the binary out of the build folder before running by hand (native desktop app, 2026-10).
- Windows: virus scanner briefly holds a just-written file; tests failed now and then, passed alone. 305 waits, holds 10-35 ms; polling every 10 ms took waits from ~30 s to ~6 s total -> short poll, never one long sleep or a retry; failed save names its step (native desktop app, 2026-10-29).
- `strip` left the MSVC linker's `/DEBUG` on -> ship build adds `/DEBUG:NONE`; a gate proves exe free of personal data and runnable from an empty folder (native desktop app, 2026-10).
- Library function panicked on a value it could not use -> returns a refusal the caller handles (native desktop app, 2026-10).
- Code assuming "cannot fail" still stops the program: a public outage traced to one such line (reported, 2025-11) -> treat `unwrap` in long-running code as a defect unless a comment says why it holds.
- Rewrite considered without measuring -> measure first: game project, 14 days to 2026-10-31, every candidate script plus its tests <= ~3.5% of 120 h tool-call time; rest C++ builds, host-bound or waiting work, or unclassified. Port only where profiling shows a slow loop in the language itself.
- A port can drift silently -> record original's outputs first, port one-to-one, require a match, then redesign: public demo (reported, 2026-10, 150-line pure-Python autograd) ~137x from the port, ~12x more from a flat data layout; pure-Python best case, not typical.

## Proven by

- Native desktop app with hardware input: workspace + firmware, 302 `.rs` files, ~164k lines, since 2026-10 (2026-10-31): days of use, not yet weeks.

## Instead

- Python: tools that must run anywhere, host scripts, scripts that change often.
- TypeScript: host runs only JavaScript.
- C++: Unreal.
