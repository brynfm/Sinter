---
name: git-lfs
kind: piece
realm: game
status: proven
proven_by: game project
description: Binary game assets through Git LFS, without lockable when there is no lock server.
---

## Pick it when

- Game repo with binary assets (`.uasset`, `.umap`, audio, textures) in git.

## Pros

- Repo stays cloneable; binaries stored by pointer.

## Cons

- No merge for binaries: one writer per asset by convention.
- Locking needs a lock server.

## Lessons

- `lockable` with no lock server -> files read-only, every editor save failed -> `lockable` removed until a lock server exists (a game project, by 2026-10).

## Proven by

- A game project: all Unreal binary assets; since 2026-08.

## Instead

- Plain git for binaries: repo bloat.
