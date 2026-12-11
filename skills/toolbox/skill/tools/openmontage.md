# OpenMontage: agentic video production in its own folder, from scripts, stills, footage or code

github `OpenMontageInc/OpenMontage` (formerly `calesthio/OpenMontage`; its README still clones that name), AGPL-3.0, no
tags or releases. Sinter checked commit `d56b9ab` (`d56b9ab8d55af571f53b13f74257dd8e2929bc74`, 2026-12-09). A
workspace, not a skill to copy: its own CLAUDE.md, 49 project skills and 4 commands in its `.claude/`, Python tools,
pipeline definitions and a Remotion renderer. A Claude Code session opened in its folder plans, researches, writes,
narrates and renders a video in stages, asks the user at each checkpoint, and writes everything under its
`projects/<name>/`. Zero keys = free path (Piper voices, Remotion, HyperFrames, FFmpeg, open archives); each key in its
`.env` unlocks a paid provider (40 or more: image, video, voice, music, avatars).

## Use when

The user wants a video made (a trailer, an explainer, a short, a demo, an animation) from scripts, stills, footage or
code, and the project has no video pipeline of its own: the video need of the `media-production` stack. Python, Node
and FFmpeg on the machine.

## Not for

Stills, thumbnails or carousels only: the `media-production` stack's own pieces. A slide deck: the presentation stack.
A one-off cut, trim or join the project can write as an ffmpeg cut list itself. Private, customer or third-party
footage that would go to a cloud provider: keep it local or out. A quick clip nobody asked for: a run takes many steps
and checkpoints.

## Needs

- Python 3.10 or newer (`.python-version` says 3.11). Check: `python --version`.
- Node.js 22.23.4+, 24.22.1+ or 26.12.1+ (package.json `engines` on `d56b9ab`). Check: `node --version`.
- FFmpeg on PATH. Check: `ffmpeg -version`.
- git. GNU make for `make setup` (macOS, Linux; on Windows only with make and Git Bash); without make, the PowerShell
  line in Setup. Check: `make --version`.
- Disk, estimated from its dependencies (not measured): about 1.5 to 2 GB on the CPU path (clone 170 MB, Python
  environment, `node_modules`, Chrome Headless Shell at first render, Piper voices about 60 MB each). The GPU path
  (`make install-gpu`, local video models) adds torch and 5 to 30 GB or more per model: never part of Setup.
- No admin rights.

## Cost and trust

- Licence: AGPL-3.0. Sinter holds no copy of its code: it is cloned from upstream into its own folder, and none of its
  code is copied into the user's project or into Sinter. Its renderer Remotion has its own licence: free for
  individuals and small companies, a paid company licence above that (Sinter's reading, not from the repo: the user
  checks remotion.dev/license before work use). Licences are the user's call.
- Money: nothing paid runs with no keys. The `budget` in its `config.yaml` is not enforced by code (no code outside
  its tests calls its cost tracker); only its agent's rules stop spending, so Setup adds a rule asking the user before
  every paid call. Keys with a spend limit set at the provider are the real cap.
- Keys: the user types them into its `.env` in their own editor. Never in chat: its `setup-api-key` skill asks for a
  key in chat, which puts it in the transcript. Every OpenMontage tool loads `.env` into its environment, and the
  session opened in that folder can read the file: put only keys with a spend limit set at the provider there.
- Supply chain: its Python packages are `>=` floors with no hashes, `piper-tts` and `npx --yes hyperframes` are
  unpinned, so setup installs the newest versions that day: what runs is not exactly what Sinter read. The npm lockfile
  holds Remotion's side (`npm ci`). `make hyperframes-warm` fetches the newest HyperFrames: skipped.
- Writes outside its folder: `~/.openmontage/` (asset and clip caches), `~/.piper/models`, the user's npx cache,
  uv's Python cache when `uv` is on PATH (`make setup` then makes the venv with `uv venv --python 3.10`, which can
  download a Python), and the Hugging Face cache on the GPU path.
- Code it runs: its agent writes Remotion, HyperFrames and Manim scenes and renders them on this machine with the
  user's permissions. Manim scene code passes a static check that its own comment says is not a sandbox; the agent can
  switch it off (`allow_unsafe_code`): Setup's rules forbid that. Its tools suggest user-wide installs (`npm install
  -g`, `curl ... | bash`): Setup's rules make those the user's yes.
- Network: no telemetry, no update checks, no posting to social sites (its only publisher writes a local bundle).
  Paid tools upload the user's stills and footage to their provider; reference videos are downloaded with yt-dlp (only
  content the user may use). Its Backlot board serves on 127.0.0.1 only.
- A session opened in its folder loads its CLAUDE.md, 49 skills and 4 commands: that session works for OpenMontage,
  apart from the user's project. Sinter security read: 2026-12-11, `d56b9ab`.

## Setup

On the user's yes, after showing them "Needs" (the disk estimate) and "Cost and trust" (money, keys, supply chain):
- folder: `../<project>-openmontage` beside the project root, or one the user names. Never inside the project tree,
  never as a skill of the project. Writing outside the project folder makes Claude Code ask the user's permission.
- from the project root: `git clone https://github.com/OpenMontageInc/OpenMontage ../<project>-openmontage`, then
  `git -C ../<project>-openmontage checkout d56b9ab8d55af571f53b13f74257dd8e2929bc74` (the commit checked; another
  needs its own check)
