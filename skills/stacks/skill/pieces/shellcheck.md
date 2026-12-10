---
name: shellcheck
kind: piece
realm: any
status: tried
proven_by: a server platform repo's tests, 2026-12
description: Lint every shell script as a project test: shellcheck found by env, PATH or the Python user scripts dir, SKIP when missing, its version keys reuse.
---

## Pick it when

- Repo holds bash/sh scripts (deploy, CI, ops); a lint slip costs a CI run.

## Pros

- Catches quoting, unset variables, portability (bashisms under `sh`) before CI does.
- Windows without admin: `python -m pip install --user shellcheck-py==0.11.0.1` bundles the shellcheck 0.11.0 exe.
  Linux/CI: distro package `shellcheck`.
- One project test, not a CI-only step: `git ls-files -z -co --exclude-standard '*.sh' | xargs -0 -r <tool> -x`
  (`-co`: new untracked scripts too).

## Cons

- False positives need `# shellcheck disable=SCnnnn` with a reason beside it.
- Windows: the pip user Scripts dir is often not on PATH: the test must look there itself.
- Cost: ~55 scripts 10-30 s on Windows; CI step 23-33 s (2026-12-05).

## Lessons

- Tracked-only file list missed a new script, which then failed in CI -> list with `-co` (a server platform repo, 2026-12).
- Lookup order: env `SHELLCHECK`, PATH, Python user scripts dir (`sysconfig.get_path("scripts", os.name + "_user")`,
  `shellcheck` or `shellcheck.exe`); none -> SKIP with a message; CI runs with no-skip, so a missing tool fails there
  (a server platform repo, 2026-12).
- A comment line starting `# shellcheck <word>` is parsed as a directive (SC1072/SC1073) -> write
  `# Runs the shellcheck tool ...` (a server platform repo, 2026-12).
- SKIP exits 0 -> recorded as a pass -> REUSED after the tool is installed, so the lint never ran -> a
  `tool_versions` entry printing the tool's version or `none` (a server platform repo, 2026-12). The testing skill
  (adopt.md step 3) gives this rule, and never reuses a JUnit report of only skipped tests.
- Sourced helpers: `# shellcheck source=<path>` directives, else SC1091 on every `source` (a server platform repo, 2026-12).

## Proven by

- A server platform repo: one test over every `.sh`, a find script shared by the test and `tool_versions`; 2026-12.

## Instead

- None for bash linting: bashate checks style only; shfmt formats, does not lint -> pair shfmt with it, optional.
