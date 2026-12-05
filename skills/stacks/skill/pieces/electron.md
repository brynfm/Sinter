---
name: electron
kind: piece
realm: desktop
status: suggested
proven_by:
description: Electron: desktop app from a TypeScript web UI with its own Chromium and Node; same rendering on every OS, large install, signing and updates to plan.
---

## Pick it when

- A desktop app (installer, tray, files, OS menus) whose team writes TypeScript and wants one web UI that renders the same on Windows, macOS and Linux.
- Needs Node APIs or npm packages in the app itself, or a mature update and test ecosystem.
- Install size and memory matter less than identical behaviour everywhere.

## Pros

- Bundles its own Chromium and Node: no per-OS web view differences (Electron 45, Chromium 156, Node 24, 2026-12).
- One toolchain: Electron Forge, the docs' recommended all-in-one packager; electron-builder an alternative with signing and notarization built in.
- Auto-update: built-in `autoUpdater` (Squirrel); free update.electronjs.org for public GitHub repos on Windows and macOS; private repos need a small update server.
- Largest ecosystem of the desktop web shells; tests via WebdriverIO's electron service or Playwright (experimental Electron support).

## Cons

- Ships a whole browser runtime: large installer and memory use (not measured here: measure on the first build).
- New major every 8 weeks; only the latest 3 majors get fixes: falling behind = unpatched Chromium.
- Code signing costs: Windows (Azure Artifact Signing cheapest, not in every country; else a certificate on hardware or cloud HSM), macOS Apple Developer Program 99 USD a year + notarization on a Mac.
- Security is the app's job: a 20-item checklist (docs).

## Lessons

None recorded: researched, not built (2026-12).
Researched traps (electronjs.org security, code-signing, timelines):
- Node reachable from web content (`nodeIntegration` on, `contextIsolation` off) -> both default-safe, sandbox every renderer, narrow `contextBridge` API in the preload, CSP, validate IPC senders, fuses off (`runAsNode`).
- Falling behind majors -> upgrade on the 8-week cadence, gate on the app's tests.
- SmartScreen warnings on Windows -> sign every release with the same identity; EV no longer skips reputation (since 2024).

## Proven by

Not yet used by a project of the user's as an app. (CIDE runs tests on VS Code's own Electron: electron-node-tests, a different use.) Researched 2026-12 (j275): electronjs.org docs (packaging, updates, code signing, security, timelines, automated testing), releases.electronjs.org, electron.build, Apple Developer Program page.

## Instead

- Small installer, Rust core, mobile too -> tauri.
- No OS integration needed -> pwa.
- Tool-like UI, one native binary -> egui-eframe-tray (tried).
- One user on own machine, data app -> dash in the browser (proven).
