# The change record (production-change step 8)

Reader: the change manager and approvers; it decides approval. It answers what we are doing, what happens if it
goes wrong, and why that is acceptable. An approver who reads only the header and STAC can decide; every section
below STAC is the evidence. Execution detail lives in the runbook (format: runbook.md), named in the header.

## Shape

In this order, within these budgets; the whole record under 950 words. A gap reads `_(pending)_`.

| # | Section | Contains | Budget |
|---|---|---|---|
| 1 | Header | title; drafted line; verdict line; sources; runbook link | 6 lines |
| 2 | STAC | Scope, Technical impact, Approvals, Communication, Contingency | 120 words |
| 3 | Identity | related services, category, summary | 50 words |
| 4 | Description / Justification | what changes; the driver (incident, advisory, vulnerability, milestone, capacity, end of support) | 110 words |
| 5 | Schedule | start, end, computed fields as `_(computed by <ITSM>)_` | 4 lines |
| 6 | Classification | one line per field: the profile's, else built-in | one line each |
| 7 | Risk Evaluation | Worst case, Abort-safe, Blast radius, Working hours | 200 words |
| 8 | What Changes | material changes; known issues inherited at the target version | 120 words, 6 bullets |
| 9 | Implementation Shape | stages, what each does to the service, elapsed time, then `Full steps: <runbook link>` | 80 words |
| 10 | Validation | where proven before production; what proves success; what triggers backout | 110 words |
| 11 | Backout | the revert path in outline; abort-safe or not; how long; then `Full steps: <runbook link>` | 90 words |

The gate needs these headings exactly: `## STAC`, `## Identity`, `## Description / Justification`, `## Schedule`,
`## Classification`, `## Risk Evaluation`, `## What Changes`, `## Implementation Shape`, `## Validation`,
`## Backout`. `## Outcome` (step 12) and any gate log come after the approved body and are not budgeted.

Header. No em-dash anywhere in the record (the gate counts it): an empty field reads `none`.

    # Patch vault cluster firmware to 4.2.1
    Drafted 2026-10-17 · Ticket: none · Status: draft
    **Verdict:** risk=Low · impact=transparent · abort-safe=yes · window 2026-10-20 18:00→19:00 (out-of-hours)
    Sources: <doc ids or paths>; <vendor release notes>
    Runbook: 2026-10-20-patch-vault-cluster-firmware-runbook.md

The header names the runbook file; sections 9 and 11 link it as `[name](name)`, relative to the folder both files sit in.

Status: draft, submitted, approved, successful, backed out, failed or cancelled.

STAC: five labels, each a conclusion the approver can act on.

    **Scope.** Two 100 G optical links between core01/02 and dist03/04. Physical only; no switch configuration is written.
    **Technical impact.** A MAC-table flush on dist03/04, sub-second and lossless. Nothing on the new side carries traffic yet.
    **Approvals.** Peer reviewer plus team lead, change board notified.
    **Communication.** Network owner and monitoring on-call before; both again at close.
    **Contingency.** Unplug the fibre; nothing to revert.

## Built-in fields (no profile)

Related services; category (free text); summary; description and justification; start; end; environment (free
text); internet-facing (yes or no: reachable from the public internet); reason (enhancement, incident, maintenance,
project, other); risk (Low, Medium, High, from the risk evaluation); impact (transparent, degradation, outage);
implementation; pre-implementation testing; post-implementation testing (each test re-runnable, its pass criterion,
who runs it, which failures trigger backout); backout (trigger, steps, post-backout check; irreversible: say so and
give the forward-recovery path).

## One fact, one home

STAC alone may name a fact another section owns, in one sentence without its reasoning. Every other section is the
only home of its material:

| Fact | Its one home |
|---|---|
| What physically changes, and why now | Description / Justification |
| The mechanism that reaches production | Risk Evaluation, Blast radius |
| Whether a failed attempt reverts cleanly | Risk Evaluation, Abort-safe |
| Why the window sits where it does | Risk Evaluation, Working hours |
| Version-level behaviour changes, inherited defects | What Changes |
| What the operator types, and in what order | Runbook |
| The revert steps themselves | Runbook |

A section that needs a command, a config block or a table of more than six rows is telling you that content belongs
in the runbook.

## Voice

The reader assumes you did the analysis and wants the findings. Each labelled item: the label, then at most two
sentences; numbers, interface names, versions and doc ids do the persuading. Where an em-dash would go, use a full
stop, a comma or parentheses. Write what is true and stop: no "X, not Y". Record the decision taken, never what it
could have been.

A labelled essay becomes label plus finding:

    **Blast radius.** One real mechanism: when Po10 transitions to forwarding the CIST registers a topology change,
    and dist03/04 flush their MAC tables, briefly flooding unicast until relearn. Frames still deliver. No MST
    instance mapping exists on either pair, so every VLAN sits in MST0 and the flush covers all of them, including
    602, which fronts the storage array. Sub-second and lossless, but not zero.

becomes

    **Blast radius.** Po10 reaching forwarding flushes the MAC tables on dist03/04, flooding unicast on every VLAN
    including 602 (storage) until relearn. Sub-second, no packet loss.

An argued counterfactual becomes the decision:

    **Working hours.** Out-of-hours, from 18:00. The evaluation above would have supported an in-hours window. It was
    moved anyway: doing so removes the working-hours question from the approval, and takes the MAC flush outside
    business hours at no cost beyond the evening.

becomes

    **Working hours.** Out-of-hours from 18:00, putting the MAC flush outside business hours.

## The gate

`scripts/check_record.py` (step 9) checks what a regex can: the word budgets, the sections and their order, the
verdict line, the em-dash rate (0.4 per 100 words), labelled paragraphs over two sentences, a four-word phrase
restated in three or more sections, more than one "X, not Y"; it warns on an argued counterfactual.
