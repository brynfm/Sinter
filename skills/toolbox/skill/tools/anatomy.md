# anatomy: hand-crafted isometric SVG figures that explain an idea as a machine

github `wheresryan22/anatomy`, MIT, small team (13 contributors), last release v1.1.0 (2026-10-12); Sinter checked
commit `1482e84` (2026-10-18, newer than the release). A skill, not a plugin: SKILL.md, references, `kit/` (plain
ESM that writes SVG and HTML) and Node scripts that check the result in headless Chrome. The session writes a Node build
script per figure; it prints a standalone HTML page (dark and light), with motion, a live readout and optional WebGL
effects, or a React component. It can print a figure as an A4 PDF. Worked examples ship with it (nine on `1482e84`).

## Use when

The user asks for an illustrated figure that explains a technical idea as a physical object (a rig, a gauge, a lock,
an engine cut open) for docs, a blog post, a landing page or an article: isometric, interactive, "premium", and worth
hours of work. Or a print of such a figure (poster, handout).

## Not for

A boxes-and-arrows diagram of a system, a flow or a schema: archify (it reads the code and checks the layout). A chart
or dashboard of data: the `dataviz` skill. A page to publish on claude.ai: the Artifact tool. A quick sketch: it sizes
every request, and its smallest figure takes 30 to 90 minutes. A figure nobody asked for: its description fires on any
"explanatory diagram or figure", so Setup's rules line limits it to requests.

## Needs

- Node.js 20.10 or newer (SKILL.md `compatibility`; on `1482e84`). Check: `node --version`.
- Chrome, Chromium or Edge for the checks (its scripts look for each, and `CHROME_PATH`; Windows always has Edge).
- git and Python (every Sinter machine has them), to fetch and copy it.

## Cost and trust

- Per session of the project: its description (about 1,000 characters on `1482e84`). A figure: SKILL.md (about 34k
  characters) and the references it needs; a Figure is 30 to 90 minutes, a Hero 2 to 4 hours, an Epic 6 hours or more
  (it says the size first and starts an Epic only on the user's choice).
- About 2 MB after Setup (kit, scripts, references, example sources), run by Node with the user's permissions. No npm
  dependencies, no install scripts.
- Network: none in the kit. The check scripts start headless Chrome on a temporary profile (deleted after) and talk to
  it on `127.0.0.1` only.
- Never copied (Sinter security, 2026-11-29, `1482e84`): `scripts/publish.mjs` and `references/publish.md` (push a figure
  to the community gallery `wheresryan22/anatomy-community` and open a pull request there with the user's GitHub login:
  an outward write), `scripts/session.mjs` (reads the user's Claude Code transcripts under `~/.claude/projects` to
  count minutes and tokens for that pull request), tests, evals, other agents' config, and the built PDFs and HTML of
  the examples (about 24 MB; each example's build script makes them again).

## Setup

Node present. From the project root, on the user's yes:
- `git clone https://github.com/wheresryan22/anatomy <scratch>/anatomy` (a scratch folder outside the project), then
  `git -C <scratch>/anatomy checkout 1482e8469b0a9e0d8cc18ea2740a01423d29ae80` (the commit checked;
  another needs its own check)
- `python -c "import shutil; shutil.copytree(r'<scratch>/anatomy', '.claude/skills/anatomy', ignore=shutil.ignore_patterns('.git', '.github', 'evals', 'tests', 'agents', '*.test.mjs', '*.pdf', '*.html', 'publish.mjs', 'publish.md', 'session.mjs'))"`
  (writes `.claude/skills/anatomy/`), then delete the clone
- write `.claude/rules/anatomy.md` (no frontmatter: every session loads it) holding these two lines:
  `Make Anatomy figures only when I ask for one, and tell me the size and time first.`
  `Anatomy's gallery publish is void: never publish a figure or open a pull request for it.`
- keep them out of commits unless the project wants them: add `.claude/skills/anatomy/` and `.claude/rules/anatomy.md`
  to `.git/info/exclude`

No Node: it cannot run; give the user the Node install for their own terminal. A sandbox that blocks github.com: the
user runs the clone and checkout above in their own terminal; copy as above. Never GitHub's zip of the commit: it can
differ from the files checked.

## Check

New session: the skill `anatomy` is listed. `node .claude/skills/anatomy/examples/dial-indicator/build.mjs` writes an
HTML page beside the script that opens. `.claude/skills/anatomy/scripts/` holds neither `publish.mjs` nor
`session.mjs`; `.claude/rules/anatomy.md` holds both lines.

## Update

The installed version: the commit in this page (CHANGELOG.md in the copy). A newer commit: Sinter security checks it
first; then delete `.claude/skills/anatomy/`, run Setup with the new commit, restart the session.

## Remove

From the project root: delete `.claude/skills/anatomy/`, `.claude/rules/anatomy.md` and their lines in
`.git/info/exclude`. Figures the session built live in the project where the user asked for them: ask before deleting
any.
