# Hunt: many readers look for one kind of waste or fault

With readers: fan-out.md (split, brief, `check`, stops) too; a backlog sweep does not. A hunt finds and proves; each fix is ordinary work after it.

## Pays when all yes
1. The fault shows in a file's own text, and nobody knows where or how many.
2. Each find can be proven alone, by a trial or a measurement.
3. Somebody sorts and builds now: sorting costs more than reading.
4. No measurement names the cause already. One does -> fix that first, then hunt what is left.

Not: one known bug, a design, "make it better" with no target. The user asked for it by name and one answer is no: say so,
then do it.
Too little for `split` (never pad the list), or a tool that cannot start several agents: no split, no hidden cases. This session reads the
list file by file with the question below and writes per file: read or not, line, quote, why.

## Before the readers
- Target and end, written down first. Speed: proven savings that add up to a figure. Faults: every file on the list read, every
  group judged or the ten-in-a-row stop reached.
- Measure first where it can be measured (speed: where the time goes). The list = only the files that matter: speed, the dearest;
  security, what runs by itself or takes outside input; silent failures, what writes, calls out or runs unattended.
- Size by the machine's free room: `sessions.py busy`; exit 75 -> wait. Little memory free -> a shorter list, never thinner reading.
- Hidden cases, two to five, one of them hard to see; noted, never told to the readers. Best: a file as it was before a fix
  (`git log --oneline -i --grep=fix -- <files>` finds one, `git show <fix>^:<path>` the old text), under its own name in a new, plainly
  named folder inside the project that git ignores (`git check-ignore`), listed instead of today's. At the end: delete that
  folder, check its other finds in today's file, and read what changed since or list today's file as not read. Or a known open fault.
  None known: hunt without, the report says so. Named = right line, right consequence. They never count as claims.
- Tell the user in one line what is hunted, how many readers, what ends it.

## Question (fan-out.md's `<QUESTION>`)
- One fault, asked of every file. What counts, as lettered kinds, each visible in a line. What does not count.
- "Settled before, never a finding": causes already known, except a hidden case's: fixed (with the function that
  prevents them) or accepted (with the reason). From the project's decisions and a look at the helpers the listed files share.
- Each `why`: the kind's letter; big, mid or small; what happens; SURE (this file shows it) or IF <file or function>.
- Most finds per file: 8 unless you know better, largest first. Never "find ten": that buys invented ones.
- Model and effort: agents rule, row "Long reading", security too; the lead judges. A missed hidden case -> `high`.

## Sort and prove: the lead, never the readers
1. Group by cause: twenty places with one cure = one find.
2. Rank groups by win: time saved, or what is lost x how likely, lost data and protection first. Risk of the fix: judged apart, never
   mixed into one score.
3. From the top: look for what stops it elsewhere, then prove. A trial runs on made-up files in a temp folder, every root
   redirected; keep its script, delete the copies. Trials and measurements one at a time. A failure you forced proves what
   follows, not how often: say how you forced it.
4. Each group ends as proven (one place tried; name the untried ones), right by reading, or harmless because <what prevents it>.

## Where finds go
- Security: finds, trial scripts and report stay in a gitignored folder or outside the repository until fixed; no tracked or
  public list, issue, job title or commit message says more than "security". An unfixed hole goes to another vendor's model only on
  the user's own word.
- An open job on that cause or those files: a note on it (own job: its notes; another session's: `Into j<N>:`; no jobs here: the
  project's own list). Look first: `sessions.py jobs --all`.
- New job: one per proven cause with no home. Never one per find or file.
- Costly or hard to undo: before it is built a model of another family looks at the find, where one is set up (another tool signed in
  here, a Pi worker), never against the project's privacy mark: real win? risk now? more complexity than worth?
- Right by reading, small: one list in the report, for whoever next edits the file. No jobs.
- Report, where the project keeps such notes: files read, claims, proven, right by reading, harmless, not opened, cost (the token
  line of each agent's result).

## Stop at the first
- Target met.
- Ten groups in a row, in rank order, neither proven nor right by reading. The rest: listed as not opened.
- Two rounds. A second one only after a missed hidden case (question or model changed), or when a proven cause nobody knew points
  to files not on the list.

## Topics
Speed. Tests: `testing.py where` and the testing skill's speed.md first; else a profile.
- Kinds: a program started where a call would do; the same work or set-up repeated; a real wait or coarse polling; reading all
  to use a part. Proof: what the place costs, times run x time, or the time without it in a throwaway copy.

Security: say what an attacker controls and what not. A full audit = an audit skill, no hunt.
- Kinds: input decides which program runs or its arguments; a planted file, link or name makes the code write, delete or
  pass on something outside its place. Proof: made-up files, no real target.

Silent failures: where does this code go wrong without anyone being told?
- Kinds: an error caught and dropped; a failure returned as an empty list, zero, "not there" or "fine"; a default that hides a missing or
  unreadable value; the cause lost when an error is passed on; a call to a network, process or lock with no time limit; several
  writes with no way back when the middle one fails.
- No find: a fallback that is logged or shown; an expected absence handled on purpose, unless the code drops more than its reason covers.
- Proof: make it fail in a copy, show what the caller sees.

Duplicates: two places that do or check the same; the slowest or most-changed files only. Proof: break the code, see which one
notices. Tests: the testing skill says which may go.

Backlog sweep: open jobs or issues, by one session, no readers; of the steps above only "Where finds go". Per job: win, risk of
doing it now, finished or overtaken by what landed. Proof: its history and commits. A job's owner closes it, never the sweep.
