---
name: unreal-shot-capture
kind: piece
realm: game
status: suggested
proven_by:
description: Trailer and still shots as data (level, camera, length, resolution) rendered by Movie Render Queue through an editor Python recipe.
---

## Pick it when

- A trailer or stills come from an Unreal game.
- Shots will be re-rendered as levels change.

## Pros

- Shots re-render after a level change without anyone re-recording them.
- A shot list is data: reviewable as a diff, like the cut list that uses it.
- Builds on the editor Python recipes the game project already runs.

## Cons

- Needs the editor open on the machine that holds the game project.
- Movie Render Queue settings differ per project and take a first round to tune.
- The recipe lives in the source project, so the media session hands each capture over to that project's session.

## Lessons

None yet.

## Proven by

Not yet used by a project of the user's.

## Instead

- The user records a shot with Sequencer in the editor.
- Turntables from models with [blender-recipes](blender-recipes.md).
