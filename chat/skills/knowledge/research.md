# research: what the project knows, then local sources, then the web

Failure prevented: a confident answer that ignores what the project already decided, tried or recorded; and the
same web research done twice.

1. State the question in one line. Broad -> narrow it first; say what you will look into.
2. `python <skill folder>/knowledge.py find <words>`; read only the hits that matter (`python <skill folder>/knowledge.py show <path> --section <heading>`).
   A hit answers it -> answer, cite the path. STALE and relied on -> re-verify only the claims relied on.
3. Grep the code and the project's specs: built already? Tried and rejected, and why? A recorded trap the answer
   must respect?
4. The stores the project part of `.claude/rules/knowledge.md` names (local docs, vendored or library source,
   catalogues), in its order. Skip a store for what its "will NOT answer" column says.
5. Web last. Each web claim labelled `(web)` with its URL and the version it holds for; vendor docs over blogs.
   Narrow: one agent at most for a wide scan; deep-research (many agents) only on the user's yes. An agent's
   brief: return each claim with URL, version, date.
6. Answer: what exists (or "nothing", and where you looked); the recommendation and why; what it touches; verified
   vs assumed (verified = a check ran and its output was read); the cost.
7. Record (capture.md): durable facts found outside the project -> a library note, or an update to the note `find`
   showed. The answer's last line, always:
   `Recorded: <path>[, <path>]` or `Recorded: nothing durable -- <reason>`.

Never build while researching: building is a separate request.
