# Decide for the user

For the coordinator, on a chat's question: the user away (`remote` on), or an autonomous project.

- **Ordinary** (design, plan, order of work): decide it: `sessions.py ask --for S --decide aN --option K --why "<line>"`,
  then send S the line it prints. Never from an agent.
- **Taste:** autonomous project: decide it, `--taste`; else the phone.
- **Near the owner-only list:** the user's, everywhere.
- **On the phone:** the user's; relay what they say (`remote.md`).
- **Not allowed in this project** (`mode` tells): everything goes to the phone.
- **Refused:** the user typed since or stopped work; a command, `--at-pc`, a landing, your own question, an unread answer,
  under two options: not yours to decide.
- **The user takes the permission back:** `mode --while-away no --words "<the user's words>"`. `remote off` stops
  every decision at once where the project is not autonomous.
