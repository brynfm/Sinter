# stacks: starter stacks and pieces, each a decision with its reasons

## In chat

- The reader's project lives elsewhere: advise from the entries, and write the files a choice needs (a README, a
  config, a starter layout) in a work folder, offered from the outputs folder (`/mnt/user-data/outputs` when it
  exists) as downloads; a repository as one zip.
- HTML app -> hosted: build the repository from the uploaded file and offer it as a zip; the user pushes it.
- A choice worth keeping (step 4): one line for the user's design note, in the reply.
- Pieces that need a machine with a browser or a toolchain (Playwright, Rust, Unreal): name them; nothing runs here.

## In Claude Code

- The project is the repo in the working folder: read what it already uses (its manifest files, CI config, README,
  design notes) before suggesting a piece, and fit each piece to it.
- Apply an adopted piece in the repo only on the user's yes: its files, config and a test that proves it works,
  run once. Never install a package or tool without asking.
- Step 4's line and step 6's Lessons go in the project's own design note or plan in the repo; never a new file just
  for them.
- HTML app -> hosted: build the repository in the working folder (or a new folder the user names; on a cloud machine inside the clone, since outside it is lost and cannot be pushed).
- Commit what was applied with the entry it came from in the message; a cloud machine is thrown away, so push the
  working branch.

## Both surfaces

A starter stack per kind of app, made of swappable pieces. Each entry = when to pick it, pros, cons, lessons, proof,
what else was considered. Suggestions, never rules: the user's project decides for itself.

Statuses (say it when citing an entry). "Proven" = in the catalogue author's own projects, not the reader's: the
reader's org, hosting and rules may differ. In entries, "the user" and "Sinter" = the catalogue author and the
author's tooling repo.
- `proven`: in real use in one of the author's projects for weeks.
- `tried`: used in one project, early or small.
- `suggested`: a default no project of the author's has used yet.
- `gap`: nothing proven for this need (stacks only).

Files: `INDEX.md` (one line per entry, by realm: read it first), `stacks/<name>.md`, `pieces/<name>.md`. Read only the
entries the job needs, never the folders whole. This pack holds part of the catalogue: an entry named by another but
missing here = not packed; say so, never guess its content.

## Choosing

1. Read `INDEX.md`. Starting a project: the stack for this kind of app; shared or published: also
   [licences](pieces/licences.md). One piece: the pieces of its realm and `any`.
   An office output (a deck, a dashboard, a recurring report): the office realm.
