---
name: visual-review
kind: piece
realm: any
status: tried
proven_by: game project
description: Visual checks that cost little: numeric and text checks first, then a cropped or downscaled image, sheets judged by a short agent that returns words.
---

## Pick it when

- Work judged by looking: renders, screenshots, review sheets, HUD or page captures, effects frames.
- The same kind of image is checked round after round (a modelling loop, an effects sweep, a page redesign).

## Pros

- A number that can say pass or fail (pixel diff against a baseline, a size or count from the file, a checker's output) costs a tool call; an image costs its pixels in every later call of that context.
- One sheet of small tiles shows several views side by side in one read, so views can be compared at a glance.
- A short agent that looks and returns words keeps the images out of the main session's context.

## Cons

- Some judgements need the real pixels: fine detail, colour, a spatial arrangement a number cannot describe.
- A downscaled or cropped image can hide the very defect being looked for: pick the size from what must be seen.
- An agent's verdict is words from a model: a second look in the main session is still needed when it matters.

## Lessons

- An image read stays in the context for every later call: a median of 28 later calls carried each one, so the carry cost about thirty times the first read -> judge sheets in a short agent that returns text (a game project, 2026-10).
- Image tokens grow with pixels, about width x height / 750 with no automatic downscale near full size: a 1932 x 1932 sheet measured 4851 tokens -> sheets at 1568 px or less where the detail allows, about half the cost (a game project, 2026-10).
- Most capture cost was the number of rounds, not the pixels: each capture is a normal tool call -> fewer, better-aimed rounds; numeric checks between them (a game project, 2026-10).
- Capture folders grew to gigabytes from re-runs of one sweep -> a new run of a sweep deletes the older runs of it, keeping the newest one or two (a game project, 2026-10).
- Review galleries, captures and frame dumps reached 5-7 GB per session -> one current per asset, the new one replaces the old; compressed video and a few stills, never a full-resolution frame set; model files linked, never embedded; kept until the user's feedback, then deleted, the final video, the chosen stills and the recipe to make it again kept (a game project, 2026-12).
- Images were about 1% of all input over a week, and about a tenth in art-heavy sessions -> worth these habits in art work, not a rule for every project (a game project, 2026-11).

## Proven by

- A game project: modelling-loop review sheets, effects captures and HUD screenshots; measured 2026-10 to 2026-11.

## Instead

- Reading every capture full size in the main session: simplest, and fine when images are rare.
- Numbers only, never looking: misses what no check was written for; looks still find defects.
