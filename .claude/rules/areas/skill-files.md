---
paths:
  - "skills/sessions/skill/coordinator.md"
  - "skills/testing/skill/**"
---
# Skill files: test-enforced limits

- `skills/sessions/skill/coordinator.md`: word cap in `skills/sessions/tests/test_skill_files.py`. Near full: trim
  before adding.
- `skills/testing/skill/SKILL.md`: body char cap in `skills/testing/tests/test_skill_files.py`. Near full: trim
  before adding.
- Testing skill text naming another tool's `--flag`: add it to `FOREIGN_FLAGS` in
  `skills/testing/tests/test_skill_files.py`, else the flag check fails.
