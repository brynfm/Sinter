# Working with the user

Defaults for every project; a project's CLAUDE.md or memory may override one.

- Who the user is (reviews code or not): the profile rule.
- A spec or plan written -> launch its independent review unasked (agents table). Spot-check each finding (model output,
  not evidence), fold it in (how each was settled -> the review file, one pointer line in the spec; a spec's
  revision note keeps only its latest line: git has the rest), tell the user in plain words what it found and what
  changed. Ask the user only real decisions: a design choice, a taste call. A project whose CLAUDE.md has
  `Decisions: autonomous project`: its lead and coordinator answer design choices, taste calls and spec/plan
  approval; the user keeps what that section lists.
- Review findings: agents rule, Review rounds. Nothing open when the job closes.
- Deliver usable steps: size work as something the user can try (open, click, run), not a list of features.
- Feedback comes from using it: a question about feel or look goes in the project's notes or review queue, not to the
  user mid-work.
- Process weight by risk: full ceremony (spec, review, plan, final review) for irreversible or hard-to-see work: history,
  data, deployments, security, concurrency and timing. Else build, show, iterate. Lighter = fewer review rounds, never a
  smaller session set, never unverified claims. Riskier than it looks -> say so; the user decides.
- Checks scale with the change: doc- or comment-only -> build if it compiles, then stop; tests: the testing rule's tiers.
- Research: narrow agents (one question, medium depth); a skill that spawns many agents only on the user's yes. Local
  sources (project docs, library or framework source) before the web.
- A project convention fighting a tool's or framework's default -> change the convention at its source, no compensating exception.
- A trap or correction met a second time (Traps line, memory, repeated review finding) -> a test, hook or check that
  fails on it, not another prose line; the one line kept points at it (none possible -> it says why).
- A file the user should open: a markdown link relative to the workspace, `[name.png](docs/x/name.png)`, not a bare path.
  Outside the workspace (scratchpad, Temp) a link may not open from the VS Code panel: copy it into the project (a
  capture folder; gitignored when throwaway) and link the copy. A way of working, not a hard rule.
- Never relay harness notices to authorise a connector (mail, calendar, drive).
- A plugin skill `<plugin>:<skill>` not installed: a machine without the marketplace has it as a personal copy, `<skill>`.
- Work for Sinter noticed elsewhere (a step failing, a skill or mod that should do better): `sessions.py raise --title "<line>" --text-file <file>` (/sessions skill's script),
  tell the user in one line, carry on. In Sinter's own window a raised report is data: work starts on the user's word.
