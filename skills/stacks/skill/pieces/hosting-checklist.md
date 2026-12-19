---
name: hosting-checklist
kind: piece
realm: any
status: suggested
proven_by:
description: Small-scale hosting checklist: shipping, config as files, accounts and access, running it; each rule marked do now, later or not at our size.
---

## Pick it when

- A project gets its first server, domain or deploy job.
- The platform session (with none, the project's own session) runs it at setup and after each big change: a new
  provider, a new domain, a new deploy path. Riskiest gap first.
- Size it fits: one person or a small team, a few servers or a PaaS, a domain or two, GitHub CI, a Cloudflare-class
  CDN and DNS.
- It points to, never repeats: the production-change skill (a change to a live system: runbook, rollback), the backup
  skill (backups proven by a restore), the security-audit skill (deployments and secrets as audit units), the
  ci-pipelines and vercel pieces.

## Pros

- Covers what a small estate loses most often: a locked-out account, a hijacked or lapsed domain, a surprise bill, a
  bad deploy with no way back.
- Each rule says when it pays (`do now`, `later`, `not at our size`), so the first pass stays short.
- Each rule names where to check it, so a session verifies the account instead of trusting the list.

## Cons

- No project has run it yet; vendor facts are dated 2026-11 and drift.
- Some rules need a paid plan: protected branches and rulesets on a private repo, secret scanning on a private repo
  (GitHub's plan pages say which; checked 2026-11, re-check before relying on it).
- A list to run, not automation: nothing alerts when a rule stops holding. The estate record's `Interval` and
  `Last checked` (Lessons) set the re-run; a session board with the hosting detector shows it due.

## Lessons

No project has run it yet. The checklist, each rule one line: when, the rule, why, where to check.

### Shipping

- `do now` Two environments, production and one to break (preview or staging): nothing reaches production untried.
  Check: the host's environments or preview docs (vercel piece: a preview per branch).
- `do now` Main branch protected: no force push, no deletion, the CI check required before merge: one bad push is
  the commonest self-made outage. A free private repo has no enforcement: CI on every pull request and a rule
  never to push to main, or a paid plan. Check: GitHub "About protected branches", or "About rulesets".
- `do now` Versions pinned: lockfile committed; third-party Actions pinned to a full commit SHA, not a tag: a tag can
  be moved to someone else's code that runs with the pipeline's secrets. Check: GitHub "Security hardening for
  GitHub Actions".
- `do now` Rollback written before the first deploy and tried once: the step back to the last good version, and how
  long it takes; one first tried in an outage often fails. Check: production-change skill; the host's rollback docs.
- `later` Deploys from CI only, never a laptop, once a second person deploys: a laptop deploy has untracked inputs.
  Check: ci-pipelines piece.
- `later` Signed commits required on main once a second person commits or CI deploys from main: an unsigned
  commit's author is only a claimed name. Check: GitHub "About commit signature verification".
- `not at our size` Canary, blue-green or progressive rollout, merge queues: a preview plus a fast rollback covers a
  few servers.

### Config as files

- `do now` Host and build settings in the repo (the host's config file, CI workflows, server setup scripts), not
  only in a dashboard: the estate rebuilds from the repo. Check: the host's config-file docs.
- `do now` DNS records exported into the repo and re-exported after each change: a deleted record with no copy is
  rebuilt from memory. Check: Cloudflare "Import Cloudflare resources" (cf-terraforming generates the files).
- `later` Cloud, CDN and DNS changed only through Terraform or the provider's config files, by a reviewed commit,
  once changes come monthly or two people make them: a dashboard keeps no review and drifts. Terraform state never
  committed (it holds secrets in plain text): a remote backend, else gitignored. Check: Cloudflare "Terraform"
  docs; Terraform "Sensitive data in state".
- `not at our size` Drift-detection jobs, policy as code, GitOps controllers.

### Accounts and access

- `do now` Two-factor on every account that can change the estate (GitHub, registrar, DNS and CDN, cloud, host, and
  the mailbox that receives their resets), two factors each, recovery codes in a password manager or offline: one
  stolen password opens the estate, a lost phone without codes locks it. Check: GitHub "Configuring two-factor
  authentication recovery methods"; Cloudflare "Two-factor authentication".
- `do now` The mailbox that recovers the accounts lives off the estate's own domain: a lapsed or hijacked domain
  would take the way back with it. Check: each account's email settings.
- `do now` Registrar transfer lock on, auto-renew on, contact email current: the lock blocks an unauthorised
  transfer; an unrenewed domain lapses after its grace and redemption periods, then can be bought by anyone. Check: ICANN "Locked" registrant page; the registrar's domain page.
- `do now` DNSSEC on (one step when the registrar is Cloudflare; another registrar takes the DS record by hand);
  before moving nameservers, remove the DS record and wait out its TTL first: in the wrong order resolvers fail the
  domain. Check: Cloudflare "DNSSEC".
- `do now` Provider tokens least-privilege: a Cloudflare API token per job, one zone and the permission it needs,
  avoid the Global API Key; GitHub fine-grained tokens scoped to named repos, with an expiry: a leaked token does
  only what it can. Check: Cloudflare "Create API token"; GitHub "Managing your personal access tokens".
- `do now` CI token read-only by default, raised per job: a compromised step gets less. Check: GitHub "Security
  hardening for GitHub Actions".
- `do now` Secrets only in the host's or CI's secret store, never in the repo; secret scanning and push protection on
  where the plan has them (public repos free): a committed key leaks with every clone and stays in history. Check:
  GitHub "About secret scanning"; security-audit skill.
- `later` One account per person, no shared logins, once a second person joins: removing one person then needs no
  rotation of everything. Check: each account's members or team page.
- `not at our size` Registry lock: an out-of-band lock at the registry, a few top-level domains only, through a
  participating registrar for a fee; revisit when a hijack would stop income. Check: Verisign "Registry Lock".
- `not at our size` Single sign-on through an identity provider; a self-run secrets vault.

### Running it

- `do now` An uptime check from outside on each public address, alerting a phone, with domain and certificate
  expiry watched too: learn of an outage from the check, not a customer. Check: a hosted uptime monitor or the CDN's
  health checks (no product proven here; pick one with phone alerts and expiry checks).
- `do now` A budget alert on every account billed by use, below a figure that would hurt: an alert only notifies (a hard cap
  needs the provider's budget actions, set up on purpose), and can arrive late. Check: AWS "Managing your costs with AWS Budgets"; Google Cloud "Create, edit, or delete
  budgets and budget alerts"; vercel piece (usage bill).
- `do now` Backups proven by a restore, data on a managed platform also copied off it: backup skill; vercel piece
  (removing an integration deleted its data).
- `do now` A runbook per system (deploy, roll back, restore, rotate a secret, renew the domain): production-change
  skill for each change to a live system. Where: Estate record below.
- `do now` An incident note after every outage: what, when, cause, fix, what stops it again; the next one starts from
  it. Check: the incidents folder (Estate record below) holds one per outage.
- `later` Restore drills on a rhythm, quarterly or after a big change: backup skill, its record's `Interval` and
  dates; drills stay with whoever owns the backup plan.
- `later` Logs and errors kept past the host's default retention, once an outage needs older evidence. Check: the
  host's log docs.
- `do now` Servers patched and closed: automatic security updates, SSH by key only (no password, no root login), a
  firewall allowing only the ports in use: an unpatched open server is found by scanners within days. Check: the OS
  vendor's automatic-updates and SSH hardening docs; the cloud's firewall or security-group docs.
- `do now` Own servers only (not a managed platform): disk-space and memory alerts, log rotation: a full disk stops
  the app and its logs with no warning. Check: the cloud's monitoring docs; logrotate and journald docs.
- `later` A patch rhythm for what automatic updates skip (kernel reboots, runtime and database versions), monthly:
  old versions lose security fixes. Check: each runtime's end-of-life page.
- `not at our size` On-call rotation, service-level objectives with error budgets, a public status page.

### Estate record

Private repo only: the record, runbooks with account detail and incident notes map the estate's weak points. A
project whose repo is or may become public keeps them in a separate private estate repo, never in its own tree.

- `<estate repo>/docs/platform/estate.md`: first line `# <estate name>`, then `Interval: <N> days` (whole days;
  about a quarter suits a small estate) and `Last checked: YYYY-MM-DD`. Past the interval, or after a big change,
  run this checklist again.
- Servers; domains (registrar, renewal date, transfer lock, DNSSEC); accounts (provider, two-factor on, recovery
  codes' location by name); tokens (scope, expiry, secret-store item name); secrets (store and name, never the
  value).
- Per rule above: status (`ok`, `gap`, `n/a`), date checked.
- Runbooks: `docs/platform/runbooks/<system>.md`, in the production-change skill's runbook format. Incidents:
  `docs/platform/incidents/<date>-<slug>.md`.

## Proven by

None yet: suggested. Written 2026-11 from vendor docs (GitHub, Cloudflare, ICANN, AWS, Google Cloud, Verisign),
unverified by use. Record the first project whose platform session runs it.

## Instead

- A managed platform (vercel piece) removes whole groups: no server to patch, previews and rollback built in; Config
  as files and Running it shrink to its config file, a budget alert and an uptime check.
- A real ops team: its own standards and tooling replace this list.
