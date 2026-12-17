# Compacting a session

Compacts two ways: the user types a bare `/compact`, or the app at `autoCompactWindow`: Sinter's own window, set per alias
under `modelSettings` from Sinter `settings/shared.json` (a top-level one loses to any per-model entry);
`/autocompact <n>` writes a per-model override: change Sinter instead. A session
reads the window at start: a change needs a restart; `/autocompact` alone shows it. An agent inherits its session's
window, can only lower it. A session cannot run `/compact`: never hand the user a `/compact` line to
paste. Each turn re-reads the context; idle past the cache's hour re-writes it.

**Keep `handoff.md` current.** At the path the session-start line `Sinter handoff file for this session: <path>` names
(one per session, in the Claude config folder; the line comes again after each compaction, resume or clear:
the latest one wins); your post-compact prompt. Rewrite it when a task finishes (a user request, a plan task, a
handover entry), so an automatic compaction finds it current.
Self-contained: next tasks in order, the numbers and paths they depend on, the skill to start with, lists the work
needs (deferred findings); decisions -> their note paths (or "none new"), never their content; an owner decision
with no note -> `knowledge.py decide` first. Short: read back after every compaction. Rewrite with Write, whole file
(an Edit-made note reads NOT VERIFIED after compaction), never append; at most the last five finished items; drop what
the next work no longer needs.

**When the user says they need to compact**, or asks for "the compact and post-compact prompt": rewrite `handoff.md`,
reply in one line: the handoff is saved; type `/compact`, then send "go". An agent running: wait, fold its result in first.

After a compaction a hook feeds `handoff.md` back with its age and what to do: your post-compact prompt, carry on as it
says. "Not fresh" = overtaken: the summary wins where they differ.

**`/clear` is not recommended**: each leaves a conversation the user must archive by hand; a compaction keeps one. After
one anyway, the same hook feeds the previous conversation's `handoff.md`; no summary: the note is all that carries over.

No path line (hook missing, e.g. a sandbox or cloud session): give the post-compact prompt in a code block.

