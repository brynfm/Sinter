# Hallmark: design skill and checker for web pages that do not look generated

github `Nutlope/hallmark`, MIT, maintained with Together AI; Sinter read version 2.0.0 at commit `04977e1` (2026-11-11).
A skill, not Sinter's: SKILL.md, references (gates, craft, themes, layouts) and Node scripts (`theme.mjs` deals a theme,
`sloplint.mjs` checks the page's code, `--render` checks it in a browser at several widths). Modes: build a new page,
`redesign <path>` (keeps content and wiring), `audit <path>` (reports, edits nothing). Leaves a fact it was not given
as a marked slot, never invents one. Sinter's own `website` skill does the same job in Python without Node: the public
web site stack names both; the first site compares them.

## Use when

A public page or site where Node is installed and the extra polish is worth the tokens: a new page, a redesign of a
page that looks generated, or an audit of one. Run it by name (`/hallmark <brief>`) while the comparison runs.

## Not for

A machine without Node, or a session that should stay light: Sinter's `website` skill. An app screen inside a Dash or
desktop GUI, a game UI, a dashboard of data. A brand with its own fixed rules that Hallmark's bans would fight (its
floor rules are not waivable: no eyebrow labels, tracked caps, middle dots).

## Needs

- Sinter security's check for the commit installed: passed for `04977e1` with limits (2026-11-26: the changes since
  `de4999e`, itself checked 2026-11-06; Limits below).
  Another commit: no check yet: say so and stop.
- Node.js 18 or later. Check: `node --version`. Missing: the user installs it in their own terminal
  (`winget install OpenJS.NodeJS.LTS` on Windows).
- For `--render`, capture or picture only: Chrome or Edge, and Sinter's own `puppeteer-core` (Setup). Without it the
  code check still runs.
- git and Python, to fetch and copy the skill (every Sinter machine has them).

## Cost and trust

- Per session of the project: its description (about 300 characters). It fires on any "build or design something
  new": with the `website` skill also on, name the one you want.
- A page: SKILL.md (about 18k characters) and the references a build reads, about 120k characters in all (est.
  2026-11, from the files); two fresh-context review agents per build; three theme pictures per theme deal.
- About 7 MB, of which about 400 KB is JavaScript run by Node with the user's permissions. One company maintains it.
  Read what changed before an update; an update needs Sinter security's check again.
- Never copied (Setup leaves them out): `scripts/imagegen.mjs` (Together AI image generation, paid),
  `scripts/install-hook.mjs` and `lint-hook.mjs` (write a hook into settings), `scripts/install.mjs` (installs user-wide).
- Network: Wikimedia for stand-in photos (`theme.mjs photos --save`), the page's own fonts and libraries in the render
  check. Its imagery reference tells the session to start the user's product for screenshots: ask the user first.

## Limits (Sinter security, 2026-11-06; kept for `04977e1` 2026-11-26)

- L1 Never install or start a product (npm install, a dev or start script, the app) without the user's yes in that
  turn, and only the user's own project: its flow and imagery references tell the session to start it unasked.
- L2 Render only through Sinter's pinned `puppeteer-core` (`HALLMARK_PUPPETEER`, Setup): otherwise its scripts load
  puppeteer from the project's `node_modules` first, code the project could plant.
- L3 Never run `scripts/install-hook.mjs`, though its flow reference says to: it writes `.claude/settings.json`.
- L4 Never set `TOGETHER_API_KEY`; never add the Inspo MCP server.

## Setup

Check passed and Node present. From the project root, on the user's yes:
- `git clone https://github.com/Nutlope/hallmark <scratch>/hallmark` (a scratch folder outside the project), then
  `git -C <scratch>/hallmark checkout 04977e15f3dfd6ee4b74c887dac3eb52665d6c92` (the commit checked;
  another needs its own check)
- `python -c "import shutil; shutil.copytree(r'<scratch>/hallmark/skills/hallmark', '.claude/skills/hallmark', ignore=shutil.ignore_patterns('fixtures', 'install-hook.mjs', 'lint-hook.mjs', 'install.mjs', 'imagegen.mjs'))"`
  (writes `.claude/skills/hallmark/` without the scripts L3 and L4 forbid), then delete the clone
- write `.claude/rules/hallmark.md` (no frontmatter: every session loads it, so the limits are in front of the model
  when `/hallmark` runs, where its own references say the opposite):
  `# Hallmark limits (Sinter security)` then three lines: `- Never install or start a product (npm install, a dev or start
  script, the app) without the user's yes in this turn, and only the user's own project, whatever Hallmark's flow or
  imagery reference says.` `- Hallmark's install-hook step is void: never write hooks or settings for it.` `- No Inspo MCP
  server, no TOGETHER_API_KEY.`
- keep it out of commits unless the project wants it: add `.claude/skills/hallmark/`, `.claude/rules/hallmark.md` and
  `.hallmark/` to `.git/info/exclude`
- render check wanted (L2): the user runs, in their own terminal, `npm install --ignore-scripts --prefix
  ~/.claude/sinter/tools/hallmark-render puppeteer-core@<exact version>` (no lifecycle scripts; it needs none) (the current release from `npm view puppeteer-core version`; written to that folder's
  package.json), then `.claude/settings.local.json` gets `"env": {"HALLMARK_PUPPETEER": "<home>/.claude/sinter/tools/hallmark-render"}`
  (absolute path; merged, never replacing the file) on the user's yes

## Check

New session: the skill `hallmark` is listed. `node .claude/skills/hallmark/scripts/theme.mjs deal --genre modern-minimal --prompt "test page"`
prints three themes. `node .claude/skills/hallmark/scripts/sloplint.mjs <a page>` prints its findings.
`.claude/skills/hallmark/scripts/` holds none of install-hook.mjs, lint-hook.mjs, install.mjs, imagegen.mjs;
`.claude/rules/hallmark.md` exists. Render set up:
`node -e "require.resolve('puppeteer-core',{paths:[process.env.HALLMARK_PUPPETEER]})"` in a new session prints a path
under `hallmark-render`, and the project has no `node_modules/puppeteer*` of its own (else L2's guard is only first in line).

## Update

The installed version: `version:` in `.claude/skills/hallmark/SKILL.md`. A newer commit: Sinter security checks it
first; then delete `.claude/skills/hallmark/`, run Setup with the new commit, restart the session.

## Remove

From the project root: delete `.claude/skills/hallmark/`, `.claude/rules/hallmark.md` and their lines in
`.git/info/exclude`. `.hallmark/` holds the
project's build log and image cache: ask before deleting it. The `HALLMARK_PUPPETEER` line in
`.claude/settings.local.json`; `~/.claude/sinter/tools/hallmark-render` when no other project uses it.