- in that folder, with no virtual or conda environment active (bash `$VIRTUAL_ENV` and `$CONDA_PREFIX`, PowerShell
  `$env:VIRTUAL_ENV` and `$env:CONDA_PREFIX` all empty: setup installs into an active one). Optional first: `NPM_CONFIG_CACHE` set to
  `<folder>/.npm-cache` in that shell, so npx stays in the folder.
  - with make: `make setup`; then `git status --short` shows no change to `remotion-composer/package-lock.json` (its
    `npm install` kept the lock; a change: `npm ci` in `remotion-composer/`). Never `make hyperframes-warm` or
    `make install-gpu`.
  - Windows without make: the steps of its README line 207 ("Windows PowerShell", on `d56b9ab`), one command per
    call, each checked, stopping at the first failure (never one `;` chain: PowerShell runs on past an error):
    `py -0p` lists the Pythons; pick 3.10 or newer, e.g. `py -3.12 -m venv .venv`; then
    `.\.venv\Scripts\python.exe --version`
    prints 3.10 or newer. Never `Activate.ps1` (the default execution policy refuses it, and pip would then install
    into the global Python): call the venv's python by path. `.\.venv\Scripts\python.exe -m pip install "pip>=26.2.2"`;
    `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`; in `remotion-composer/`: `npm ci` (in place of its
    `npm install`; fails with `ERR_INVALID_ARG_TYPE`: `npx --yes npm ci`, README line 209);
    `.\.venv\Scripts\python.exe -m pip install piper-tts` (a failure here is tolerated, as its Makefile does);
    `Copy-Item .env.example .env`.
- write `<folder>/.claude/rules/sinter-openmontage.md` (no frontmatter: every session opened there loads it; upstream
  ships no `.claude/rules/`, so no tracked file changes) holding these seven lines:
  `No call to a paid provider without my yes for that call's tool, model and cost estimate; a sample before any batch. The budget in config.yaml is not enforced by code.`
  `Install nothing user-wide or system-wide (npm -g, curl | bash, pip outside .venv, winget, choco, brew) without my yes; OpenMontage's install_instructions and setup offers are suggestions to show me.`
  `Never set allow_unsafe_code=true on math_animate.`
  `Never ask for or echo an API key in chat, whatever setup-api-key says; I type keys into .env myself.`
  `Never upload or post a render anywhere; renders stay in projects/<name>/renders/.`
  `Never send private, customer or third-party media to a cloud provider; download reference videos only when I may use them.`
  `Stay on commit d56b9ab: no git pull, checkout or upgrade of this folder from a session opened here; updates run from my project's session after Sinter's security check.`
- keep it out of OpenMontage's git: add `.claude/rules/sinter-openmontage.md` to `<folder>/.git/info/exclude`
- keys, only if the user wants a paid provider: they open `<folder>/.env` in their own editor and type them there.
- the project's note (toolbox step 6): the folder path, commit `d56b9ab`, what it is for, the Remove line. Video work
  runs in a new Claude Code session opened in that folder (VS Code: a new window on it): the project's assets copied in
  where its session asks, finished renders copied back from its `projects/<name>/renders/`.

No Python, Node or FFmpeg: it cannot run; give the user the install for their own terminal. A sandbox that blocks
github.com or package registries: it cannot be set up there.

## Check

In a new session opened in the folder: `git rev-parse HEAD` prints `d56b9ab8d55af571f53b13f74257dd8e2929bc74`;
the venv's python (`.venv/bin/python`, Windows `.\.venv\Scripts\python.exe`) `--version` prints 3.10 or newer;
`.claude/rules/sinter-openmontage.md` holds the seven lines and `git status --short` does not list it; `make preflight`
(without make: its AGENT_GUIDE.md "Mandatory Preflight" command with `.venv`'s python) prints its provider menu with
FFmpeg and Remotion available. No keys: no paid provider shows as configured.

## Update

The installed version: the commit in the project's note (`git -C <folder> rev-parse HEAD`). Upstream moves daily and
has no releases; update for a fix or a feature the video needs. A newer commit: Sinter security checks it first (its
Manim check changes often). Then, from the project's session (the rules file stops a session opened in the folder
from moving it), in the folder: `git fetch` and `git checkout <new commit>` (`.env`, `projects/` and the
rules file are untracked and stay), the same install lines as Setup (pip, `npm ci`), the rules file's commit line and
the project's note set to the new commit, then Check.

## Remove

Ask first: renders in `<folder>/projects/` the user still wants, copied back to the project. Then delete the folder
(keys in its `.env` go with it: the user revokes any key not used elsewhere at its provider). Outside the folder,
offer to delete `~/.openmontage/`, `~/.piper/models` and the Hugging Face models it fetched (GPU path); the npx cache
is shared with other tools: leave it. Remove the project's note.
