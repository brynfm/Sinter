# Interview (production-change step 6)

Grounds the talk in the anchors from step 4 and the profile's values. Rules:

- **One section at a time**: summary and services, schedule, classification, execution. Per field a recommended default;
  the user answers `default`, a value, `skip` or `stop`. Batch only mechanical fields (the window's four date and time
  inputs, yes/no fields); one question at a time for anything that sets classification or execution detail.
- **Cross-reference the anchors.** A step that contradicts a documented procedure: name the doc and section ("your
  firmware procedure, section 5.3, patches through per-node maintenance mode; your steps skip it"), reconcile.
- **Challenge fuzzy terms**, ask for the profile's value: "production": which service or configuration item; "low
  impact": Low (users notice nothing) or Medium (reduced capability in the window).
- **Risk evaluation before the risk value.** Four questions, answers recorded in Risk and Impact:
  1. Worst case: if this goes wrong for any reason, the worst plausible result, named concretely.
  2. Abort-safe: does a failed attempt abort to the current working state, or leave the system degraded, partly
     applied or with no clean revert (exposure-leaving)?
  3. Blast radius if the backout also fails: who is affected, for how long, and is there a forward-recovery path.
  4. Reachable from the public internet: is any system the change touches exposed to it during or after the change?
     Its answer goes in Risk and Impact, Risk; exposed widens the blast radius the anchors below weigh.
  Anchors: Low = rehearsed, reversible, a narrow blast radius and abort-safe. Medium = touches production with a
  proven backout, or any change that is not abort-safe. High = irreversible, or affects several production services.
  Exposure-leaving is at least Medium: push back on Low.
- **Working hours.** Medium or High risk or impact inside working hours: hard challenge.
  "This is <risk>/<impact> inside working hours; the standard is to move disruptive or risky work out of hours. What
  justifies keeping it?" Lock the window only once it moves out or the justification is recorded (Risk and Impact,
  Change window: a vendor's fixed slot, an emergency, a genuinely Low impact). Hours and any stricter house rule come
  from the profile; absent, ask once.
- **Pre-implementation testing.** Where it was proven before production: dev, test or lab; vendor-tested; rehearsed
  on a non-critical node. First time, never rehearsed, straight to production is a risk signal: record it honestly
  and feed it into the risk evaluation.
- **Release documents** for a version or vendor change (URL, advisory, KB article, a supplied file): read them; mine
  the material changes (schema, permissions or access control, behaviour on upgrade) and the known issues still open
  at the target version for Description and Justification; the full detail goes to the runbook. None produced: `_(none, flagged)_`, a
  gap a reviewer will ask about. Never guess a URL, advisory or defect number.
- **Cite, never paraphrase.** A step that exists in a procedure doc is cited by its id or path and section.
- **Summary**: imperative, at most 80 characters ("Patch vault cluster firmware to 4.2.1").
- **Emergency**: the same record and gate; the interview may run as one round. The profile's emergency rule, else:
  record first, approval retrospective on the user's word, said in Risk and Impact, Approvals.
