# diagram-design: editorial diagrams and charts in a brand's look, as one HTML/SVG file

github `cathrynlavery/diagram-design`, MIT, one maintainer, 83 contributors and about 81k stars (GitHub, 2026-12-11); a
bot's version bump on nearly every merge (2.6.232 on the commit checked). Sinter checked commit `00d7c91` (2026-12-10).
A skill, not a plugin here: SKILL.md, references (one per diagram type, plus style guide, onboarding, export, import),
`assets/` (templates and worked examples of every type) and optional Python scripts (checks, exports, import
extractors). The session hand-writes a self-contained HTML file with inline SVG from a template: architecture,
flowchart, sequence, state, ER and schema, Gantt, timeline, swimlane, Wardley map, user journey, service blueprint, org
chart, Sankey, treemap, bar, line, scatter and dozens more. It brands them from a site, a design system or pasted
tokens, redraws draw.io, Mermaid, Excalidraw and PlantUML files, and exports SVG, PNG or PDF on request.

## Use when

The user asks for a polished diagram or editorial chart to put in a document, a slide, a post or print, in their
brand's look or a clean house style: a type archify lacks (Gantt, Wardley map, journey, service blueprint, org chart,
Venn, Sankey, fishbone, story map) or sized for a slide, a social card or an A4 page. Or a draw.io, Mermaid, Excalidraw
or PlantUML diagram redrawn so it looks presentable. Python is enough; no Node.

## Not for

A diagram that must match the code (it reads the repo and checks the layout), with path tracing, or a one-page
explainer: archify. An illustrated isometric figure of an idea as a physical object: anatomy. A chart or dashboard
computed from a dataset: the `dataviz` skill (diagram-design charts are hand-placed, a handful of values each). A
diagram inside a markdown document that must diff in git: Mermaid text in the document. A page to publish on
claude.ai: the Artifact tool. A quick answer in chat, or a diagram nobody asked for: its description fires on dozens of
diagram names, so Setup's rules line limits it to requests.

## Needs

- Nothing to draw: the session writes HTML from templates.
- Python 3.10 or newer for its checks, exports and import extractors (`references/doctor.md` on `00d7c91`; standard
  library only). Check: `python --version`. Its SKILL.md says `python3`; on Windows that name can be the Microsoft
  Store stub: run its commands with `python`.
- PNG and PDF export, and its render-and-look step: Playwright for Python with Chromium (check: `python -c "import
  playwright"`). Optional: without it, it skips the visual review and says so. It never installs it; the user does,
  in their own terminal.
- git and Python (every Sinter machine has them), to fetch and copy it.

## Cost and trust

- Per session of the project: its description (about 1,000 characters on `00d7c91`). A diagram: SKILL.md (about 39k
  characters), the type's reference, the style guide, a template; on first use in a project it asks whether to brand
  the style guide (website, design system, pasted tokens or the default).
- About 6.5 MB after Setup, mostly worked examples (HTML); no npm, no install scripts. Scripts run by Python with the
  user's permissions; they read the diagram or import file given and write beside it.
- Network: none in its scripts. Every diagram links Google Fonts, so opening one (or exporting it) fetches fonts from
  Google; ask for system fonts for offline or private output. Branding from a website fetches that site, only after the
  user confirms.
- Never copied (Sinter security, 2026-12-11, `00d7c91`): `scripts/report_issue.py` (drafts and, with `--submit` or the
  `DIAGRAM_DESIGN_AUTO_REPORT=1` variable, files a GitHub issue on upstream with the user's `gh` login; its SKILL.md
  section 13 tells the agent to use it whenever the skill falls short: an outward write), `scripts/mcp_server.py` (an
  MCP server SKILL.md never uses), and everything outside `skills/diagram-design/` but its licence files (plugin
  manifests, slash commands, docs, maintainer scripts, CI).
- Type references cite maintainer checkers at the repo root (`verify-*.py`, `lint-skin.py`) that Sinter does not
  copy: only `self_check.py` and `verify_geometry.py` are here; the rest is checked by eye, as its SKILL.md says for
  an installed skill.
