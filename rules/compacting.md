# Compacting a session

A session compacts in two ways: the user types a bare `/compact`, or the app compacts it by itself when
its context reaches 400,000 tokens (top-level `autoCompactWindow`, `~/.claude/settings.json`, from
CIDE `settings/shared.json`: every model, so a new one needs no new key; a `modelSettings.<model>`
entry, which `/autocompact <n>` writes, overrides it for that model only: change CIDE instead). Every
turn re-reads the whole context, and a session idle past the cache's hour re-writes all of it.
Stepping down: 1M -> 500k 2026-10-11 -> 400k 2026-10-17 (week to 10-17: sessions peaked ~465k; 193
cold wakes rewrote 57M tokens). 400k held (2026-10-31); kept, no step planned (the user: idle compaction covers idle sessions). Idle coverage re-measured from 2026-11-07. A
session reads the window when it starts, so a change needs a restart; `/autocompact` with no value
shows the window in force. An agent inherits its session's window (it can only lower it), so an
agent past 400,000 compacts too.
A session cannot run `/compact` itself, so do not hand the user a `/compact` line to paste.

**Keep `handoff.md` current.** It lives in your scratchpad directory and is your post-compact
prompt. Rewrite it whenever you finish a task (one of the user's requests, a plan task, a handover entry),
not only when the user says they need to compact, so an automatic compaction always finds a current note.
Make it self-contained, because the summary can drop details: the next tasks in order, the numbers
and file paths they depend on, which skill to start with, and any list the work needs, such as
deferred review findings. Keep it short, because it is read back into every compacted context:
rewrite it rather than append to it, keep at most the last five finished items (git log and the
summary hold the rest), and drop anything the next work no longer needs.

**When the user says they need to compact**, or asks for "the compact and post-compact prompt": rewrite
`handoff.md`, then reply in one line: the handoff is saved; type `/compact`, then send "go". An agent
still running: wait for its result and fold it into `handoff.md` first.

Right after any compaction, a hook (`~/.claude/hooks/compact-handoff.py`) feeds `handoff.md` back
in and marks it used; it skips a subagent's compaction when its input says so. When a subagent wrote in
the last 5 minutes it cannot tell whose compaction it is, so it feeds the note behind the line "If you
are a subagent, this is your parent session's note: ignore it." and keeps it. A note that arrives that way is your
post-compact prompt: carry on from it, when the user next writes if they compacted by hand, or straight
away if the compaction came in the middle of work. The hook says how old the note is. One it calls
not fresh was overtaken by later work, so follow the summary where the two differ.

**`/clear` is not recommended**: each one leaves a conversation the user must archive by hand (the user,
2026-10-20); a compaction keeps one. When a clear happens anyway,
the same hook feeds the previous conversation's `handoff.md` and marks it used (SessionEnd records the
old id under `CLAUDE_PID`). No summary follows a clear: the note is all that carries over.

If you have no scratchpad directory, give the user the post-compact prompt in a code block instead.

