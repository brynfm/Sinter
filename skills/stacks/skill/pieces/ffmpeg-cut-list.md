---
name: ffmpeg-cut-list
kind: piece
realm: media
status: suggested
proven_by:
description: The edit as a JSON cut list (clips, in and out, titles, music, fades, size) rendered by a Python script calling ffmpeg.
---

## Pick it when

- Trailers and short clips cut from captured footage.
- Edits happen in conversation and should show as a diff.

## Pros

- Each edit is a text diff of the cut list; a re-render applies it.
- No editing app; the same list renders the same video every time.
- ffmpeg runs on every machine the user has.

## Cons

- Titles stay simple (ffmpeg's text drawing); animated titles need more.
- No timeline preview: the user sees renders, not a scrubber.
- ffmpeg is a separate install, asked of the user at the project's first step (winget package `Gyan.FFmpeg` on Windows).

## Lessons

None yet.

## Proven by

Not yet used by a project of the user's.

## Instead

- Remotion: TypeScript and Node, for animated titles and motion graphics.
- An editing app run by the user, with Claude preparing clips and notes.
