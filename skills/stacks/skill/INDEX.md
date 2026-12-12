# Stacks index

Sessions run `stacks.py index` (organisation entries and hides included); this file lists the shipped entries only.

## web

- [local-data-web-app](stacks/local-data-web-app.md) stack, proven: Python + Dash app served on localhost: data, charts, tables, one user on own machine.
- [public-web-site](stacks/public-web-site.md) stack, suggested: Public web site or web app for many users: TypeScript, typecheck, unit + Playwright end-to-end gates.
- [better-auth](pieces/better-auth.md) piece, suggested: Better Auth: self-hosted sign-in for a TypeScript web app; users in the app's own database, passkeys and 2FA as plugins.
- [clientside-js-module](pieces/clientside-js-module.md) piece, tried: One hand-written JS module in a Dash app, no Node or bundler, for interaction a round trip cannot serve.
- [dash](pieces/dash.md) piece, proven: Dash + dash-bootstrap-components: Python-only GUI for local data apps; no JS build chain.
- [design-tokens-mirror](pieces/design-tokens-mirror.md) piece, proven: CSS custom-property tokens + semantic CSS, mirrored by a Python theme for tables and charts; test-locked.
- [flask-routes](pieces/flask-routes.md) piece, tried: Plain Flask routes beside Dash for pages Dash should not own, e.g. login; security headers.
- [nextjs](pieces/nextjs.md) piece, suggested: Next.js on Node LTS with TypeScript: pages, server actions and API routes in one codebase for a public web app.
- [playwright-python](pieces/playwright-python.md) piece, proven: Playwright through Python bindings: page checks, JS unit tests, end-to-end; no Node needed.
- [plotly](pieces/plotly.md) piece, proven: Plotly charts in Dash apps with one shared template; matplotlib only in offline scripts.
- [postgres-drizzle](pieces/postgres-drizzle.md) piece, suggested: PostgreSQL everywhere (local and production) with Drizzle; two test tiers: PGlite in-process, embedded real Postgres for locks.
- [pwa](pieces/pwa.md) piece, suggested: Progressive web app: a web app that installs from the browser, works offline through a service worker and updates itself; one codebase, no store.
- [security-scanners](pieces/security-scanners.md) piece, tried: Free web scanners run from the PC: Nuclei, OWASP ZAP with a portable JRE, sslyze; attack scans on a local copy only, read-only graders on live.
- [stripe-connect](pieces/stripe-connect.md) piece, suggested: Stripe Connect destination charges + manual payouts: a marketplace holds a seller's share until a release rule pays it out.
- [thin-callbacks-pure-core](pieces/thin-callbacks-pure-core.md) piece, proven: Logic in a pure core behind named functions; GUI callbacks only wire inputs to it.
- [typescript-web](pieces/typescript-web.md) piece, suggested: TypeScript for a public web site: tsc --noEmit, unit tests, Playwright end-to-end, dev-server run check.
- [vercel](pieces/vercel.md) piece, suggested: Vercel: managed hosting and agentic infrastructure for public web apps and AI agents; serverless, pay per use.

## desktop

- [local-desktop-app](stacks/local-desktop-app.md) stack, gap: Desktop app for the user: proven only as a local web app in the browser; one native route tried, not proven.
- [egui-eframe-tray](pieces/egui-eframe-tray.md) piece, tried: Native Windows tray tool in Rust: eframe + tray-icon, one exe, no web view or runtime, light when idle.
- [electron](pieces/electron.md) piece, suggested: Electron: desktop app from a TypeScript web UI with its own Chromium and Node; same rendering on every OS, large install, signing and updates to plan.
- [tauri](pieces/tauri.md) piece, suggested: Tauri v2: desktop (and mobile) app with a web UI on the OS's own web view and a Rust core; small installer, permission model, web view differs per OS.

## game

