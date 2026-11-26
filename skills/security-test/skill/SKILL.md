---
name: security-test
description: Use ONLY when the user asks for a security test or scan of their running web app (Nuclei, ZAP, sslyze, TLS or header graders): free scanners against a local copy, never the live site. A code or design review is security-audit.
---

# security-test: free scanners against a local copy of the app

Opt-in: runs on the user's ask only; no skill or rule calls it. Tools, where from, versions, settings, run times,
lessons: stacks piece `security-scanners` (stacks skill, `pieces/security-scanners.md`). Read it before G4; never
copy its values here.

## Surface

- claude.ai chat, or no shell: say the run cannot happen here; offer this procedure as steps the owner runs.
- Sandbox blocking downloads or network: work up to G4, stop there, say so.
- Claude Code on the web: local copy inside its container; downloads under its network policy (blocked -> stop at G4).

## Gates: each unmet = stop, say which

1. **G1 Ask.** The user asked for a test or scan of the running app. Code or design review, threat model ->
   security-audit skill; stop here.
2. **G2 Target.** Attack scanners (Nuclei, ZAP active scan, any fuzzer) only against a local copy: detached
   worktree of the deployed commit + the project's preview or dev server, seeded data, a test login per role. Never
   the live site. No local copy possible -> stop; never fall back to live. Live site = read-only graders only (e.g.
   Mozilla Observatory, sslyze from this machine), each named to the owner, with their OK.
3. **G3 Third parties.** List every outside contact the run makes and what each sees (e.g. Nuclei's interaction
   callback server: a random id + this machine's address; a grader API: the host name). Tell the owner before the
   run; their OK, or that contact switched off.
4. **G4 Tools.** Outside the repo, no admin. Official release only; checksum against the publisher's. Windows:
   Defender scan of the tools folder; other OS: the platform's scanner, or say none ran. An install needing admin:
   the user runs it.

## Run

1. Target up for the whole chain (server lifetime past the piece's measured run times). One background chain:
   Nuclei, then ZAP spider + passive + active as a logged-in role, sign-in, sign-out and account paths excluded.
   Settings from the piece. Graders on live separately, as G2 allows.
2. Watch the target's log during the run: count tracebacks, group by exception type. A real bug can show there and
   in no scanner report.
3. Triage every flag before reporting:
   - Header or cookie finding: one plain GET/HEAD to live; a local server lacks what the proxy or CDN adds.
   - ZAP "GET for POST": read the GET handler (a confirm page that writes nothing = noise).
   - Local-only crash: one plain request to the live front; blocked there -> defence in depth, still a finding.
   - Protocol templates firing on an HTTP port: noise.
4. Report in the project's `docs/security/`: findings by severity, each with fix and test; "Scanner noise, checked"
   (each flag, why); Not covered. App fixes -> the session owning that feature; infra notes -> the server or
   platform owner. Fix nothing in others' files.
5. Record the run: one line in `docs/security/scan-runs.md` (create it if missing): date, target = local copy at
   its commit, tools and versions, findings pointer, lessons -> the stacks piece.
6. Lessons (trap -> fix, generic project, month): add to the piece's Lessons (stacks skill, contribute mode).
   Lessons from later runs go there too, never here.
