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
- **Relay a question:** show the user the question and its detail. Their reply goes word for word:
  `sessions.py ask --for S --answer <id> --text "<exact words>"`, then send S the line it prints. Never answer for the
  user; never paraphrase; never from an agent (the mod's guard catches only a slip).
- **At the PC:** an ask marked at-PC and a permission prompt wait for the user's return. A question that needs the PC
  but was not marked: `sessions.py ask --for S --at-pc <id>`. Push, history, settings, CLAUDE.md, memory: done in
  your own window or wait; never by relay.
- **Ideas, pause, mode, pace by phone:** same commands as at the PC (§4, §8).
- **Open and close while away** (remote on, VS Code not in use): the mod reopens planned sessions with ready work and
  closes the ones it reopened once idle with nothing queued. Without the mod: relay the board's `open me` and
  `auto close` lines; `sessions.py close-ask NAME` asks the board extension to close it (`auto close` marks
  only a tab the mod opened).
- **`not seen`** (board): idle since the user last looked; relayed -> `sessions.py seen NAME` (or `all`).
- Mod-reopened sessions record no memories; decisions live in notes.
