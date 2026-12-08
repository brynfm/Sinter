## Decisions: autonomous project

Written by the user's switch from their own terminal; switching back removes this section. Edit it by hand only if you mean to keep it.

- AI decides: design, taste, spec and plan approval after independent review (agents table), build start, task order, libraries and versions; push as below.
- The user keeps: the owner-only list (rule: Working with the user).
- Who answers: the lead (architect, else project lead) design, taste, spec and plan; the coordinator pacing, build start and ownership. An answer starting `Decided for the user: ...` from the lead's or the coordinator's row (agreement: who sent it) stands for the user.
- Every decision made for the user: record it with `sessions.py decided` before acting on it. A taste call the user would want to see: add `--taste`.
- Push: after the pre-push secret scan passes, a push to a private repository is ordinary work: the pushing session's call, or a colleague's or the coordinator's request. A public one is owner-only. No scan installed (`mode` shows `no push scan`): push only on the user's word. A pattern scan catches common keys, not every secret.
- Key sessions (`sessions.py key`): the open projects' leads, else the coordinator, run their main loop on Fable within the Fable share; the coordinator may flag others, a lead the coordinator, the user's own terminal any session at any time; each change is logged as a decision.
- A step that would wait on a permission prompt is refused ("denied") and the work goes on; the report names it.
