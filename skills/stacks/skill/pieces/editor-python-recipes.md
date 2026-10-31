---
name: editor-python-recipes
kind: piece
realm: game
status: proven
proven_by: game project
description: Unreal content (maps, materials, Niagara, imports) authored by committed Python recipes, run headless.
---

## Pick it when

- Unreal content Claude must build or rebuild: maps, materials, effects, asset imports.

## Pros

- Recipe committed = content reproducible; regenerate, never hand-edit.
- Runs headless; no editor clicking.

## Cons

- Blueprint graph wiring cannot be scripted -> kept out by rule (C++ instead).
- Some editor features have no Python surface; editor commandlet traps.

## Lessons

- Blueprint graph wiring cannot be scripted -> logic in C++, Blueprint data-only (a game project, by 2026-10).
- Commandlet working directory = engine's; relative path writes into the engine install -> absolute paths only (a game project, by 2026-10).
- Some mesh library calls fail silently in a commandlet; build settings read back as defaults -> read every result back, assert it (a game project, by 2026-10).
- Reconcile checking only that a placed thing exists never applies a change: items hundreds of metres off the recipe -> reconcile on position too (a game project, 2026-10).
- Value saved equal to class default reloads as the default; write to the default object reaches every instance -> never rely on a saved value matching the default (a game project, by 2026-10).

## Proven by

- A game project: test maps, terrain maps, materials, Niagara effects, imports; since 2026-08.

## Instead

- Hand-authored content in the editor: not reproducible, invisible to Claude.
