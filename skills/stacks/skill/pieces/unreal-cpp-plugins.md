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
- Launcher update to an engine plugin added a module the installed engine's precompiled rules did not know; every build failed -> disable that plugin in the project when unused; never rebuild or delete the shared engine's files (a game project, 2026-10).
- Green on a modified tree, failed after commit: edited files compile alone, then join unity blobs; same-named anonymous-namespace symbols collide -> prefix such names per file; touch the committed files and rebuild, the cached build can skip the check (a game project, 2026-08).
- Edit landing during a build left an object file newer than its source, compiled from old text; later builds all reported success -> after a failed build or a header edit during another session's build, touch edited files and rebuild. Timestamp is not evidence: look for a string or symbol in the object file (a game project, 2026-08).
- Banned-compiler error did not match the toolchain folder's name: compiler serviced in place -> read the real compiler's version, as the build tool does (a game project, by 2026-10).
- Engine structs do not zero bit flags; test green for weeks failed when an unrelated test changed the stack -> put the object in a defined state before asserting (a game project, by 2026-10).

## Proven by

- A game project: UE 5.8 launcher build, several plugins; since 2026-08.

## Instead

- Blueprint logic: rejected; binary, not reviewable by Claude.
- Source engine: needed only to ship a dedicated server; deferred.
