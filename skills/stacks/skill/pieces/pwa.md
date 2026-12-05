---
name: pwa
kind: piece
realm: web
status: suggested
proven_by:
description: Progressive web app: a web app that installs from the browser, works offline through a service worker and updates itself; one codebase, no store.
---

## Pick it when

- A web app people return to and want as an app icon: works offline or on a poor connection, opens fast, updates without a store.
- Users are mostly on desktop Chrome/Edge or Android; iOS users accept adding it from the Share menu.
- No deep OS access needed: files the user picks, notifications, camera through the browser are enough.

## Pros

- One web codebase for desktop and phone; install from the browser on Chrome, Edge (desktop) and Android Chrome (WebAPK); Safari macOS 14+ via File > Add to Dock (MDN, 2026-10).
- Updates ship with the site: no installer, no code signing, no store review.
- Offline and fast repeat loads from the service worker's cache; Workbox (Google, maintained, 7.4.x in 2026) covers caching recipes.
- Small: no bundled browser runtime.

## Cons

- iOS: no install prompt event; push only for home-screen apps (iOS 16.4+); Safari clears a site's storage, service worker included, after 7 days of use without visiting it, unless installed (WebKit, 2020; current rule not re-confirmed 2026-12).
- Firefox desktop does not install PWAs; Android browsers other than Chrome/Samsung add a plain shortcut.
- Background sync, badging, file handling: limited availability, Chromium mostly; feature-detect each.
- Limited file-system, hardware and background work compared with a desktop app (electron, tauri).
- Store presence needs a wrapper (PWABuilder, Trusted Web Activity): not checked.
- Lighthouse's PWA category was removed (2024); installability checks live in DevTools' Application panel.

## Lessons

None recorded: researched, not built (2026-12).
Researched traps (web.dev service worker lifecycle; WebKit blog):
- Users stuck on an old version: a new service worker URL, or a cached `sw.js` or registering page -> keep one `sw.js` URL, serve it uncached, versioned cache names cleaned in `activate`, a "new version: reload" prompt on `updatefound`/`controllerchange`.
- `skipWaiting()` with versioned assets -> mixed-version fetches break pages: skip it, or make the app tolerate both versions.
- Assuming iOS behaves like Android -> own "Add to Home Screen" hint, feature-detect every API.

## Proven by

Not yet used by a project of the user's. Researched 2026-12 (j275): MDN PWA guides, web.dev service worker lifecycle, WebKit blog (web push, storage), developer.chrome.com install criteria, Playwright service worker docs.

## Instead

- Needs OS integration, background work, a desktop installer -> electron or tauri.
- One user on own machine, data and charts -> dash (proven), served locally.
- App store discovery is the main channel -> a native or wrapped app.
- Tests: Playwright drives service workers in Chromium only (`context.serviceWorkers()`, `response.fromServiceWorker()`); test the update flow (serve v1, deploy v2 at the same URL, `reg.update()`, assert waiting + reload).
