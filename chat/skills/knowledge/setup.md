# setup: give a project the knowledge core

1. `python <skill folder>/knowledge.py setup --dry-run`, then `python <skill folder>/knowledge.py setup`. Existing files stay untouched; CLAUDE.md is never
   edited.
2. Draft the project part (below the `<!-- knowledge project part -->` marker in `.claude/rules/knowledge.md`):
   read CLAUDE.md and README, list the stores that exist besides the core (local docs, vendored or library source,
   generated catalogues, status docs, capture folders). One table:

   | Question | Store | Will NOT answer |
   |---|---|---|

   The last column is the useful one: it stops a session searching a store that cannot answer. Measure it where
   you can (grep the store for terms the project has struggled with).
3. Keep it under ~25 lines (it loads every session). Show the draft to the user in a few lines, then write it.
4. Existing structure stays: a rule file with `paths:` in any folder already counts as an area file, do not move
   it. CLAUDE.md's index of them: one line per topic folder of `.claude/rules/areas/`, never one per area file or
   section (this skill never edits CLAUDE.md; tell the user). An existing routing doc (e.g. a KNOWLEDGE.md): its table becomes the project part; the old file then points
   at `.claude/rules/knowledge.md`.
5. `python <skill folder>/knowledge.py check`.

After a framework update: `python <skill folder>/knowledge.py setup --refresh` rewrites the standard part only; the project part stays.
