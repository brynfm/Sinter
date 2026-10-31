---
name: shared-tree-sessions
kind: piece
realm: any
status: proven
proven_by: game project
description: Several Claude sessions in one git working tree and index: commit by pathspec, never stash, where isolated builds are costly.
---

## Pick it when

- Several sessions on one machine where isolated build folders are costly.
- Builds cheap -> worktrees: simpler, safer.

## Pros

- Each session keeps context for one part; all see each other's uncommitted files, no merging or branch switching.
- Commits name only the session's own paths: history stays per task.

## Cons

- One index: a careless commit, revert or restore reaches another session's work.
- A red test may be another session's unfinished work.

## Lessons

- Plain commit took another session's staged files -> always commit by pathspec, never add everything (a game project, 2026-09).
- Blanket revert of a shared config file destroyed another session's work, brought back the problem it meant to clear -> remove only the specific lines, after reading the rest of the diff (a game project, 2026-08).
- Copying a file aside and restoring from the last commit destroyed another session's edits -> small commit script builds from a temporary index, publishes by compare-and-swap, never touches the working tree; never stash in a shared tree (a game project, 2026-09, script 2026-10).
- Red test -> confirm from the files it names that the failure is yours before fixing; never edit another session's files or tests (a game project, by 2026-10).
- Generated file scanning the disk can pick up another session's untracked work, or hold rows older than the last commit -> never commit it whole without reading it (a game project, by 2026-10).

## Proven by

- A game project: several sessions at once on one machine, weeks side by side; since 2026-08.

## Instead

- One worktree per session: each needs its own full engine build output; disk and build times did not justify it.
- One session doing everything: its context would not hold the whole project.
