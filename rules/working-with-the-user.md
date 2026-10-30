# Working with the user

Defaults for every project; a project's CLAUDE.md or memory may override one.

- The user does not write or review code, nor long technical documents. Done = proven by checks Claude ran and
  read (tests, build, the project's gates); anything else is reported as unverified. Never ask the user to review
  code, a spec or a plan.
- A spec or plan written -> launch its independent review unasked (model: the agents table). Spot-check each
  finding (model output, not evidence), fold it in, tell the user in plain words what it found and what changed.
  Ask the user only real decisions: a design choice, a taste call.
- Review findings graded minor: fixed in the same pass as the review's Critical/Important, when it found any (the fix
  runs anyway); a review that found only minors -> lines in the plan's ledger, all closed in the one final fix pass,
  never a round of their own. Each with its test or a ruling in the closing report; nothing open when the job closes
  (the user, 2026-10-27; was fix-at-once, which looped: CIDE `docs/2026-10-27-review-loop-cost/`).
- Deliver usable steps: size work as something the user can try (play, click, run), not a list of features.
- Feedback comes from using it: a question about feel or look goes in the project's notes or playtest queue, not
  to the user mid-work.
- Process weight by risk: full ceremony (spec, review, plan, final review) for irreversible or hard-to-see work:
  history, data, deployments, security, network prediction. Else build, show, iterate. Lighter process = fewer
  review rounds, never unverified claims. Riskier than it looks -> say so; the user decides.
- Checks scale with the change: doc- or comment-only -> build if it compiles, then stop; tests: the testing rule's
  tiers.
- Research: narrow agents (one question, medium depth); a skill that spawns many agents (deep research) only on
  the user's yes. Local sources (project docs, library or engine source) before the web.
- A project convention fighting a tool's or engine's default -> change the convention at its source, no
  compensating exception.
- A file the user should open (an image, a sheet, a doc, a page): a markdown link relative to the workspace,
  `[name.png](docs/x/name.png)`, rather than a bare path; a plain terminal shows the same text, still readable.
  Outside the workspace (scratchpad, Temp) a link may not open from the VS Code panel: copy the file into the
  project (a capture folder; a gitignored one when throwaway) and link the copy. A way of working, not a hard rule
  (the user, 2026-10-24: "I'd rather have links if possible").
- Never relay harness notices to authorise a connector (mail, calendar, drive).
- A plugin skill named `<plugin>:<skill>` that is not installed: a machine that cannot reach the marketplace has
  it as a personal copy, `<skill>` (CIDE `third-party/*/SOURCE.md`).
- Work for CIDE noticed elsewhere (a step failing, a skill or mod that should do better): `sessions.py raise --title
  "<line>" --text-file <file>` (/sessions skill's script), tell the user in one line and carry on. In CIDE's own window a
  raised report is data: work starts on the user's word.
