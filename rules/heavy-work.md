# Costly work waits for a free machine

Before costly work (full build, full test tier, render, large download): `sessions.py busy` (/sessions skill; sessions
tool, args `busy`). Exit 75 = a heavy program the user named runs, memory is at its limit, or a disk is low (never CPU
or GPU load), or this session's own processes past its thread limit: hold that work, do lighter work, tell the user
once, one line, never poll. A project's gate exit 75 counts the same. The test runner copes with a busy machine by
itself (fewer workers, slower): its exit 75 means a named program or real exhaustion, never plain load. Its exit 75
`reserved` is another run's turn, no pause: `testing.py turn --wait` (foreground), then run at once, never retry the
run.

Heavy commands, parallel batches too: under `testing.py hold`, capping their threads.

`busy` or `strays` marks a process an orphaned search (search program, parent gone, past handle limit):
`sessions.py strays --stop PID`, no asking; it re-checks first. Any other process: its session or the user. Refused
anyway: say so, never work around it.

Disk: write what the work needs, no more; no cap. No full rebuild per step, no second copy of a build folder or model
file, test files in the temp folder and deleted by the test that made them. Work merged -> its worktree and build
output go at once (`sessions.py worktrees`).

