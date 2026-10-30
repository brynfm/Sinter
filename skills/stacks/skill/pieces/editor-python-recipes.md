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

## Proven by

- A game project: test maps, terrain maps, materials, Niagara effects, imports; since 2026-08.

## Instead

- Hand-authored content in the editor: not reproducible, invisible to Claude.
