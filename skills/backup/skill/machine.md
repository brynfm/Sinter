# Machine mode: what this machine can back up to

Once per machine; again when the user says it changed. The answers serve every project on this machine.

1. `backup.py discover`. Read every line: candidates (`<kind>\t<path>\t<evidence>`), `ASK` lines, `UNREADABLE`
   lines (could not look: ask the user instead).
2. Ask the user, one message, every candidate and ASK line in it:
   - whose it is (the user's, someone else's, the employer's), and what it may be used for;
   - for each drive, share or folder: is it a different disk, and does it leave this machine? (`discover` cannot
     tell: a USB disk can read as a fixed drive; WSL's `/mnt/c` is the same machine);
   - is this machine itself backed up (a VM snapshot, an enterprise backup agent): what it covers, how long it keeps
     copies, how to get a file back;
   - their standard ways of backing up, in their own words, and how often (`Interval`, days; propose 7).
3. Write the record at `backup.py where` (create its folder). Prose, one section per resource:
   - kind, path or host;
   - whose; confirmed on (date); leaves the machine: yes, no, or unknown (unknown is never a destination);
   - what for; what it keeps and how long; notes.

   Then a section "Standards": the user's words. Unwritable (a sandboxed host): say so and stop; never write it
   inside a repository.
4. Only what the user confirmed becomes a destination. Report the record's path and what it holds, in a few lines.