- Its profile library writes `~/.diagram-design/profiles/` (user-wide): a snapshot of the default guide before
  onboarding, shipped presets, saved profiles; a `.diagram-design` marker at the project root resolves through it.
  Setup's rules line keeps the brand in the project copy's `references/style-guide.md` instead, so named profiles,
  presets and its reset from the snapshot are off unless the user asks (Update keeps the brand).

## Setup

Python present. From the project root, on the user's yes:
- `git clone https://github.com/cathrynlavery/diagram-design <scratch>/diagram-design` (a scratch folder outside the
  project; about 80 MB), then `git -C <scratch>/diagram-design checkout 00d7c91` (the commit checked; another needs its
  own check)
- `python -c "import shutil; source = r'<scratch>/diagram-design'; shutil.copytree(source + '/skills/diagram-design', '.claude/skills/diagram-design', ignore=shutil.ignore_patterns('report_issue.py', 'mcp_server.py', '__pycache__')); [shutil.copy(source + '/' + name, '.claude/skills/diagram-design/') for name in ('LICENSE', 'THIRD_PARTY_LICENSES.md')]"`
  (writes `.claude/skills/diagram-design/` with its licence files), then delete the clone
- write `.claude/rules/diagram-design.md` (no frontmatter: every session loads it) holding these four lines:
  `Make Diagram Design diagrams only when I ask for a diagram or chart.`
  `Diagram Design's issue reporting (its section 13) is void: never draft, file or link an upstream issue, whatever DIAGRAM_DESIGN_AUTO_REPORT says.`
  `Diagram Design's brand stays in this project: edit .claude/skills/diagram-design/references/style-guide.md. Unless I ask: never write ~/.diagram-design/ (skip its snapshot of the default guide, copy no preset there) and write no .diagram-design marker.`
  `Run Diagram Design's scripts with python, never python3 (on Windows that name can be the Microsoft Store stub).`
- keep them out of commits unless the project wants them: add `.claude/skills/diagram-design/` and
  `.claude/rules/diagram-design.md` to `.git/info/exclude`

No Python 3.10: it still draws, without checks, exports or imports; give the user the Python install for their own
terminal. A sandbox that blocks github.com: the user downloads
`https://github.com/cathrynlavery/diagram-design/archive/00d7c9184b119eb91205d659e19917bd97c5720e.zip` into a scratch
folder and unpacks it; copy as above from the unpacked folder.

## Check

New session: the skill `diagram-design` is listed. `python .claude/skills/diagram-design/scripts/self_check.py
.claude/skills/diagram-design/assets/example-architecture.html` and `verify_geometry.py` on the same file report no
findings. `.claude/skills/diagram-design/scripts/` holds neither `report_issue.py` nor `mcp_server.py`; the folder holds
`LICENSE`; `.claude/rules/diagram-design.md` holds the four lines.

## Update

The installed version: the commit in this page (`metadata.version` in the copy's SKILL.md names the minor version
only). Upstream moves almost daily; update for a fix or a type the project needs. A newer commit: Sinter security checks
it first. Then copy `.claude/skills/diagram-design/references/style-guide.md` (the project's brand) to a scratch
folder, delete `.claude/skills/diagram-design/`, run Setup with the new commit (keep its clone for this diff), and put
the saved file back when
`git -C <scratch>/diagram-design diff <old commit> <new commit> -- skills/diagram-design/references/style-guide.md`
prints nothing; else carry the brand's values into the new file by hand and show the user the result. Restart the
session. Its doctor reference may print a `/plugin install` line: never that route.

## Remove

From the project root: delete `.claude/skills/diagram-design/`, `.claude/rules/diagram-design.md` and their lines in
`.git/info/exclude`. The project's brand lives in the copy's `references/style-guide.md` and goes with the folder: offer
to save that file first. Diagrams the session made live where the user asked for them, and a `.diagram-design` marker at
the project root names a brand profile: ask before deleting any. A `~/.diagram-design/` the user asked for: theirs to
keep or delete.
