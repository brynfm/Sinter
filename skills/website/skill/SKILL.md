---
name: website
description: Use when building or auditing a public web page or site (landing page, product or game site, docs page). Honest content with marked gaps, rules against the generated look, a Python checker run until clean, a light SEO check. With Node, the toolbox's Hallmark is the heavier option.
---

# website: public pages that read as designed, with no invented facts

Not for app screens, dashboards or game UI.

A build mode, an audit mode and an SEO check, around one checker: `python "${CLAUDE_SKILL_DIR}/check.py"`.
Python only; `--render` needs Playwright for Python and a browser (Edge on Windows does). Nothing paid, no account.

Read for the job, only that:
- build: this file, then `${CLAUDE_SKILL_DIR}/references/craft.md` (content, copy, forms, links, pictures) and
  `${CLAUDE_SKILL_DIR}/references/gates.md` when a finding needs explaining or at the judged walk.
- audit (only when the user names it): `${CLAUDE_SKILL_DIR}/references/audit.md`.
- seo: `${CLAUDE_SKILL_DIR}/references/seo.md`.

## The checker

- Reads what a browser gets: built HTML and CSS, never framework source. A framework project: build it, check the
  output folder (`dist/`, `build/`, `_site/`), fix in the source the evidence points to (selector, text).
- `check.py design <output folder> [--render] [--shots <dir>]`: design checks. `--render` serves the folder on
  127.0.0.1 and runs a browser at eight widths; `--render-url <base>` uses a preview server the session started, only
  on the user's yes. `--landing <file>` names the landing page when it is not `index.html`.
- `check.py seo <output folder> [--url <live base>]`: SEO checks; `--url` adds a few network checks, at most 50
  requests, never off that host.
- Output: `FAIL|WARN <id> <file>:<lines> <evidence>`, at most 40 lines, then the Summary line. `--json` = all.
  Exit 0 clean, 1 a FAIL left, 2 usage, 3 the checker crashed (a bug in it: say so, never read it as a FAIL).
- Kinds: hard (correctness, access, honesty: fix it, never waivable), taste (a waivable house rule), WARN (suspected:
  look, then fix or confirm), seo.
- Waive a taste check with its reason, in the page: `<!-- website: waive <id> <reason, 24+ chars, about this page> -->`
  (CSS: `/* ... */`). Project-wide house style: `website-waivers.txt` at the root, same lines, plus `exclude <glob>`
  for bundled library CSS. The project's design doc says why.
- Confirm a WARN that is true (a metric the user gave), any kind's WARN: `website: confirm <id> "<text in the
  finding>" <where from, 24+ chars>`. A confirm that matches no hit warns.
- Playwright missing: the checker says how to install it; ask the user before installing anything.

## Build

1. Pre-flight: read the project first: its design doc or brand files (they win over taste rules: waive with their
   reason). A design system adopted (`.claude/design-system.json`): `design_system.py show <name>` first; its tokens
   and guidance win over taste rules. Also read the framework and how it builds, existing pages, the real product or
   game. Never start the user's app or install packages without asking.
2. Ask once, in one message: the material (what real text, screenshots, art, video, facts exist), the audience, the
   one action a visitor should take, the tone. "Go ahead" = infer, state the inferences in one line, no more asks.
3. Shape: a material inventory (real / slot / absent), the visitor's job, the sections it needs, one signature: the
   memorable thing, on the first screen. With the frontend-design skill present, take its palette, type and layout
   direction here. Use the project's tokens; new ones go in one token block.
4. One Picks block to the user, once: direction, sections, the signature, which facts are slots. A redirect window,
   not a question round.
5. Hero first: nav and hero only; `check.py design <out> --render`; fix; then the rest of the page.
6. Sweep: check until no hard or taste FAIL is left, WARNs looked at. One batch of fixes per run; after three runs,
   tell the user what remains and why. Walk the judged list in gates.md against the 375 and 1280 screenshots.
7. Fresh-context review once, when the page is the user's first look: an agent by the agents rule's screenshot row (`fable`, high; `sessions.py fable`
   first; no such row: `sonnet`, high) gets the
   screenshots, the source, the check output and gates.md's judged list, no transcript; its first word is ship, fix
   or rebuild. One round. No agent tool: review in-thread and say so.
8. Copy: craft.md's limits, then the humanizer skill's pass over all visible text.
9. A public page: `check.py seo <out>`; fix FAILs; look at WARNs.
10. Handoff (craft.md's last section): the Summary line, every waiver and its reason, every slot, the one material
    that would help most, the claims kept as given.

## Honest content (craft.md has the detail)

- Never invent a number, quote, name, logo, review, price, date or count. A fact the page needs and does not have is
  a marked slot ("Release date to be announced"), listed in the handoff.
- Never fake an action: a form with no endpoint says nothing was sent; an unknown link points to a section here.
- A product that exists is shown as it is (a capture the user supplies or approves), never a mock passed off as it.
- Never a placeholder name, lorem ipsum, a placeholder image service, or text the build left behind.

## Never

- Read, fetch or run Hallmark's or another tool's code from here: the toolbox skill sets those up.
- Run the checker over a repository root (source and output read twice): give it the output folder.
- Loosen a hard check by editing the page's meaning: fix the cause, or tell the user why it cannot be fixed.
