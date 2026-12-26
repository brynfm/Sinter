# This machine

- Before a full build, full test run, render or large download: `sessions.py busy` (sessions skill). Exit 75:
  hold that work, do lighter work, tell the user once, never poll.
- Stop only processes you started; `sessions.py strays` names the orphaned searches you may stop. A refusal is reported,
  never worked around.
- No second copy of a build folder or model file; merged work's worktree and build output go at once, on Windows never by
  a bare `git worktree remove` (it empties what a link in it leads to).
- `sessions.py worktrees --clean` removes them safely.
- Scratch: one folder per job in the scratchpad; tool caches: where `XDG_CACHE_HOME` says.

