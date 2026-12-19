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

## Roles

These roles build on the project’s core team. Reuse a role that already covers the work. Open a session for an additional role when its first work arrives.

- game design (proven): owns the vision, systems, economy and lore documents. Opens: design outgrows one page.
- art (proven): owns visual language, colour, materials and art briefs. Asset builders use those briefs. Opens: first visual decisions.
- match (proven): owns game modes, rounds, scoring and team rules. Opens: first playable round.
- gameplay systems (proven): give each system its own role as the project grows. Flight feel can grow into a separate responsibility from vehicle code. Opens: a system has steady work.
- server authority (proven): owns network entry points and the [server-authority-register](../pieces/server-authority-register.md). Opens: first RPC.
- terrain (proven): owns maps, the terrain pipeline, vegetation and performance. Opens: first real map.
- buildings (tried): owns building assets and the [modelling loop](../pieces/modelling-loop.md). Coordinate placement with the map owner. Opens: first complex asset.
- audio (proven): owns sound effects, mixing and sound tools. Opens: first sound pass.
- UI (proven): owns screens, the HUD, menus and UI kit. Opens: first screen beyond a debug display.
- gates and perf (proven): covers the tests role with gate scripts, test harnesses and performance baselines. Builders own their feature tests. Opens: checks need their own upkeep.
- persistence (suggested): owns saves, accounts and progression. Opens: information must survive a match.
- VFX (suggested): owns visual effects and their performance budgets. Opens: effects outgrow the features that use them.
- platform (suggested): owns dedicated-server hosting, domains, cloud and host provider accounts, deploy jobs and their runbooks; runs the hosting-checklist piece. Opens: first server, domain or deploy job outside the dev machine.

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
