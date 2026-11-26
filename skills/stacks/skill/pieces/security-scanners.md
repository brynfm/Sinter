---
name: security-scanners
kind: piece
realm: web
status: tried
proven_by: a small web app's first scan run, 2026-11
description: Free web scanners run from the PC: Nuclei, OWASP ZAP with a portable JRE, sslyze; attack scans on a local copy only, read-only graders on live.
---

## Pick it when

- The owner asks for a security test of a running web app, under safety gates: attack scans on a local copy only,
  cut off from live systems; every outside contact told to the owner first; live = read-only graders with the
  owner's OK. A code or design review alone -> security-audit skill.
- A local copy can stand up: preview or dev server, seeded data, a test login per role.
- No admin rights, no Docker or WSL: all of it runs from a user folder outside the repo.
- The set, each from the official release, checked against the publisher's checksum, then the OS malware scanner
  over the folder:
  - Nuclei: the Windows zip from its GitHub releases; checksum file `checksums.txt` in the same release.
  - OWASP ZAP: the cross-platform package (no installer, no admin); SHA-256 in the release notes. Java from a
    portable Eclipse Temurin JRE beside it; checksum from the Adoptium API.
  - sslyze: from PyPI into its own venv; runs from the PC against the live site, read-only.
  - Mozilla Observatory API v2: a live header grader, no account.

## Pros

- Free, local, no account and no email registration.
- Nuclei: broad template library (misconfigurations, exposures, known CVEs); one command per run.
- ZAP: crawls as a logged-in role; passive and active scans; an automation plan file makes the run repeatable.
- sslyze: the TLS checks SSL Labs runs, without registering.
- Junk requests shake out unhandled errors that show in the target's log.

## Cons

- Noise: on a local copy most flags are local-only (headers the proxy adds, cookies over http) or template
  misfires; triage takes as long as the run.
- Slow against a small dev server (run times under Lessons); the server must outlive the whole chain.
- Nuclei contacts a public callback server by default: the owner must know first.
- One run so far: access control by role (member, outsider) not yet scanned.

## Lessons

### Settings

- Nuclei on a small dev server: `-c 10 -rl 30 -timeout 15 -mhe 200 -etags dos,intrusive -type http`; the reasons
  are in Traps (small web app, 2026-11).
- ZAP automation plan: spider + passive + active as a logged-in role; context = the local origin only, every other
  host out of scope (small web app, 2026-11).
- Measured 2026-11, small web app on a one-loop Python dev server: Nuclei about 1.5 h at `-c 10 -rl 30`, 17 seed
  URLs; ZAP spider + passive + active 27 min (active 26), 727 URLs, 2 threads. Server lifetime set to 4 h.

### Outside contacts

The list told to the owner before a run: each default contact, what it sees, its off switch. Flags from memory and the
first run's notes, not yet checked against each tool's own help.
- Downloads at setup (GitHub releases, Adoptium, PyPI): the PC's address, once.
- Nuclei interaction callback (ProjectDiscovery's public Interactsh server): a random session id and the PC's
  address, never code or target data; off with `-ni` (unverified: check the tool's --help before the run).
- Nuclei update check at each start: the PC's address and its version; off with `-duc` (unverified: check
  the tool's --help before the run).
- Nuclei template download (GitHub): the PC's address; `-update-templates` as its own announced step before the
  scan, then `-duc` keeps the scan from fetching again (unverified: check the tool's --help before the run).
- ZAP update and add-on check at start: the PC's address and its version; off with
  `-config start.checkForUpdates=false` and add-on updates off, or `-silent` for no unsolicited requests
  (unverified: check the tool's --help before the run).
- Mozilla Observatory API: the live hostname, and the live site sees the grader; off = not run.
- sslyze: only the live host it checks; off = not run.

### Traps

- Nuclei defaults (25 hosts x 150 requests/s) swamped a one-loop dev server: target marked unresponsive after 30
  errors and skipped, about 2 GB RAM -> `-c 10 -rl 30 -timeout 15 -mhe 200` (small web app, 2026-11).
- Nuclei's first run downloads its template library, over 10 min inside the scan -> `-update-templates` first,
  separately (small web app, 2026-11).
- Nuclei TCP banner templates (database detection) fired on an HTTP port -> `-type http` (small web app, 2026-11).
- Nuclei registers with ProjectDiscovery's public Interactsh server by default: it sees a random session id and the
  PC's address, never code or target data -> tell the owner before the run; owner kept it on (small web app,
  2026-11).
- ZAP session died mid-scan on a sign-out link -> exclude sign-out, sign-in and account paths (small web app,
  2026-11).
- ZAP "GET for POST" fired on GET confirm pages -> read the GET handler; writes POST-only with CSRF = noise (small
  web app, 2026-11).
- Missing HSTS, a version in the Server header, cookies without Secure: local server only; the reverse proxy and CDN
  add them -> one ordinary GET/HEAD to live, with the owner's OK, before reporting (small web app, 2026-11).
- A NUL byte in a static path crashed the handler locally; one plain request the owner OK'd showed the live front
  answering 400 -> rated defence in depth, still fixed (small web app, 2026-11).
- Scanner reports found nothing real; the target's log did (tracebacks grouped by exception type) -> log watching is
  a step (small web app, 2026-11).
- Preview server relaxes rate limits: scans never exercised them -> rate limits stay with unit tests (small web app,
  2026-11).
- Scanning live would have tripped the CDN's rate-limit rule and could overload a small VM -> local copy as target
  (small web app, 2026-11).
- sslyze "not compliant" with Mozilla intermediate: the CDN's free edge also accepts some ECDHE CBC suites and
  secp521r1 -> edge default, not origin: an infra note to the server owner (small web app, 2026-11).
- SSL Labs API needs an email registration -> skipped where anonymity matters; sslyze covers its TLS checks (small
  web app, 2026-11).
- WSL2 unavailable (Virtual Machine Platform off) -> native Windows builds and a portable JRE (small web app,
  2026-11).

## Proven by

A small web app's first scan run, 2026-11: Python web server behind a reverse proxy and CDN; Nuclei and ZAP on a
local copy, Observatory and sslyze on live. No Critical or Important; one Minor, found through the server log.

## Instead

- Docker images of the same tools where Docker runs: no JRE to manage; not tried.
- A hosted scanner (paid DAST): scans live, outside the local-copy gates: the owner's own decision and budget,
  never run by a session; not tried.
- SSL Labs: same TLS grade as sslyze, needs an email registration.
- Burp Suite Community: manual testing by hand, not a scripted run.
- security-audit skill: reads code and finds what scanners cannot (authorisation logic, secrets); run both.