- [unreal-multiplayer-game](stacks/unreal-multiplayer-game.md) stack, proven: Unreal 5 C++ multiplayer game: plugins, CSV tuning, scripted editor and Blender content, gated runs.
- [blender-recipes](pieces/blender-recipes.md) piece, proven: Every 3D asset built by Blender script recipes; 2D by SVG. Never AI 3D generators.
- [csv-datatables](pieces/csv-datatables.md) piece, proven: Game tuning in CSV-backed DataTables or .ini, never binary assets: diffable, tunable in conversation.
- [editor-python-recipes](pieces/editor-python-recipes.md) piece, proven: Unreal content (maps, materials, Niagara, imports) authored by committed Python recipes, run headless.
- [elevenlabs-audio](pieces/elevenlabs-audio.md) piece, proven: Game sound effects generated with ElevenLabs; recordings only where generation fails.
- [git-lfs](pieces/git-lfs.md) piece, proven: Binary game assets through Git LFS, without lockable when there is no lock server.
- [modelling-loop](pieces/modelling-loop.md) piece, tried: Complex 3D assets by Blender recipes in capped rounds: independent critic, automatic checks, one profile per asset kind.
- [server-authority-register](pieces/server-authority-register.md) piece, proven: Unreal server RPCs: written register of network entry points, recorded server checks, census test that notices a new one.
- [unreal-cpp-plugins](pieces/unreal-cpp-plugins.md) piece, proven: Unreal 5 game code in C++, one plugin per system; Blueprint only for materials, Niagara, data subclasses.
- [unreal-shot-capture](pieces/unreal-shot-capture.md) piece, suggested: Trailer and still shots as data (level, camera, length, resolution) rendered by Movie Render Queue through an editor Python recipe.

## tools

- [claude-tooling](stacks/claude-tooling.md) stack, proven: Tools for Claude sessions: stdlib Python CLIs, TypeScript plugins with committed JS, Electron-run tests.
- [electron-node-tests](pieces/electron-node-tests.md) piece, proven: JS/TS tests run on VS Code's own Electron as Node, so no Node install is needed.
- [local-model-runners](pieces/local-model-runners.md) piece, tried: Local model runners for Pi workers and sessions on the user's own machine: llama.cpp (maintained recipe, Qwen3.8-27B) vs Ollama, LM Studio, vLLM; how the context is sized.
- [python-stdlib-cli](pieces/python-stdlib-cli.md) piece, proven: CLI tools in Python standard library only, SQLite via sqlite3, pytest: run on any machine.
- [typescript-committed-js](pieces/typescript-committed-js.md) piece, proven: VS Code extensions and Claude Code plugins in TypeScript, JS output committed so install needs no build.

## media

- [media-production](stacks/media-production.md) stack, suggested: Trailers, stills and carousels for a project's audience: shots as data, ffmpeg cut lists, one review page; the user posts.
- [ffmpeg-cut-list](pieces/ffmpeg-cut-list.md) piece, suggested: The edit as a JSON cut list (clips, in and out, titles, music, fades, size) rendered by a Python script calling ffmpeg.
- [fusion-modeling-agent](pieces/fusion-modeling-agent.md) piece, suggested: 3D/CAD in Autodesk Fusion driven by Claude through Fusion's MCP server: an outside project to clone at a pinned commit, never installed by Sinter.
- [reference-sets](pieces/reference-sets.md) piece, suggested: Per output kind (titles, thumbnails, trailer style) a folder of examples the user likes and a note; most drafts follow them, a few are fresh.
- [review-queue-page](pieces/review-queue-page.md) piece, suggested: One private Claude artifact page per media project where drafts wait; the user approves or comments, Claude copies approved files, never posts.
- [token-stills](pieces/token-stills.md) piece, suggested: Thumbnails and slides as HTML or SVG from the project's design tokens, rendered to PNG by Playwright at platform sizes kept as data.

## office

