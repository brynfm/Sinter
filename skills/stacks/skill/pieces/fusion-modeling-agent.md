---
name: fusion-modeling-agent
kind: piece
realm: media
status: suggested
proven_by:
description: 3D/CAD in Autodesk Fusion driven by Claude through Fusion's MCP server: an outside project to clone at a pinned commit, never installed by Sinter.
---

## Pick it when

- Parametric 3D or CAD work in Autodesk Fusion (parts, products, 3D-print models) where Claude should build and edit the design.
- Product renders from the Fusion model through Blender are wanted too.

Where: https://github.com/mattward5500/fusion-modeling-agent, pinned at `85ca304ea9516c0cbfc609aea3d97658f9478316`
(2026-12-07, v0.1.0, MIT). A pointer only: the user clones it as its own project; Sinter carries no copy.

## Pros

- Fusion modelling, Fusion rendering and Blender product-rendering skills with reference docs; a project `CLAUDE.md`
  that starts every first write in a scratch document.
- Talks to Autodesk's own Fusion MCP server (Fusion Preferences -> General -> API); no extra service.
- Setup is one standard-library Python script in its tools folder; downloads are size- and checksum-pinned.

## Cons

- Fusion MCP has live write access to the open Fusion session, and Fusion designs sync to the user's Autodesk cloud:
  start in a scratch design, keep copies of real designs, approve the MCP server only in that project.
- The MCP endpoint is unauthenticated HTTP on localhost: any local process can call it while the server is on. Turn
  the Fusion MCP server off when not modelling.
- Setup downloads about 66 MB of starter assets when Blender is installed; `--offline` skips them.
- Downloaded `.blend` files can run Python on open: keep Blender's "Auto Run Python Scripts" off and run Blender with
  `--disable-autoexec`, as the project's render skill does.
- The Autodesk Fusion 360 Gallery Dataset it can read is licensed for non-commercial research only: commercial work
  uses its own models.
- Young single-author repository: keep the pin; re-read the changes before moving it.

## Lessons

None recorded: suggested, not used yet. Unverified: Fusion MCP behaviour itself (read, not run) and the Windows paths
(the project's paths are macOS-first: `python3`, `/Applications/Blender.app`).

## Proven by

Not yet used by a project of the user's. Read for safety at the pinned commit (2026-12-12): no hooks, no settings or
permission changes, no package installs.

## Instead

- [blender-recipes](blender-recipes.md): meshes for games and renders, not parametric CAD.
