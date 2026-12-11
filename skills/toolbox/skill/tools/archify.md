# archify: checked, interactive HTML diagrams and one-page explainers

github `tt-a1i/archify`, Apache-2.0, one maintainer, releases every few days. A skill, not a plugin: the release asset
`archify.zip` unpacks to the folder `archify/` (SKILL.md, references, and Node scripts: renderers, validators, a
browser check). The agent writes a JSON description of the diagram; `node bin/archify.mjs finalize` validates it,
renders standalone HTML (dark/light, node details, path tracing, image/SVG/WebM export) and checks it in a real browser.
Types: architecture, workflow, sequence, data flow, lifecycle/state, ERD, class, tree, timeline, waterfall; also a
one-page explainer (conclusion first, panels, its own diagrams and charts). Accepts Mermaid; reads the repository for
code-backed diagrams.

## Use when

The user wants a diagram they will open, keep or send: how a system fits together, a request's path, a pipeline, a
schema, a state machine, a history or a timing breakdown. Or an answer as a one-page explainer to share. Best when the
diagram must match the code (it reads the repo and its checks fail on what it cannot lay out cleanly).

## Not for

A dashboard (archify's own rule). A diagram in a brand's look, a type it lacks (Gantt, Wardley map, journey, org
chart) or a redrawn draw.io, Excalidraw or PlantUML file, not tied to the code: diagram-design. A page to publish on
claude.ai: the Artifact tool. A diagram inside a markdown document that must diff in git: Mermaid text in the document. A quick answer in chat. A page nobody asked for: from
3.3 its default explainer mode, `proactive`, makes one unasked for a complex flow, diagnosis, comparison, report or
plan; Setup's rules line sets `on-demand` (pages only on request). Never `always-on`.

## Needs

- Node.js within `engines.node` of the skill's `package.json` (>=18 on 3.2.0, 2026-10-29). Check: `node --version`.
- Chrome, Edge or Chromium for the browser check (it looks for each; Windows always has Edge).
- curl (Windows PowerShell: `curl.exe`) and Python (every Sinter machine has it), to fetch and unpack the release.

## Cost and trust

- Per session of the project: the skill's description (~1,000 characters on 3.3.2, 2026-11-26; ~900 on 3.2.0).
  Nothing runs until asked. A diagram: the session reads its SKILL.md (~25k characters on 3.3.2) and the references
  the type needs, writes the JSON, runs `finalize`; repair rounds when a check fails. Each diagram is a
  standalone HTML file of about 0.8 MB (the viewer inlined), in `.archify/<type>-<slug>-<time>/`
  under the working directory.
- About 18 MB of JavaScript run by Node with the user's permissions; it reads the repository for code-backed diagrams.
  Widely installed, active, but one maintainer: read the release notes before an update.
- Network: at most once a day, a GET of its release manifest (`updateManifestUrl` in `skill-release.json`), no project
  data sent; a delivery may then show an update notice. `ARCHIFY_UPDATE_CHECK_DISABLED=1` stops it (`env` in
  `.claude/settings.local.json`).

## Setup

Node present. From the project root, on the user's yes (an existing `.claude/skills/archify/`: see Update):
- `curl -fL -o archify.zip https://github.com/tt-a1i/archify/releases/latest/download/archify.zip`
- `python -m zipfile -e archify.zip .claude/skills/` (writes `.claude/skills/archify/`), then delete `archify.zip`
- write `.claude/rules/archify.md` (no frontmatter: every session loads it) holding these two lines:
  `[archify explainer: on-demand] Make Archify explainer pages only when I ask for one.`
  `Every Archify diagram sets meta.feedback_links: false (Mermaid input: @meta feedback_links=false).`
  The second hides the page footer's feedback and "Star on GitHub" links (3.3; per diagram, no global switch).
  Its SKILL.md puts a mode change in the global `~/.claude/CLAUDE.md`, which reaches every project: the user
  changes the mode in this file instead
- keep them out of commits unless the project wants them: add `.claude/skills/archify/`, `.claude/rules/archify.md`
  and `.archify/` to `.git/info/exclude`
- the user does not want the daily update check: `"env": {"ARCHIFY_UPDATE_CHECK_DISABLED": "1"}` in
  `.claude/settings.local.json`

No Node: it cannot run; give the user the Node install for their own terminal. A sandbox that blocks github.com: the
user downloads `archify.zip` from the release page and puts it in the project root; unpack as above.

## Check

`node .claude/skills/archify/bin/archify.mjs doctor` exits 0 and names the browser it found. New session: the skill
`archify` is listed. `node .claude/skills/archify/bin/archify.mjs demo .archify/demo` writes a diagram that opens.
`.claude/rules/archify.md` holds the `[archify explainer: on-demand]` and `feedback_links: false` lines.

## Update

The installed version: `.claude/skills/archify/skill-release.json`. A delivery's notice, or the releases page, says a
newer one exists. Read its release notes, delete `.claude/skills/archify/`, run Setup's download and unpack again,
then restart the session.

## Remove

From the project root: delete `.claude/skills/archify/`, `.claude/rules/archify.md`, their lines in
`.git/info/exclude`, and the `env` line if set.
`.archify/` holds the user's diagrams: ask before deleting it.
