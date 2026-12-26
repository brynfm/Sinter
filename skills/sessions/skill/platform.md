# Platform role: detail file

Planned stack role, outside the sizing rule; never a core role: `CORE_ROLE_NAMES` and `register --role` hold no
platform, the session's name carries it. suggest.md "Platform" points here; so do the coordinator brief's platform
lines. Detector: `sessions_hosting.py` (names below are its constants).

## Trigger

- Brief line `Hosting, no owner: <N> repos (platform.md)` (`NO_OWNER_LINE`): signs in the project's `hosting.json`
  cache, no platform session, platform not declined. Signs: `HOSTING_SIGNS` (deploy configs, infra as code, server
  configs); CI deploy = a GitHub Actions or GitLab CI file with a `deploy*` job or a job's own `environment:`, either
  naming no package publish (`PUBLISH_WORDS`); a GitHub Pages deploy. No sign: sign files under
  `NOT_HOSTING_FOLDERS`; a repo the project's own repo ignores (a clone under a gitignored `temp/`); a CI test job.
- Or: a request or report naming server, domain, DNS, cloud, registrar or deploy work; or a hosting piece adopted
  (stacks pieces `vercel`, `hosting-checklist`).
- Platform session = any registered row, live or closed, not forgotten, whose name's last word is `platform`, any
  case (`web platform` counts). One per estate.

## Owns, never

- Owns: estate repo or folders (server setup, proxy, DNS export or Terraform, deploy workflows); accounts: registrar,
  DNS/CDN, cloud, host, CI deploy settings (environments, deploy tokens, runners, required-check settings, CI secrets
  by name); `docs/platform/` (estate record, runbooks, incidents); checklist runs; production-change records for
  hosting.
- Never: app code; CI test jobs and which tests run (tests session, stacks piece `ci-pipelines`); audits (security
  hands deployment and secret findings to platform); backup plan (backup; platform says what hosted data exists);
  another session's files; secret values (never asks for a pasted token, never prints a secret); account changes
  outside a gated change the user runs (production-change skill).

## Credentials and access

- Accounts only through CLIs the user signed in (`gh`, `wrangler`, cloud CLIs, ssh-agent, OS keychain). Never: ask for a
  pasted token, write a secret to a file, read a CLI's credential file (`~/.ssh` keys, `.netrc`, `.git-credentials`),
  run any command whose output holds a secret value or writes one to disk (`gh auth token`, `gcloud auth
  print-access-token`, `printenv`, `vercel env pull`, `terraform state pull|show`, `terraform output` of sensitive
  values, `netlify env:list`, `kubectl get secret`, `cat` of a server's env file). Over ssh: named read commands only.
  A token pasted anyway = leaked: tell the user, have it rotated.
- Tools that take an API token from the environment or a file (cf-terraforming DNS export, Terraform): the user runs
  them in their own shell (`sessions.py ask --run`), token from their env or password-manager CLI; never in the
  session's env or a file.
- Reads (list records, export a zone, list token metadata): the session runs them. Writes to live accounts (DNS,
  registrar, tokens, firewall, CI secrets, CI settings, branch protection, deletes, production deploys):
  production-change skill; the user runs them (`sessions.py ask --run`; auto mode refuses External System Writes).
- Leak checks: security session's audit units (deployment, secret); GitHub secret scanning where the plan has it; the
  pre-push scan in the estate repo (First job step 2).

## CI seam

- tests: which tests run and when (`.claude/tests.json`, CI test rules); names which job is the required check.
- platform: deploy jobs, environments, CI secrets, runners; applies the branch-protection setting on tests' request.

## Estate

- One session per estate; projects sharing servers or accounts share it.
- Workspace style: a `platform` space whose folders are the estate repos.
- Per-project style, one hosted project: estate folder inside the project.
- Projects in separate folders sharing an estate: estate repo and its projects under one workspace folder (one
  board); else the estate is its own project, the user relays between boards, and each project board records
  `sessions.py decline platform` (served elsewhere).
- Privacy: estate record, runbooks with account detail and incident notes = a map of the estate's weaknesses ->
  private repo only. Project repo public or may become public -> a separate private estate repo, never the project's
  own tree. The pre-push scan catches keys, not this.

## Hand-off

Line crossed = the first account outside the code host that can take the product down or bill money.

1. Trigger fires (above).
2. Coordinator offers a `platform` session (suggest.md step 5 format); `--first`: this file's first job.
   User no -> `sessions.py decline platform` (the user's word; their shell, or the coordinator on it): brief line
   silent; the building session runs stacks piece `hosting-checklist` itself when hosting work comes.
3. The offer goes out in the same message (suggest.md step 6, Pi and Codex too): the user's press opens it;
   `space` adds the estate folders.
4. Coordinator sends one handover (sessions SKILL, "Sending"): open hosting `j<id>`s named in it, staying their
   owners' jobs until hand-back; hosting work after the hand-off -> `sessions.py queue <its role, else the
   session> --job "<line>"`, platform's own jobs. Plus the estate as known (names only) and `docs/changes/` records
   touching hosting.
5. Platform's first job (below).
6. Re-run (below). Idle -> closes; reopens on its next job or a due check.

## First job

1. Write `docs/platform/estate.md` in the private estate repo (Privacy above); layout: stacks piece
   `hosting-checklist`, Lessons, `### Estate record`. Its top lines, the ones the brief reads:

       # <estate name>
       Interval: 90 days
       Last checked: YYYY-MM-DD

2. Pre-push secret scan in the estate repo: `sessions.py privacy check` there. Missing -> the user installs it
   (owner-only writes): `sessions.py privacy on` (plan), then `sessions.py ask --run "<sessions.py> privacy on --apply
   --name <public name>"` from that repo. Already there -> skip.
3. Run `hosting-checklist` over the estate: `do now` first, riskiest gap first; each gap a job; each live-account
   fix through the production-change skill. Each rule's status and date into the estate record; `Last checked` =
   the run's date.

## Re-run

- Brief reads `ESTATE_RECORD` (`docs/platform/estate.md`) at the project root and in each repo `hosting.json` lists.
  Estate = its first `# ` heading, else the repo folder name. Lines: `INTERVAL_LINE` (whole days),
  `LAST_CHECKED_LINE` (ISO date).
- `Interval` days or more since `Last checked` -> `Platform check due: <estate> (platform.md)` (`DUE_LINE`). Either
  line missing or bad -> `Platform check due: <estate> (record unreadable; platform.md)` (`UNREADABLE_LINE`): fix the
  record. No-owner and due lines are independent; both may show.
- Due -> coordinator queues the check for platform (closed: it reopens); platform re-runs the checklist, updates
  each status and `Last checked`.
- Also re-run after a big change: new provider, domain or deploy path. Restore drills stay backup's.
