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
- Debug tests waited on slow numeric crates -> `opt-level` per package, only where measured to help (native desktop app, 2026-10).
- No person reviews the code -> build gate runs clippy with warnings as errors (native desktop app, 2026-10).
- Testing each crate alone added a guarded start per target, run one after another -> crates sharing one main binary = one test target (native desktop app, 2026-10).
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
