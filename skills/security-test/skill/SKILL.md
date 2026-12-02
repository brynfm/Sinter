---
name: security-test
description: "Use ONLY when the user asks for a security test or scan of their running web app (Nuclei, ZAP, sslyze, TLS or header graders): attack scans on a local copy only; live = read-only graders with the owner's OK. A code or design review is security-audit."
---

# security-test: free scanners against a local copy of the app

Opt-in: runs on the user's ask only; no skill or rule calls it. Tools, where from, versions, settings, outside
contacts, run times, lessons: stacks piece `security-scanners` (stacks skill, `pieces/security-scanners.md`). Read
it before G3; never copy its values here.

## Surface

- claude.ai chat, or no shell: say the run cannot happen here; offer the gates and the procedure as steps the owner
  runs.
- Sandbox blocking downloads or network: work up to G4, stop there, say so.
- Claude Code on the web: local copy inside its container; downloads under its network policy (blocked -> stop at G4).

## Gates: each unmet = stop, say which

1. **G1 Ask.** The user asked for a test or scan of the running app. Code or design review, threat model ->
   security-audit skill; stop here.
2. **G2 Target.** Attack scanners (Nuclei, ZAP active scan, any fuzzer) only against a local copy: detached
   worktree of the deployed commit + the project's preview or dev server, seeded data, a test login per role.
   Never the live site. No local copy possible -> stop; never fall back to live.
   - Cut off from live systems: local or test data and test or sandbox keys only, no production secrets (no live
     `.env` copied in); outgoing mail, payments, webhooks and outside APIs stubbed or pointed at test endpoints.
   - Scope: ZAP context = the local origin only, every other host out of scope; Nuclei targets = local URLs only;
     live-domain links inside the copy are out of scope; a redirect from the copy to another host is not
     followed (fix the copy's config, or stop). Check the plan file and target list before the start.
   - Live site: read-only graders (e.g. Mozilla Observatory, sslyze from this machine) and triage requests (one
     plain GET or HEAD), each named to the owner, with their OK.
3. **G3 Third parties.** List every outside contact the run makes, what each sees and its off switch (piece:
   Outside contacts); check each off switch in the tool's own help first. Tell the owner before the run; their OK,
   or that contact switched off.
4. **G4 Tools.** Outside the repo, no admin. Official release only; checksum against the publisher's. Windows:
   Defender scan of the tools folder; other OS: the platform's scanner, or say none ran. An install needing admin:
   the user runs it.

## Run

1. Target up for the whole chain (server lifetime past the piece's measured run times). One background chain:
   Nuclei, then ZAP spider + passive + active as a logged-in role, sign-in, sign-out and account paths excluded.
   Settings from the piece. Graders on live separately, as G2 allows.
2. Watch the target's log during the run: count tracebacks, group by exception type. A real bug can show there and
   in no scanner report.
3. Triage every flag before reporting; any request to live under G2's OK:
   - Header or cookie finding: one plain GET/HEAD to live, with the owner's OK (G2); a local server lacks what the proxy or CDN adds.
   - ZAP "GET for POST": read the GET handler (a confirm page that writes nothing = noise).
   - Local-only crash: never as an attack on live, no payload replayed there. Only a plain request the owner OKs
     shows what the live front answers; else rate it on the local copy alone and say live is unchecked.
   - Protocol templates firing on an HTTP port: noise.
4. Report in the project's `docs/security/`: findings by severity, each with fix and test; "Scanner noise, checked"
   (each flag, why); Not covered. App fixes -> the session owning that feature; infra notes -> the server or
   platform owner. Fix nothing in others' files.
5. Record the run: one line in `docs/security/scan-runs.md` (create it if missing): date, target = local copy at
   its commit, tools and versions, findings pointer, lessons -> the stacks piece.
6. Lessons (trap -> fix, generic project, month): add to the piece's Lessons (stacks skill, contribute mode).
   Lessons from later runs go there too, never here.
