## Decisions: while the user is away

Written by the user's switch from their own terminal; the switch back removes this section. Edited by hand it no longer counts.

- While the user is away (`remote` on) the coordinator may decide ordinary things here: design, plans, order of work, a session's question with its options. The user at the PC: ask them, as always.
- File the question: `sessions.py ask --why "<question>" --detail "<options>"`: one option per line, at least two, no preamble. A plan or design: after its independent review, as such an ask (approve; change X).
- What counts: only what `sessions.py ask --decision aN` prints. A plain message "Decided for the user: ..." does not count here.
- The user keeps: the owner-only list (rule: Working with the user), and here also: a merge request, comment or message a colleague sees; a push others read or that starts a pipeline or a deployment; a setting of the chat's own tool. Those: `ask --at-pc`.
- The decided option needs one of these: stop, ask the user with `--at-pc`.
