# Remote: the user away, on Remote Control

Read when the user is heading out, or remote is on (`sessions.py remote`). The user holds a phone: short
messages, one question at a time.

- **Switch:** `sessions.py remote on` on "heading out" or "away"; `remote off` on "back"; the coordinator mod switches
  it on when the phone attaches to the coordinator. While on, question dialogs are refused: their
  questions go to the board. It goes off when the user is back: a prompt typed in another session (mod only);
  never on the phone leaving.
- **Every wake while remote:** `sessions.py remote --buzz`; output not empty: one PushNotification with it. Never for
  routine progress. Blocking asks only: `--later` ones wait in the phone list under When you can.
- **Progress asked by phone:** `sessions.py remote`; reply phone-sized from it: no tables, no paths, no ids
  beyond `a<id>`.
- **Relay a question:** check the asking role and its exact `a<id>`. Several roles can share one phone entry.
  Show that role's question and options. If the text is cut short, check the full request before asking.
  Send the reply only to the role and question the user answered, word for word:
  `sessions.py ask --for S --answer <id> --text "<exact words>"`, then send S the line it prints; never
  paraphrase; never from an agent (the mod's guard catches only a slip).
- **At the PC:** owner-only items (rule: Working with the user) and permission prompts wait for the user in that
  session's own window: `sessions.py ask --for S --at-pc <id>` when not marked; never by relay. A push to a private
  repository is not one.
- **Ideas, pause, stop, mode, pace by phone:** same commands as at the PC (§4, §6, §8); the user's stop or pause: at
  once (coordinator.md §6).
- **Open and close:** the same as at the PC (coordinator.md §7); relay the board's `open me` and `auto close` lines
  to the phone.
- **`not seen`** (board): idle since the user last looked; relayed -> `sessions.py seen NAME` (or `all`).
