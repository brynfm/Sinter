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
- [shared-tree-sessions](../pieces/shared-tree-sessions.md): several sessions, one tree
- [server-authority-register](../pieces/server-authority-register.md): every network entry point checked and counted
- [modelling-loop](../pieces/modelling-loop.md): complex assets in capped rounds with a critic

## Sessions

A map to propose from; each opens when its first real work arrives. Backup, tests, security: every project (`/sessions suggest`).

- game design (proven): vision, systems, economy, lore docs. Not code, not the look. Opens: design outgrows one page.
- art (proven): design language, colour and material calls, art briefs. Not building assets. Opens: first look decisions.
- match (proven): game mode, rounds, scoring, team rules. Not HUD, not authority fixes. Opens: first playable round.
- one per gameplay system (proven): character, weapons, bots, vehicles. Split a system when its work is steady; flight feel split from vehicle actors.
- server authority (proven): network entry points, [server-authority-register](../pieces/server-authority-register.md). Not gameplay design. Opens: first RPC.
- terrain (proven): maps and their pipeline, vegetation, terrain perf. Not the look. Opens: first real map.
- buildings (tried): building assets, [modelling-loop](../pieces/modelling-loop.md). Not placement, not other assets. Opens: first complex asset.
- audio (proven): sound effects, the mix, sound tools. Not VFX, not mechanics. Opens: first sound pass.
- UI (proven): every 2D screen, HUD, menus, UI kit. Not world art. Opens: first screen past a debug HUD.
- gates and perf (proven): gate scripts and harnesses, perf baselines; takes the tests role. Not a feature's own tests. Opens: run checks need their own upkeep.
- persistence (suggested): saves, accounts, progression across matches. Opens: first thing that must survive a match.
- VFX (suggested): effects and their budgets. Not sound. Opens: effects outgrow the features that use them.

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given). Outside tools: the toolbox skill sets them up, per project, on the user's yes.

- REA, toolbox (suggested): read a shipped game build or capture when no source backs a claim.
- archify, toolbox (suggested): a checked diagram of the game's systems or network flow to keep or send.

## Proven by

- A game project: UE 5.8 multiplayer; since 2026-08; several Claude sessions on one
  machine sharing one tree (2026-10).

## Gaps

- Dedicated server / client targets: launcher engine cannot build them; source engine build untried.
- Blueprint graph wiring cannot be scripted: kept out by rule (C++ only).
