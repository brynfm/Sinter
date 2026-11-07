# website: pages and HTML apps that read as designed, with no invented facts

## In chat

- Static checks only: this sandbox has no browser. Never `--render`, `--render-url`, `--shots` or `--url`; never
  install a browser, Playwright or any package. A pip or Playwright hint in the checker's output: ignore it here.
- Work folder: copy the user's upload into a fresh folder; a zip -> unzip it there. Check that folder, never the
  folder the upload landed in beside other files. WordPress, a static generator or a framework: ask for the built
  output (saved pages, `dist/`, `build/`, `_site/`).
- Say in the result: render checks (overflow, contrast, sticky bars, script errors, fold, widths) were not run, no
  browser here; check those by eye in a browser.
- No screenshots: walk gates.md's judged list from the code (markup, CSS, text), and say so.
- `js-rendered` WARN = content checks skipped, not passed: say so in the result; walk the markup built in the JS
  strings by eye. A page built by its script is never "clean" on exit 0 alone.
- Review (step 7): one pass in this thread, fresh eyes on the source, the check output and gates.md's judged list;
  say it was an in-thread review, not an independent one.
- Output: changed or new files written to the outputs folder (`/mnt/user-data/outputs` when it exists) and offered as
  downloads (one file, or a zip of the folder for several); the report in the reply.

## In Claude Code

- The page's source is in the repo. A framework or generator: build it with the project's own build command, check
  the output folder (`dist/`, `build/`, `_site/`), fix in the source the evidence points to. Never start the user's
  app or install packages without asking.
- `python <skill folder>/check.py design <output folder>` on the built output. Render checks only where Playwright for
  Python and a browser are installed (`python -c "import playwright"` exits 0):
  `python <skill folder>/check.py design <output folder> --render --shots <scratch folder>` (eight widths and
  screenshots); walk gates.md's judged list against the 375 and 1280 screenshots. Not installed: static checks only,
  say render checks were not run, and ask before installing anything. Render on a cloud machine is unverified.
- Only on the user's yes: `--render-url <base>` in place of `--render` (a preview server already running), and
  `python <skill folder>/check.py seo <output folder> --url <live base>` (network, at most 50 requests, that host only).
- Review (step 7): where a subagent tool exists, one independent reviewer with fresh context gets the source, the
  check output, gates.md's judged list and any screenshots, no transcript; its first word is ship, fix or rebuild.
  None: review in this conversation and say so.
- Result: commit the changed files with the checker's Summary line in the message; a cloud machine is thrown away,
  so push the working branch. Waivers go in the page, or in `website-waivers.txt` kept in the repo and passed with
  `--waivers <path>`.

## Both surfaces

A build mode, an audit mode and an SEO check, around one checker: `python <skill folder>/check.py design <folder>`.
`<skill folder>` = the folder this file was read from; every path below is relative to it. Python only.

Read for the job, only that:
- build: this file, then `references/craft.md` (content, copy, forms, links, pictures); `references/gates.md` when a
  finding needs explaining, and at the judged walk.
- audit (only when the user names it: "audit", "check my page", "check my app"): `references/audit.md`.
- seo: `references/seo.md`.

Kind first, from the files or one question: an internal HTML app (tool, form, dashboard, one file with inline CSS
and JS, for colleagues) or a public page (visitors, search). Internal app = design checks only; `seo` only for a
public page (its canonical, og and sitemap WARNs are noise for an app).

## The checker

- Reads what a browser gets: built HTML and CSS, never framework source. Fix in the source the evidence points to
  (selector, text).
- `python <skill folder>/check.py design <folder>`: design checks. Landing page not `index.html`:
  `python <skill folder>/check.py design <folder> --landing <file>`.
- `python <skill folder>/check.py seo <folder>`: SEO checks, public pages only.
- Output: `FAIL|WARN <id> <file>:<lines> <evidence>`, at most 40 lines, then the Summary line. All findings:
  `python <skill folder>/check.py design <folder> --json`.
  Exit 0 clean, 1 a FAIL left, 2 usage, 3 the checker crashed (a bug in it: say so, never read it as a FAIL).
- Kinds: hard (correctness, access, honesty: fix it, never waivable), taste (a waivable house rule), WARN (suspected:
  look, then fix or confirm), seo.
- Waive a taste check with its reason, in the page: `<!-- website: waive <id> <reason, 24+ chars, about this page> -->`
  (CSS: `/* ... */`). House style for a whole site: `website-waivers.txt` in the checked folder, same lines, plus
  `exclude <glob>` for bundled library CSS.
- Confirm a WARN that is true (a metric the user gave), any kind's WARN: `website: confirm <id> "<text in the
  finding>" <where from, 24+ chars>`. A confirm that matches no hit warns.

## Build

1. Pre-flight: read what the user gave: brand files or a design note (they win over taste rules: waive with their
   reason), existing pages, the real product or tool.
2. Ask once, in one message: the material (what real text, screenshots, facts exist), the audience, the one action a
   user or visitor should take, the tone. "Go ahead" = infer, state the inferences in one line, no more asks.
3. Shape: a material inventory (real / slot / absent), the user's job, the sections or screens it needs. A public
   page adds one signature: the memorable thing, on the first screen. With the design-direction skill present, take
   its palette, type and layout direction here. Tokens (colours, type, spacing) in one block.
4. One Picks block to the user, once: direction, sections, the signature (public page), which facts are slots. A
   redirect window, not a question round.
5. An internal app: build the whole working screen; honest content, the taste rules, the checker. A public page: hero
   first (nav and hero only), `python <skill folder>/check.py design <folder>` (with `--render` where your part above
   allows), fix, then the rest of the page.
6. Sweep: check until no hard or taste FAIL is left, WARNs looked at. One batch of fixes per run; after three runs,
   tell the user what remains and why. Walk gates.md's judged list (against screenshots where they exist, else from
   the code).
7. Review once, when the result is the user's first look: by your part above; first word ship, fix or rebuild.
8. Copy: craft.md's limits, then the humanizer skill's pass over all visible text, if present.
9. A public page: `python <skill folder>/check.py seo <folder>`; fix FAILs; look at WARNs.
10. Handoff (craft.md's last section): the Summary line, whether render checks ran, every waiver and its reason,
    every slot, the one material that would help most, the claims kept as given; the files as your part above says.

## Honest content (craft.md has the detail)

- Never invent a number, quote, name, logo, review, price, date or count. A fact the page needs and does not have is
  a marked slot ("Release date to be announced"), listed in the handoff.
- Never fake an action: a form with no endpoint says nothing was sent; an unknown link points to a section here.
- A product that exists is shown as it is (a capture the user supplies or approves), never a mock passed off as it.
- Never a placeholder name, lorem ipsum, a placeholder image service, or text the build left behind.

## Never

- Run the checker over a folder of source and output together (read twice): give it the built output.
- Loosen a hard check by editing the page's meaning: fix the cause, or tell the user why it cannot be fixed.
- Put an API key, password or token in a page: anyone who opens it can read them.
