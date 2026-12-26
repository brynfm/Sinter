# speed: less test time, same proof

When: the project's lead (none: the user) answered `yes` to the offer of check.md step 15. Goal = this project's own
figure down, no protection lost. Never promise a factor.

A hunt with many readers: `hunt.md` of the sessions skill.

Loop, one change at a time, each a job with its one run:
1. Baseline: `python "${CLAUDE_SKILL_DIR}/testing.py" where`: minutes on a day with tests, the largest cause. Note both, dated.
2. That cause, from the table. Per file or per target, never the whole suite at once; none that saves less than its
   review costs.
3. Time of the changed file or target, one run before against one after, the machine as busy (`cpu_percent` on the run
   line): minutes a day move with the work, a run's time does not. Saving, over its runs a day, under 4% of the baseline
   -> undo it. An Important finding in its review that cannot be fixed cheaply -> undo it.
4. Next cause. Stop when `where` says nothing to gain, or the next change would cost more than it saves.

| `where` shows | Do |
|---|---|
| no per-test reports | `"junit": true` and the tool's report flag (adopt.md step 2): nothing else can be aimed without them |
| many programs started, a slow file | call in process: one helper in the shared set-up, output and exit code as before. A real start stays where the start itself is tested: launch, time limit, priority, locks between two processes, exit codes. The same question asked again inside one test: answered from memory, or by reading the test's own files; anything unusual still goes to the real program, and a check mode compares the two |
| a slow file, few programs | set-up made once per file and copied for each test; a whole install, database or repository per test is the first to go. Fixed sleeps -> wait on the event. Then the product itself: a command that reads, checks or compiles the same thing several times in one call asks once |
| full runs | who asks for them, and which changed file forces one (`run --since REF --plan` says so in its first line): map it, or split what every test needs from the rest. A shared set-up file names only what every test needs: what it names decides what a change runs |
| runs repeated after a failure that passes alone | a time limit met only on a quiet machine: load only adds time, so try again while over the limit, first call within it passes; the limit itself stays. Never the processor time alone: it does not see a wait |
| passed before in the same job | the testing rule: one run, when the job is finished, after the fixes of a review that comes before the landing; after a failure `--failed` only |

Before a slow file is changed: break the code it guards in three or four places (a copy), note which tests fail; after
the change the same ones fail. A stand-in that hides a fault goes out.
Never faster by weakening: tests of safety, data, history, money, security, deployment, concurrency. Deleted or merged
tests: check.md step 14's kinds only.
Duplicates: found by breaking the code, never by reading names: a row or test goes when others still fail for its fault. Look
for them in the slowest files: a hunt through a whole suite gave 2% of its time.
Weigh with care: running nothing because nothing read has changed (needs a proof of its own); picking tests by changed
function (misses); a database connection kept open between tests (hides faults).

What to expect: tools that start programs, a tenth to a half of a slow file's time; duplicates and spare rows, a few
percent of all; a tighter choice of what a change runs, about as much. An engine: the time is its starts, so many
checks per start, one open editor, logic tested below the engine. Compiled languages: the build is most of it, so
fewer runs help and faster tests little.
