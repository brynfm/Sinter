---
paths:
  - "skills/**/*.py"
  - "mods/**/*.ts"
  - "sinter.py"
  - "sinterlib/**"
  - "rehearsal/**"
  - "tests/**"
---
# Code graph (trial)

Narrow code lookups (where X is defined, what calls X, what imports F, what tests cover X, what a change affects):
`python ~/.claude/skills/toolbox/graph/graph.py def|callers|importers|tests|affected NAME` first; grep for broad
questions.
