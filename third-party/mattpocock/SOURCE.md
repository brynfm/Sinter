# mattpocock

Origin: https://github.com/mattpocock/skills. Upstream commit 59db609eb1e18aaf59b63284d0e52255aff0c63c
(2026-10-27), copied 2026-10-29; each skill's folder whole, less its `agents/` folder (`openai.yaml`, other agents'
metadata).
Licence: LICENSE beside this file (MIT, Copyright (c) 2026 Matt Pocock).
Upstream paths: skills/engineering/codebase-design -> codebase-design, skills/engineering/diagnosing-bugs ->
diagnosing-bugs, skills/engineering/domain-modeling -> domain-modeling, skills/engineering/grill-with-docs ->
grill-with-docs, skills/productivity/grilling -> grilling, skills/engineering/implement -> implement,
skills/engineering/improve-codebase-architecture -> improve-codebase-architecture, skills/engineering/tdd -> tdd,
skills/productivity/writing-for-agents -> writing-for-agents

The skills chosen 2026-10-14 at their current names (`diagnose` is now `diagnosing-bugs`; `write-a-skill` and
`writing-great-skills` are now `writing-for-agents`), plus the three they call: `codebase-design`, `grilling`,
`domain-modeling`. Upstream's `code-review`, which `implement` and `tdd` also name, is not copied: Claude Code's
built-in skill of that name answers instead.

## Local changes

- `tdd/SKILL.md`, under "Rules of the loop", marked `CIDE local change`: confine a test of a bug that deletes,
  overwrites or writes outside the test before its first run. A RED run executes the bug: a data web app,
  2026-10-23, a red run of an unconfined delete resolved a relative path against the repo root (the fixture
  redirected only the fixed code's root) and deleted 47 gitignored research models. A refresh re-applies it.
- `implement/SKILL.md`, marked `CIDE local change`: its test-first step calls `superpowers:test-driven-development`,
  not `tdd`: CIDE switches tdd off in Claude Code (one winner per duplicate pair, `tests/test_skill_pairs.py`).

## Refresh

`python cide.py packs` says when upstream changed a folder copied here. Copy each folder in "Upstream paths" from
the new commit (less `agents/`), re-apply the local changes, update the commit above, run `tests/test_third_party.py`.
