---
name: presentation
kind: stack
realm: office
status: suggested
proven_by:
description: Slides for a meeting or to send: a Slides artifact by default; a PowerPoint file for a company template, PowerPoint editors, offline use or confidential figures.
---

## Pick it when

- Slides for a meeting or to send.
- Slides artifact: the default. Not confidential, no company template; shared by link, downloads as .pptx or PDF (check the download's layout on first use).
- PowerPoint file: company template, colleagues edit in PowerPoint, shown offline or with no sign-in. Always when confidential.
- HTML click-through: only for interactive content (a demo, a clickable prototype); colleagues cannot edit it.
- Fallback: Slides artifact missing on the account -> the built-in pptx skill.

## Not for

- Figures read at a glance or on a refresh: the [dashboard](dashboard.md) stack.
- Video, trailers or social posts: the [media-production](media-production.md) stack.

## Pieces

- [slides-artifact](../pieces/slides-artifact.md): the default; fast, shared by link.
- [pptx-file](../pieces/pptx-file.md): template, PowerPoint editors, offline, confidential.
- [stand-in-data](../pieces/stand-in-data.md): confidential figures, before the deck.

## Roles

- presentation author (suggested): keeps the deck files, notes and stand-in together. Use one chat Project per output so the next deck starts in its own Project.

## Tools

- private-data skill (suggested): confidential figures -> a stand-in first; the deck then a PowerPoint file only.
- built-in pptx skill (suggested): the PowerPoint file, and the fallback with no Slides artifact.
- website skill (suggested): an HTML click-through's checks.
- Slides artifact (suggested): the default deck type.

## Proven by

Not yet used by a project of the user's. Added 2026-11-12 with the private-data skill.

## Gaps

- A confidential deck's real figures filled by code: not built; today the user types each real value in PowerPoint.
