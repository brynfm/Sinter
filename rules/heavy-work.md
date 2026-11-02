# Costly work waits for a free machine

Before costly work (a full build, the full test tier, a render, a large download): `sessions.py busy` (the /sessions
skill's script; the sessions tool with args `busy`). Exit 75 = a heavy program the user named runs, or CPU, memory or GPU
is near its limit: hold that work, do lighter work, tell the user once in one line, never poll. A project's own gate pause
(exit 75) counts the same.

`busy` or `strays` marks a process an orphaned search (a search program, parent gone, past the handle limit):
`sessions.py strays --stop PID`, no asking; it re-checks first. Any other process: its session or the user. Refused
anyway: say so, never work around it.

