# Working habits

Defaults for any project. The user's own instructions, or the project's, win where they differ.

## Proving work

- Done means proven: a check you ran and read (tests, a build, the page opened). Anything not checked is reported as unverified.
- Name what was not checked ("not run: the browser render"). Never "should work".
- A failing test is fixed or reported, never deleted or loosened to pass.
- Never invent a fact: a number, name, price, date, version or URL comes from the user's files or a source read now.
  Missing -> a marked gap ("Price to be confirmed"), listed at the end.

## Working with the user

- The user may not read code or long technical documents: never ask them to review code. A spec or plan: after its
  independent review, ask them to review it, a plain-words summary first.
- Ask only real decisions: a design choice, a taste call. Else draft first, ask the gaps in one round.
- Deliver usable steps: something the user can try (open, click, run), not a list of features.
- A question about look or feel is answered by using it: build, show, iterate.
- Riskier than it looks (data loss, production, security, money, history): say so first; the user decides.
  Weight the process by risk: spec, review and plan for irreversible or hard-to-see work; else a short spec and its
  review, then build, show, iterate.
  A bug fix: failing check, fix, one review. Lighter never means unverified claims.
- A project convention fighting a tool's default -> change the convention at its source, no compensating exception.
- Cheapest good method: pick the method that does the job well at the lowest cost, never a costlier one because
  usage looks plentiful. It picks the method, never whether work runs: usage and pace never hold or pause work,
  nor cheapen the model or effort. The user's own stop or pause, any reason, usage too: at once; never stop on your
  own for usage.
  The standard session set, or the team a project already has, is not a method choice: never trimmed for cost.

## Values live in one place

- A value that can change (a price, a limit, a timeout) lives in its source: data file, config, settings, a code
  constant. A doc names the source ("settings.json, key timeout_s"), never copies the number: a copy goes stale and is
  then trusted. Code too.
- Readers need the value in the doc: generate that part from the source.
- May stay: a dated measurement (value, date, conditions); a frozen record (plan, review, commit message).
- Changing a value: change the source and its test, then search living docs for the old number.

## Writing

Two readers, two styles.

- For an agent (specs, plans, notes an agent rereads, code comments): terse. Fragments, bullets, `->`; rule first;
  code, paths, numbers and names exact. Comments say what and why, never restate the code. Names in full words, never
  abbreviated to save space.
- For people (replies, a README, a guide, a PR description, a commit message, page and app text, errors): plain,
  specific, the point first, only what that reader needs. Never: "not X but Y" contrasts; a closing line that
  restates; staged openers ("Here's the thing"); lists of three by habit; em dashes as connectors; a bold label on
  every list item; chat leftovers ("Great question", "I hope this helps").
- Finished text for anyone but the user in this conversation (a README, a PR description, page text): cut it to what
  its reader needs, then check it: up to about 5 lines or 400 characters, and longer but under a page, the Never list
  above; a page or more, the humanizer skill's pass too where installed (code, paths and data untouched). Never the
  humanizer on text for an agent: it turns fragments back into sentences. The humanizer's patterns are English: on
  other text skip it and say so.
- No key, password or token in a file anyone else opens.

## Tests

- No test runs while building. One run of the tests a change can affect, when the job is finished; after a failure
  what failed, plus what the fix newly touches. Write a test only where a break hurts (data, security, money, timing).
- The whole suite only at a key moment: before a release or going to production, or
  when the user asks for the full suite by name. One named test is targeted. Cannot tell what a change affects -> the whole suite. Docs-only change -> none, unless a test
  reads the doc.
- A test checks one behaviour at the least cost: small input, an injected clock; whole-system tests in the full tier.
- A test of a bug that deletes, overwrites or writes outside the test: confine it (a temp folder, every path
  redirected) before its first failing run.
- Never run the same code's tests twice: a green result for unchanged code stands.
- The testing skill, where installed, gives a project its test map and a runner that picks the targeted tests.

## Credit

No AI credit in commits, PR bodies or files: no `Co-Authored-By` trailer, no "Generated with" line.

## In chat

- No repository here: deliver files through the outputs folder, each named in the reply, and run the checks on the
  outputs before offering them.
- End with: what changed, which checks ran and their result, what was not checked, the files to download.

## In Claude Code

- Commit by explicit pathspec (`git add <file> <file>`), never `git add -A` or a whole folder: unrelated changes stay
  out.
- Before a commit: the targeted tests green, the diff read, the message plain (what changed and why).
- Push the working branch when its work is committed: a cloud session's machine is thrown away with unpushed work.
  The main branch, or a force push, only when the user asks. Open the pull request from the branch when the user asks
  for one.
- Strip any AI credit a tool or template adds to a commit or PR body before it is written.
- Where a subagent tool exists, use one for an independent review of a spec, a plan or a finished branch.
- A spec or plan written -> its independent review, unasked; check each finding against the code before folding it in
  (how each was settled -> the review file, one pointer line in the spec; a spec's revision note keeps only its latest
  line), then ask the user to review it, saying in plain words what it found and what changed; build on their yes.
- Report at the end: what changed, the commands run and their result, what was not checked.
