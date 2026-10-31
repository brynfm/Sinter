---
name: modelling-loop
kind: piece
realm: game
status: tried
proven_by: game project
description: Complex 3D assets by Blender recipes in capped rounds: independent critic, automatic checks, one profile per asset kind.
---

## Pick it when

- Complex hard-surface asset (building, vehicle), no person reviewing each pass.
- Not yet: characters and other kinds; runs still to come.

## Pros

- Round cap + written state: resumable, carries over to other asset kinds.
- Core stayed shared moving from buildings to a vehicle; a profile holds what differs.
- User approves references and a look, not every round.
- Form rounds raised the critic's score on one vehicle 5.5 -> 9 of 10 over about a dozen iterations (2026-10).

## Cons

- Unproven beyond hard-surface.
- Summary number cannot judge a spatial arrangement: render and look.

## Lessons

- Round cap hit before form good enough -> cap stops and asks the user, who can give more rounds; never passes the asset silently (a game project, 2026-10).
- Material tuning plateaued after about two rounds -> stop, settle a baseline, research how the industry does it (a game project, 2026-10).
- Blockout shown as progress reads as failure -> show results only from a finished step; report early steps in words (a game project, 2026-10).

## Proven by

- A game project: three buildings, one vehicle; since 2026-10.

## Instead

- One-off recipes, a person judging each round: one base asset took ten spec revisions.
- AI 3D generators: rejected, see [blender-recipes](blender-recipes.md).