2. Read that stack or piece, then only the pieces it needs. By the work:
   - A single-file HTML app that must call an API or be shared: "HTML app -> hosted" below; checks with the website
     skill.
   - A web site or app for many users: [public-web-site](stacks/public-web-site.md); typed code
     [typescript-web](pieces/typescript-web.md); page checks [playwright-python](pieces/playwright-python.md) (needs a
     machine with a browser; not in chat); hosting a public site the user owns: [vercel](pieces/vercel.md);
     a security test of the running app: [security-scanners](pieces/security-scanners.md) (scanners need a machine;
     not in chat).
     An app that takes payments or sign-ins, one researched set (suggested): [nextjs](pieces/nextjs.md),
     [postgres-drizzle](pieces/postgres-drizzle.md), [better-auth](pieces/better-auth.md),
     [stripe-connect](pieces/stripe-connect.md). Installs and works offline as an app: [pwa](pieces/pwa.md).
   - A small web app with stored data: [python](pieces/python.md) +
     [sqlite-sqlalchemy-alembic](pieces/sqlite-sqlalchemy-alembic.md); hosting is the org's (below).
   - Python data work or a script that runs anywhere: [python](pieces/python.md),
     [python-stdlib-cli](pieces/python-stdlib-cli.md).
   - CI and tests: [ci-pipelines](pieces/ci-pipelines.md); browser tests
     [playwright-python](pieces/playwright-python.md) (needs a machine with a browser; not in chat).
   - A project's first server, domain or deploy job: [hosting-checklist](pieces/hosting-checklist.md).
   - A choice worth keeping a record of: [decision-records](pieces/decision-records.md).
   - Work judged by looking at images (renders, screenshots, review sheets): [visual-review](pieces/visual-review.md).
   - Trailers, stills, thumbnails or carousels for a project's audience:
     [media-production](stacks/media-production.md): shots [unreal-shot-capture](pieces/unreal-shot-capture.md),
     the edit [ffmpeg-cut-list](pieces/ffmpeg-cut-list.md), images [token-stills](pieces/token-stills.md), drafts
     [review-queue-page](pieces/review-queue-page.md), taste [reference-sets](pieces/reference-sets.md) (ffmpeg, Unreal
     and Playwright need a machine; not in chat).
   - 3D/CAD in Autodesk Fusion: [fusion-modeling-agent](pieces/fusion-modeling-agent.md) (an outside project at a pinned
     commit; needs Fusion on a machine; not in chat).
   - A desktop app for one user: [local-desktop-app](stacks/local-desktop-app.md) (status `gap`: read its Gaps and
     say so); a web UI in a desktop shell (researched, suggested): [tauri](pieces/tauri.md) or
     [electron](pieces/electron.md); a small always-running Windows tool: [egui-eframe-tray](pieces/egui-eframe-tray.md) with
     [rust](pieces/rust.md); background jobs in a local GUI: [daemon-thread-jobs](pieces/daemon-thread-jobs.md);
     login or raw HTTP beside a Dash app: [flask-routes](pieces/flask-routes.md) (the Dash entries are not in this
     pack).
   - Gates and test selection: [gate-scripts](pieces/gate-scripts.md), [test-selection](pieces/test-selection.md)
     (both lean on the testing skill); shell script lint: [shellcheck](pieces/shellcheck.md).
   - Tools for Claude Code, scripts and CLIs: [python-stdlib-cli](pieces/python-stdlib-cli.md),
     [electron-node-tests](pieces/electron-node-tests.md),
     [typescript-committed-js](pieces/typescript-committed-js.md),
     [mcp-thin-adapter](pieces/mcp-thin-adapter.md).
   - Unattended work on a machine: [windows-service-and-tasks](pieces/windows-service-and-tasks.md); a backup of data
     git does not hold: [encrypted-archive-backup](pieces/encrypted-archive-backup.md).
   - A presentation or a dashboard: [presentation](stacks/presentation.md), [dashboard](stacks/dashboard.md);
     pieces [slides-artifact](pieces/slides-artifact.md), [pptx-file](pieces/pptx-file.md),
     [data-artifact](pieces/data-artifact.md), [excel-workbook](pieces/excel-workbook.md),
     [power-bi](pieces/power-bi.md), [stand-in-data](pieces/stand-in-data.md). Confidential data: the
     private-data skill first.
   - A report or note made again on a rhythm: [recurring-report](stacks/recurring-report.md) with the routine skill;
     pieces [docs-artifact](pieces/docs-artifact.md), [data-artifact](pieces/data-artifact.md),
     [excel-workbook](pieces/excel-workbook.md).
   - A 3D multiplayer game: [unreal-multiplayer-game](stacks/unreal-multiplayer-game.md) and the pieces it lists
     (Unreal, Blender, audio, assets, tuning: [unreal-cpp-plugins](pieces/unreal-cpp-plugins.md),
     [csv-datatables](pieces/csv-datatables.md), [editor-python-recipes](pieces/editor-python-recipes.md),
     [blender-recipes](pieces/blender-recipes.md), [modelling-loop](pieces/modelling-loop.md),
     [elevenlabs-audio](pieces/elevenlabs-audio.md), [git-lfs](pieces/git-lfs.md),
     [server-authority-register](pieces/server-authority-register.md)).
3. Adopt, swap or add pieces to fit the project: the project decides. Language follows where the code runs (browser
   only -> JavaScript or TypeScript; anywhere else -> Python by default).
4. A choice off the catalogue, or a stack not taken: the project's design note says why, in one line.
5. Status `suggested` or `gap`, or nothing fits: research as usual and say the catalogue had nothing proven for it.
6. An adopted entry's Lessons apply from day one: carry each one that fits into the project's notes or plan.
   Its Tools: name each that fits and is in this pack; never a `declined` one.

## HTML app -> hosted

Why a local file falls short:
- Opened from disk (`file://`), the page's origin is `null`. Many APIs, and most internal ones, refuse it: the
  browser's cross-origin rules (CORS) block the call unless the server allows that origin (one sending
  `Access-Control-Allow-Origin: *` accepts `null`; most internal APIs do not). Some browsers also block `fetch` of other
  local files.
- A file on one machine cannot be shared as a link: each copy drifts, nobody knows which is current, and a fix
  reaches no one.
- An API key in the page is readable by anyone who opens it: never put keys, passwords or tokens in it.

What to hand over, as a repository: build it from the user's file (split out assets only when they help);
your part above says how it reaches the user.
```
index.html        the app's page (inline CSS and JS may stay, or move to assets/)
assets/           styles, scripts, images, fonts the page loads (relative paths)
README            what it does, who uses it, how to run it locally, which API it calls, who owns it
.gitignore        editor and OS files, local data, any secrets file
tests/            optional: checks for the app's logic (a browser test needs a machine with a browser)
```
- Relative paths throughout (`assets/app.js`, never `C:\...` or `file://`), so it runs from any host path.
- Before handing over: the website skill's checks clean, or each finding explained.

Then: the user pushes the repository to the org's git server; the org's deploy pipeline builds and hosts it. The
org owns hosting, sign-in and secrets: the API key lives in the org's secret store or a server-side proxy, never in
the page. Ask the org's platform team which pipeline and template to use; name no host here. No org pipeline: ask
the user who hosts internal tools, never pick a host for them.
- [vercel](pieces/vercel.md) is for a public site the user owns; an internal app goes through the org.
