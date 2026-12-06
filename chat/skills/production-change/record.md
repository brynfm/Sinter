# The change record (production-change step 8)

Reader: the change manager and approvers; it decides approval. It answers what we are doing, what happens if it
goes wrong, and why that is acceptable. An approver who reads only the header and the Executive Summary knows what
changes, why and when; Risk and Impact lets them decide; every section below it is the evidence. Execution
detail lives in the runbook (format: runbook.md), named in the header.

## Shape

In this order, within these budgets; the whole record under 1000 words. A gap reads `_(pending)_`.

| # | Section | Contains | Budget |
|---|---|---|---|
| 1 | Header | title; drafted line; verdict line; sources; runbook link | 6 lines |
| 2 | Executive Summary | at most three sentences: what changes (system, action); why (the driver); when, and the service impact | 70 words |
| 3 | Description and Justification | what changes in detail; the driver (incident, advisory, vulnerability, milestone, capacity, end of support); material changes; known issues inherited at the target version | 200 words |
| 4 | Risk and Impact | Affected services and users; Impact during the change; Risk; Backout readiness; Change window; Approvals; Communication | 250 words |
| 5 | Summary and Services | the summary line; affected services or configuration items; category when the profile has one | 50 words |
| 6 | Schedule | start, end, computed fields as `_(computed by <ITSM>)_` | 4 lines |
| 7 | Classification | one line per field: the profile's, else change type, risk, impact (below) | one line each |
| 8 | Implementation Plan | stages, what each does to the service, elapsed time, then `Full steps: <runbook link>` | 80 words |
| 9 | Test Plan | where proven before production; what proves success; what triggers backout | 110 words |
| 10 | Backout Plan | the revert path in outline; abort-safe or not; how long; then `Full steps: <runbook link>` | 90 words |

The gate needs these headings exactly, in this order, the first right after the header: `## Executive Summary`,
`## Description and Justification`, `## Risk and Impact`, `## Summary and Services`, `## Schedule`, `## Classification`,
`## Implementation Plan`, `## Test Plan`, `## Backout Plan`. `## Outcome` (step 12) and any gate log come after the
approved body and are not budgeted. A draft still on an earlier heading gets a gate message naming its new one.

Header. No em-dash anywhere in the record (the gate counts it): an empty field reads `none`.

    # Patch vault cluster firmware to 4.2.1
    Drafted 2026-10-17 · Ticket: none · Status: draft
    **Verdict:** risk=Low · impact=Low · abort-safe=yes · window 2026-10-20 18:00→19:00 (out-of-hours)
    Sources: <doc ids or paths>; <vendor release notes>
    Runbook: 2026-10-20-patch-vault-cluster-firmware-runbook.md

The header names the runbook file; sections 8 and 10 link it as `[name](name)`, relative to the folder both files sit in.

Status: draft, submitted, approved, successful, backed out, failed or cancelled.

Executive Summary: three sentences, in this order, plain words an approver outside the team understands.

    Both vault cluster nodes move from firmware 4.1.9 to 4.2.1, one node at a time. The vendor advisory closes a
    certificate rotation defect that stops secret reads at renewal. The work runs on 2026-10-20 from 18:00 to 19:00,
    and users notice nothing because the peer node serves throughout.

Risk and Impact: seven labels, each a conclusion the approver can act on.

    **Affected services and users.** Two 100 G optical links between core01/02 and dist03/04, and the users behind
    dist03/04. Physical only; no switch configuration is written.
    **Impact during the change.** Po10 reaching forwarding flushes the MAC tables on dist03/04, flooding unicast
    on every VLAN including 602 (storage) until relearn. Sub-second, no packet loss.
    **Risk.** Low. Worst case: a link flaps during the patch and the flush repeats until it is unplugged.
    **Backout readiness.** Abort-safe: unplug the fibre; nothing to revert.
    **Change window.** Out-of-hours from 18:00, putting the MAC flush outside business hours.
    **Approvals.** Peer reviewer plus team lead, change board notified.
    **Communication.** Network owner and monitoring on-call before; both again at close.

## Built-in fields (no profile)

The common core of stock ITSM change forms: summary; description; justification; change type (Standard, Normal,
Emergency); risk (Low, Medium, High, from the risk evaluation); impact (Low, Medium, High); affected services or
configuration items; planned start; planned end; implementation plan; test plan (before and after implementation:
each test re-runnable, its pass criterion, who runs it, which failures trigger backout); backout plan (trigger, steps,
post-backout check; irreversible: say so and give the forward-recovery path); approvals. A profile's fields and values
override these; its computed fields read `_(computed by <ITSM>)_`.

Impact: Low = users notice nothing; Medium = reduced capability in the window; High = the service unavailable to some
users in the window. Change type with no ITSM to decide it: Standard only when the profile or the user names it a
pre-approved routine change; Emergency when it restores or prevents an active incident and cannot wait for normal
approval; else Normal.

## One fact, one home

The Executive Summary alone may name a fact another section owns, in one sentence without its reasoning. Every
other section is the only home of its material:

| Fact | Its one home |
|---|---|
| What physically changes, and why now | Description and Justification |
| Version-level behaviour changes, inherited defects | Description and Justification |
| The mechanism that reaches production | Risk and Impact, Impact during the change |
| Whether a failed attempt reverts cleanly | Risk and Impact, Backout readiness |
| Why the window sits where it does | Risk and Impact, Change window |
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

    **Impact during the change.** One real mechanism: when Po10 transitions to forwarding the CIST registers
    a topology change, and dist03/04 flush their MAC tables, briefly flooding unicast until relearn. Frames still
    deliver. No MST instance mapping exists on either pair, so every VLAN sits in MST0 and the flush covers all of
    them, including 602, which fronts the storage array. Sub-second and lossless, but not zero.

becomes

    **Impact during the change.** Po10 reaching forwarding flushes the MAC tables on dist03/04, flooding
    unicast on every VLAN including 602 (storage) until relearn. Sub-second, no packet loss.

An argued counterfactual becomes the decision:

    **Change window.** Out-of-hours, from 18:00. The evaluation above would have supported an in-hours window. It was
    moved anyway: doing so removes the working-hours question from the approval, and takes the MAC flush outside
    business hours at no cost beyond the evening.

becomes

    **Change window.** Out-of-hours from 18:00, putting the MAC flush outside business hours.

## The gate

`scripts/check_record.py` (step 9) checks what a regex can: the word budgets, the sections and their order, the Executive
Summary first and at most three sentences, the verdict line, the em-dash rate (0.4 per 100 words), labelled
paragraphs over two sentences, a four-word phrase restated in three or more sections, more than one "X, not Y"; it
warns on an argued counterfactual. Given the runbook, it checks that every step running a script says what the
script does (runbook.md).
