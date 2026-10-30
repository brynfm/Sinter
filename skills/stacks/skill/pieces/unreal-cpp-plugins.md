---
name: unreal-cpp-plugins
kind: piece
realm: game
status: proven
proven_by: game project
description: Unreal 5 game code in C++, one plugin per system; Blueprint only for materials, Niagara, data subclasses.
---

## Pick it when

- Unreal game written by Claude: text, diffable, testable code over binary graphs.

## Pros

- One plugin per system; `Source/` = glue only.
- All logic C++; Blueprint only for materials, Niagara, data-only subclasses; no Animation Blueprints.
- Asset references wired in C++ constructors -> diffable.

## Cons

- Launcher engine cannot build server or client targets: shipping a dedicated server needs a source engine build.
- A missing constructor assignment is invisible (null pointer, no log).
- C++ compile + link times; editor locks DLLs.

## Lessons

- Null asset references in constructors shipped silently -> CDO integrity test asserts every constructor assignment (a game project, by 2026-10).

## Proven by

- A game project: UE 5.8 launcher build, several plugins; since 2026-08.

## Instead

- Blueprint logic: rejected; binary, not reviewable by Claude.
- Source engine: needed only to ship a dedicated server; deferred.
