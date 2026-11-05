# Hallmark: design skill and checker for web pages that do not look generated

github `Nutlope/hallmark`, MIT, maintained with Together AI; CIDE read version 2.0.0 at commit `de4999e` (2026-11-04).
A skill, not CIDE's: SKILL.md, references (gates, craft, themes, layouts) and Node scripts (`theme.mjs` deals a theme,
`sloplint.mjs` checks the page's code, `--render` checks it in a browser at several widths). Modes: build a new page,
`redesign <path>` (keeps content and wiring), `audit <path>` (reports, edits nothing). Leaves a fact it was not given
as a marked slot, never invents one. CIDE's own `website` skill does the same job in Python without Node: the public
web site stack names both; the first site compares them.

## Use when

A public page or site where Node is installed and the extra polish is worth the tokens: a new page, a redesign of a
page that looks generated, or an audit of one. Run it by name (`/hallmark <brief>`) while the comparison runs.

## Not for

A machine without Node, or a session that should stay light: CIDE's `website` skill. An app screen inside a Dash or
desktop GUI, a game UI, a dashboard of data. A brand with its own fixed rules that Hallmark's bans would fight (its
floor rules are not waivable: no eyebrow labels, tracked caps, middle dots).

## Needs

- CIDE security's check passed for the commit installed (`docs/security/`, the Hallmark review, j44). None yet: say
  so and stop.
- Node.js 18 or later. Check: `node --version`. Missing: the user installs it in their own terminal
  (`winget install OpenJS.NodeJS.LTS` on Windows).
- For `--render` only: Chrome or Edge, and `puppeteer-core` where Node finds it. Without it the code check still runs.
- git and Python, to fetch and copy the skill (every CIDE machine has them).

## Cost and trust

- Per session of the project: its description (about 300 characters). It fires on any "build or design something
  new": with the `website` skill also on, name the one you want.
- A page: SKILL.md (about 18k characters) and the references a build reads, about 120k characters in all (est.
  2026-11, from the files); two fresh-context review agents per build; three theme pictures per theme deal.
- About 7 MB, of which about 400 KB is JavaScript run by Node with the user's permissions. One company maintains it.
  Read what changed before an update; an update needs CIDE security's check again.
- Never on: `scripts/imagegen.mjs` (Together AI image generation, paid; it runs only with `TOGETHER_API_KEY` set: never
  set it), `scripts/install-hook.mjs` (writes a hook into settings), `scripts/install.mjs` (installs user-wide).
- Network: Wikimedia for stand-in photos (`theme.mjs photos --save`), the page's own fonts and libraries in the render
  check. Its imagery reference tells the session to start the user's product for screenshots: ask the user first.

## Setup

Check passed and Node present. From the project root, on the user's yes:
- `git clone https://github.com/Nutlope/hallmark <scratch>/hallmark` (a scratch folder outside the project), then
  `git -C <scratch>/hallmark checkout de4999e` (the commit checked; another needs its own check)
- `python -c "import shutil; shutil.copytree(r'<scratch>/hallmark/skills/hallmark', '.claude/skills/hallmark', ignore=shutil.ignore_patterns('fixtures'))"`
  (writes `.claude/skills/hallmark/`), then delete the clone
- keep it out of commits unless the project wants it: add `.claude/skills/hallmark/` and `.hallmark/` to
  `.git/info/exclude`
- render check wanted: the user runs `npm install --no-save puppeteer-core` in the project in their own terminal

## Check

New session: the skill `hallmark` is listed. `node .claude/skills/hallmark/scripts/theme.mjs deal --genre modern-minimal --prompt "test page"`
prints three themes. `node .claude/skills/hallmark/scripts/sloplint.mjs <a page>` prints its findings.

## Update

The installed version: `version:` in `.claude/skills/hallmark/SKILL.md`. A newer commit: CIDE security checks it
first; then delete `.claude/skills/hallmark/`, run Setup with the new commit, restart the session.

## Remove

From the project root: delete `.claude/skills/hallmark/` and its lines in `.git/info/exclude`. `.hallmark/` holds the
project's build log and image cache: ask before deleting it. `puppeteer-core` installed with `--no-save`: delete
`node_modules/puppeteer-core` if nothing else uses it.
