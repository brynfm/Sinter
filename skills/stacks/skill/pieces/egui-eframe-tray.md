---
name: egui-eframe-tray
kind: piece
realm: desktop
status: tried
proven_by: native desktop app
description: Native Windows tray tool in Rust: eframe + tray-icon, one exe, no web view or runtime, light when idle.
---

## Pick it when

- Small always-running Windows tool with a live view.
- Large forms-heavy app: unknown.

## Pros

- One exe, no web view or runtime; immediate mode suits a view updating live.
- Repaint rate set by what shows; no paint while hidden.
- OpenGL backend only; no wgpu, persistence or extra fonts: stays small.
- Scripted window run takes screenshots, records UI-thread cost: an agent checks the look with no person watching.

## Cons

- Tray needs the main thread's message loop, so the window runs on its own thread: extra direct dependency.
- Days of daily use, not weeks.

## Lessons

- Window on its own thread -> direct dependency on eframe's windowing crate, not re-exported, at the matching version (a native desktop app, eframe 0.37, tray-icon 0.24, 2026-10).
- Rows appearing only in one mode widened a panel, clipped its neighbour -> check layouts in every mode, not just the default (a native desktop app, 2026-10).

## Proven by

- A native desktop app with hardware input: one user, days of daily use; since 2026-10.

## Instead

- Qt binding, web-view shell: candidates, not tried.
- Local web app in the browser -> [local-desktop-app](../stacks/local-desktop-app.md).
