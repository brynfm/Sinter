---
name: tauri
kind: piece
realm: desktop
status: suggested
proven_by:
description: Tauri v2: desktop (and mobile) app with a web UI on the OS's own web view and a Rust core; small installer, permission model, web view differs per OS.
---

## Pick it when

- A desktop app with a web UI (TypeScript) where a small installer and low memory matter, and the core logic suits Rust.
- Wants a permission model for what the UI may call, or the same app on Android/iOS later.
- Targets Windows and macOS mainly; Linux users on recent distros.

## Pros

- No bundled browser: uses WebView2 (Windows, preinstalled on 11, self-updating), WKWebView (macOS, iOS), WebKitGTK (Linux), Android WebView; minimal app under 600 KB (Tauri docs claim).
- Rust core: speed, one language with the project's other Rust (rust piece).
- Capabilities: per-window grants of which commands the UI may call; scoped permissions.
- Bundles for every desktop OS (MSI/NSIS, dmg, deb/rpm/AppImage/Flatpak/Snap) and mobile stores.
- Updater plugin with mandatory signature check.

## Cons

- Web view differs by OS and version: features and rendering vary; Linux WebKitGTK oldest (e.g. 2.36 on Ubuntu 22.04); macOS versions out of support get no WebKit updates.
- By default every registered command is callable from every window: capabilities must be written, not assumed.
- Testing: WebDriver on Windows and Linux (tauri-driver, WebdriverIO service); macOS has no WKWebView driver (WebdriverIO embedded server or a paid fork).
- Same OS signing costs as electron (Windows certificate or Azure Artifact Signing, Apple notarization); building a Windows installer off Windows needs a custom sign command.
- Smaller ecosystem than Electron; real-app size not measured here.

## Lessons

None recorded: researched, not built (2026-12).
Researched traps (v2.tauri.app):
- Web feature missing on one OS -> check caniuse against the oldest WebKit targeted; test on the oldest Linux distro and macOS supported.
- Lost updater private key -> existing installs can never update: keep it in a secrets store with a backup (backup skill).
- Over-broad capabilities -> grant only needed commands, scoped; remove unused commands at build.

## Proven by

Not yet used by a project of the user's. Researched 2026-12 (j275): v2.tauri.app (architecture, web view versions, capabilities, distribute, updater, Windows signing, size, WebDriver tests).

## Instead

- Identical rendering everywhere or Node needed -> electron.
- No OS integration -> pwa.
- No web UI wanted, one native binary -> egui-eframe-tray (tried).
