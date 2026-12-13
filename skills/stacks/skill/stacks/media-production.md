---
name: media-production
kind: stack
realm: media
status: suggested
proven_by:
description: Trailers, stills and carousels for a project's audience: shots as data, ffmpeg cut lists, one review page; the user posts.
---

## Pick it when

- Video, stills or carousels for a project's audience: a game trailer, store images, thumbnails, social posts.
- The user posts them; drafts wait for the user's yes.

## Not for

- Site pages: the website skill and the [public web site](public-web-site.md) stack.
- In-game cinematics shipped in the game.
- Anything posted by Claude.

## Pieces

- [unreal-shot-capture](../pieces/unreal-shot-capture.md): shots rendered from the source game.
- [ffmpeg-cut-list](../pieces/ffmpeg-cut-list.md): the edit as a JSON cut list rendered by ffmpeg.
- [review-queue-page](../pieces/review-queue-page.md): one page where drafts wait for the user.
- [reference-sets](../pieces/reference-sets.md): examples the user likes, per output kind.
- Optional: [token-stills](../pieces/token-stills.md) for thumbnails and slides in the project's look.
- Optional: [elevenlabs-audio](../pieces/elevenlabs-audio.md) for sound effects.
- Optional: [visual-review](../pieces/visual-review.md) for looking at drafts cheaply.
- Optional: [playwright-python](../pieces/playwright-python.md) for rendering pages to images.
- Optional: [design-tokens-mirror](../pieces/design-tokens-mirror.md) for the project's colours and type.
- Optional: [editor-python-recipes](../pieces/editor-python-recipes.md) under the shot capture.
- Optional: [blender-recipes](../pieces/blender-recipes.md) for stills and turntables from models.

## Roles

- media (suggested): owns cut lists, stills, the review page and references. Uses approved read-only source material.
- capture (suggested): the source project's role owns and runs the capture recipe. Route any handoff through both project coordinators and the required access checks. Keep projects separate if no approved route is available.

## Tools

- website skill (suggested): honest captions and any page work.
- humanizer skill (suggested): captions, titles, descriptions.
- toolbox skill (suggested): ffmpeg install on the user's yes.
- OpenMontage via the toolbox skill (suggested): a video made by agents (trailer, explainer, short) in its own folder beside the project; paid providers only on the user's yes.

## Proven by

Not yet used by a project of the user's. Added 2026-11-10 from the user's picks.

## Gaps

- Music source and licence: no piece yet. At the trailer step, 2-3 options with licences (free library, generated, the user's own); a licence file beside every track.