- [dashboard](stacks/dashboard.md) stack, suggested: Figures read at a glance from a table, once or on a refresh: a Data artifact by default; an Excel workbook when readers filter or the data is confidential.
- [presentation](stacks/presentation.md) stack, suggested: Slides for a meeting or to send: a Slides artifact by default; a PowerPoint file for a company template, PowerPoint editors, offline use or confidential figures.
- [recurring-report](stacks/recurring-report.md) stack, suggested: A report or note made again on a rhythm, daily to yearly: the routine skill saves the steps and checks; a Docs artifact by default, a Data artifact or an Excel workbook when the reader needs figures.
- [data-artifact](pieces/data-artifact.md) piece, suggested: Data artifact: Claude's dashboard type, shared by link; the default when the data is not confidential and readers have Claude.
- [docs-artifact](pieces/docs-artifact.md) piece, suggested: Docs artifact: one of Claude's artifact types, text for a person to read; the default output of the recurring-report stack.
- [excel-workbook](pieces/excel-workbook.md) piece, suggested: Excel dashboard workbook by the built-in xlsx skill: readers filter in Excel themselves, or the data is confidential: built on the stand-in, real rows pasted locally.
- [power-bi](pieces/power-bi.md) piece, suggested: Power BI, advice only: a large or live source, many viewers, row-level access; Claude advises and builds nothing.
- [pptx-file](pieces/pptx-file.md) piece, suggested: PowerPoint file by the built-in pptx skill: company template, colleagues edit in PowerPoint, shown offline or with no sign-in; always when confidential.
- [slides-artifact](pieces/slides-artifact.md) piece, suggested: Slides artifact: Claude's deck type, fast and shared by link, downloads as .pptx or PDF; the default when not confidential and no company template.
- [stand-in-data](pieces/stand-in-data.md) piece, suggested: Confidential data: the private-data skill makes a stand-in on the user's PC; Claude builds on it, the user swaps the real rows in locally.

## any

- [ci-pipelines](pieces/ci-pipelines.md) piece, suggested: CI test jobs that save runs without skipping the gate: the full suite before merge, early jobs path-filtered, no duplicate pipelines.
- [daemon-thread-jobs](pieces/daemon-thread-jobs.md) piece, proven: Small in-process registry of named daemon threads for a local GUI's background jobs.
- [decision-records](pieces/decision-records.md) piece, proven: Numbered decision records with considered options, including "not building X"; or doctrine + evidence.
- [encrypted-archive-backup](pieces/encrypted-archive-backup.md) piece, proven: Scripted 7-Zip encrypted archive copied to a synced folder, for data and secrets git does not hold; proven by a restore.
- [gate-scripts](pieces/gate-scripts.md) piece, proven: Test, lint/build and run-check scripts: exit non-zero, print only failures, enforce a minimum test count.
- [hosting-checklist](pieces/hosting-checklist.md) piece, suggested: Small-scale hosting checklist: shipping, config as files, accounts and access, running it; each rule marked do now, later or not at our size.
- [licences](pieces/licences.md) piece, suggested: Choosing a licence for a project that will be shared or published: MIT, Apache-2.0, GPL-3.0, AGPL-3.0, MPL-2.0, PolyForm Noncommercial, none (all rights reserved), CC licences for docs, media and data; what each lets others do, what it obliges, which fits which project.
- [mcp-thin-adapter](pieces/mcp-thin-adapter.md) piece, proven: Local MCP server as a thin adapter over the project's core: typed access for sessions; what it exposes is the safety boundary.
- [python](pieces/python.md) piece, proven: Python: proven language for local apps, data work, tools that run anywhere, editor scripts.
- [rust](pieces/rust.md) piece, tried: Rust: new tools or apps doing heavy work in their own loops, always-running or instant-start programs, a single binary.
- [shared-tree-sessions](pieces/shared-tree-sessions.md) piece, proven: Several Claude sessions in one git working tree and index: commit by pathspec, never stash, where isolated builds are costly.
- [shellcheck](pieces/shellcheck.md) piece, tried: Lint every shell script as a project test: shellcheck found by env, PATH or the Python user scripts dir, SKIP when missing, its version keys reuse.
- [sqlite-sqlalchemy-alembic](pieces/sqlite-sqlalchemy-alembic.md) piece, proven: SQLite WAL + SQLAlchemy 2 ORM + Alembic behind a repository layer; schema kept Postgres-portable.
- [test-selection](pieces/test-selection.md) piece, tried: Run only the tests a change can affect: the testing skill's map, plus per-stack selectors (pytest, nextest, vitest, jest).
- [visual-review](pieces/visual-review.md) piece, tried: Visual checks that cost little: numeric and text checks first, then a cropped or downscaled image, sheets judged by a short agent that returns words.
- [windows-service-and-tasks](pieces/windows-service-and-tasks.md) piece, proven: Long-running workers as a Windows service with a single-runner lease; unattended jobs as Scheduled Tasks.
