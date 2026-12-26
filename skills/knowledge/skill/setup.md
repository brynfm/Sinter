# setup: give a project the knowledge core

Where Codex is the tool (`setup` makes no rule file and its last line says so):
- Every command here is `python "$HOME/.codex/sinter/run.py" knowledge/knowledge.py ...` (`python3` where `python` is absent).
- A chat's rules are Sinter's block in the project's `AGENTS.md`; the user writes it from their own terminal:
  `python "$HOME/.codex/sinter/run.py" sessions/sessions.py setup`.
- Steps 2 to 4 say `.claude/rules/knowledge.md`: there is none, use `AGENTS.md`, outside Sinter's two marks. The table goes
  there with the user's yes, and an old routing doc points there. Steps 1 and 5 are the same.

1. `knowledge.py setup --dry-run`, then `knowledge.py setup`. Existing files stay untouched.
2. Draft the project part (below the `<!-- knowledge project part -->` marker in `.claude/rules/knowledge.md`):
   read the project guide defined in SKILL.md and the README, list the stores that exist besides the core (local docs, vendored or library source,
   generated catalogues, status docs, capture folders). One table:

   | Question | Store | Will NOT answer |
   |---|---|---|

   The last column is the useful one: it stops a session searching a store that cannot answer. Measure it where
   you can (grep the store for terms the project has struggled with).
3. Keep it under ~25 lines (it loads every session). Show the draft to the user in a few lines, then write it.
4. Existing structure stays: a rule file with `paths:` in any folder already counts as an area file, do not move
   it. The project guide's index uses one line per topic folder of `.claude/rules/areas/`, never one per area file or
   section. Propose guide changes to the owner. An existing routing doc (e.g. a KNOWLEDGE.md): its
   table becomes the project part; the old file then points
   at `.claude/rules/knowledge.md`.
5. `knowledge.py check`.

After a framework update: `knowledge.py setup --refresh` rewrites the standard part only; the project part stays.
