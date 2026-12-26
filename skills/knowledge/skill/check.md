# check: is the knowledge still true?

1. `knowledge.py check`. Fix structural errors you caused; report the rest. `budget:` lines = rule files costing
   every reader too much context: trim, narrow `paths:` or split (capture.md, area rule), or report. For a guide index
   warning (`CLAUDE_INDEX_LINES` in knowledge_budget.py), propose one line per topic folder to the owner.
   The default budget counts the project's guide (`check` keeps today's set; imports, other guides and start folders
   are priced by `knowledge.py budget`). With text in both files, review the AGENTS.md index and size separately. A clean
   check cannot confirm imported text fits: run `budget`.
2. Semantic pass, bounded to: notes `check` lists as stale, notes the user names, notes the current work relies on.
   Never the whole library; never re-research a note nothing relies on.
3. Per note: re-read its sources (web: fetch the page; local: what changed since `checked`).
   - Claims hold -> update `checked` (and `versions` if the source moved on without changing them).
   - A claim is wrong -> never rewrite silently: quote note and source, recommend, the user decides. A plain
     version bump with the source quoted may be applied; say so.
4. Two notes or rules contradict -> quote both, recommend which stands; on the user's word mark the other
   `status: superseded` + `superseded_by: <path>`.
5. `knowledge.py index`, `knowledge.py check`. Report: checked, updated, open contradictions.
