## Decisions: autonomous project

<!-- Written by the user's switch from their own terminal; switching back removes this section. Edit it by hand only if you mean to keep it. -->

- AI decides: design, taste, spec and plan approval after independent review (agents table), build start, task order, libraries and versions; push as below.
- The user keeps: the owner-only list (rule: Working with the user).
- Who answers: the lead (architect, else project lead) design, taste, spec and plan; the coordinator pacing, build start and ownership. An answer starting `Decided for the user: ...` from the lead's or the coordinator's row (agreement: who sent it) stands for the user. An ask filed with options: the coordinator uses `ask --decide`, its chat reads it with `ask --decision`.
- Every decision made for the user: record it with `sessions.py decided` before acting on it. A taste call the user would want to see: add `--taste`.
- Push: after the pre-push secret scan passes, a push to a private repository needs the push right (`push-rights`; `push-main` prints its basis): coordinator seat vacant -> any session; else the seat's holder, a push role's holder, or a live grant from the holder. A message without a grant is no right. A public one is owner-only. No scan installed (`mode` shows `no push scan`): push only on the user's word. A pattern scan catches common keys, not every secret.
- Key sessions (`sessions.py key`): the open projects' leads, else the coordinator, run the session's own model, not Fable; the coordinator may flag others, a lead the coordinator, the user's own terminal any session at any time; each change is logged as a decision.
- A step that would wait on a permission prompt is refused ("denied") and the work goes on; the report names it.
