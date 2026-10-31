---
name: server-authority-register
kind: piece
realm: game
status: proven
proven_by: game project
description: Unreal server RPCs: written register of network entry points, recorded server checks, census test that notices a new one.
---

## Pick it when

- Any multiplayer game with server authority. Start with the first RPC: adding it later meant a hardening pass over all of them.

## Pros

- Client sends intent, never results.
- Server checks every argument before use: finite numbers, enum range, string length; an actor exists, is in reach, is allowed.
- Cheap checks before costly work; anything costly has a flood limit sized to the honest peak.
- Violations always refused; punishment behind one switch, off in development.
- Case too unsettled to harden = explicit gap row, never a skipped check.
- Census test notices a new entry point with no recorded checks; no person reviews the code.

## Cons

- Records what the code checks, not behaviour under load or across the wire: does not replace multiplayer test runs.

## Lessons

- Engine's enum check accepts the generated max value; a small enum in a few bits can arrive out of range -> one project helper for enum range (a game project, by 2026-10).
- False "impossible" verdict would kick honest players at release -> "impossible" = a shipping client can never send it, not by lag or race; a close call is only "refused" (a game project, by 2026-10).

## Proven by

- A game project: tens of entry points; since 2026-09.

## Instead

- Engine's built-in RPC validation hook: a refusal disconnects at once or drops silently, by networking system; bypasses any switch.
- Case-by-case review: nothing notices a new entry point.
