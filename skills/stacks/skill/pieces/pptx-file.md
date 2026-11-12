---
name: pptx-file
kind: piece
realm: office
status: suggested
proven_by:
description: PowerPoint file by the built-in pptx skill: company template, colleagues edit in PowerPoint, shown offline or with no sign-in; always when confidential.
---

## Pick it when

- Company template; colleagues edit in PowerPoint; shown offline or with no sign-in.
- Always when confidential: each real figure a visible token (`[[Net amount Q3]]`); charts are native PowerPoint charts on stand-in data, `STAND-IN` in each chart title. The reply lists every token and chart; the user types the real values in PowerPoint, then searches `[[` and `STAND-IN`: none left.

## Pros

- Opens wherever PowerPoint does; colleagues edit it.
- The company template's own masters, fonts and colours.
- Confidential: no real figure reaches Claude; a missed token stays visible.

## Cons

- Slower than a Slides artifact; the layout is checked by rendering the file.
- Confidential decks: real values typed by hand (the presentation stack's Gaps).

## Lessons

None yet.

## Proven by

Not yet used by a project of the user's.

## Instead

- `slides-artifact`: fast, shared by link, not confidential.
