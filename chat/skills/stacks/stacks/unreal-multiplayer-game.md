---
name: unreal-multiplayer-game
kind: stack
realm: game
status: proven
proven_by: game project
description: Unreal 5 C++ multiplayer game: plugins, CSV tuning, scripted editor and Blender content, gated runs.
---

## Pick it when

- 3D multiplayer game, dedicated server, real-time play.
- Claude writes all code and content recipes; everything text, diffable, regenerable.

## Not for

- 2D, small or web-delivered game: engine weight not earned (no proven alternative; research).
- Shipping a dedicated server on a launcher engine: needs a source engine build (see unreal-cpp-plugins).

## Pieces

- [unreal-cpp-plugins](../pieces/unreal-cpp-plugins.md): game code, one plugin per system
- [csv-datatables](../pieces/csv-datatables.md): tuning as text
- [editor-python-recipes](../pieces/editor-python-recipes.md): maps, materials, effects, imports by script
- [blender-recipes](../pieces/blender-recipes.md): every 3D asset by script
- [elevenlabs-audio](../pieces/elevenlabs-audio.md): sound effects
- [git-lfs](../pieces/git-lfs.md): binary assets in git
- [gate-scripts](../pieces/gate-scripts.md): build, test, dedicated-server run check, graded bot match
- [decision-records](../pieces/decision-records.md): doctrine + evidence
- [python](../pieces/python.md): editor and Blender scripts (hosts run only Python)
- [server-authority-register](../pieces/server-authority-register.md): every network entry point checked and counted
- [modelling-loop](../pieces/modelling-loop.md): complex assets in capped rounds with a critic

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given).

- None listed in this pack.

## Proven by

- A game project: UE 5.8 multiplayer; since 2026-08; several Claude sessions on one
  machine sharing one tree (2026-10).

## Gaps

- Dedicated server / client targets: launcher engine cannot build them; source engine build untried.
- Blueprint graph wiring cannot be scripted: kept out by rule (C++ only).
