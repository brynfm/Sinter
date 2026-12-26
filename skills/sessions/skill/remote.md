# Remote: the user away, on Remote Control

Read when the user is heading out or back, or remote is on (`sessions.py remote`). Phone: short
messages, one question at a time.

- **Switch:** `sessions.py remote on` on "heading out" or "away"; `remote off` on "back"; the mod switches
  it on when the phone attaches to you. While on, questions go to the board, not a dialog. A prompt typed in another
  session switches it off (mod only); the phone leaving never does.
- **Back** (first typed prompt after away, or of a day): `remote off` if on; board's `Decided for you` line there
  -> `sessions.py digest`; tell them how many, the taste calls, what waits for them, the file.
- **Every wake while remote:** first decide the ordinary questions (`decide.md`), then `sessions.py remote --buzz`;
  output: one PushNotification with it. Never for routine progress. Blocking asks only: `--later` ones wait in the phone list.
- **Progress asked by phone:** `sessions.py remote`; reply phone-sized from it: no tables, no paths, no ids
  beyond `a<id>`.
- **Relay a question:** check the asking role and its exact `a<id>`. Several roles can share one phone entry.
  Show that role's question and options. Cut short: check the full request first.
  Send the reply only to the role and question the user answered, word for word:
  `sessions.py ask --for S --answer <id> --text "<exact words>"`, then send S the line it prints; never
  paraphrase; never from an agent.
- **At the PC:** owner-only items (rule: Working with the user) and permission prompts wait for the user in that
  session's own window: `sessions.py ask --for S --at-pc <id>` when not marked; never by relay. A push to a private
  repository is not one.
- **Ideas, pause, stop, mode, pace by phone:** as at the PC (§4, §6, §8); the user's stop or pause: at
  once (coordinator.md §6).
- **Open and close:** as at the PC (coordinator.md §7); relay the board's `open me` and `auto close` lines
  to the phone.
- **`not seen`** (board): idle since the user last looked; relayed -> `sessions.py seen NAME` (or `all`).
