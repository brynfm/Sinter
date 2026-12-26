# Contributing to stacks

A contribution is an issue on the Sinter repository this folder was cloned from. Work machines contribute too, and a
posted issue keeps its edit history: nothing confidential may reach one. Unsure whether a detail is confidential: leave it
out.

An organisation entry, or a lesson about one, is the organisation's: never an issue on Sinter (`org` in the index marks
them). Offer to note it in the organisation's own repo; the user's call.

When: the user asks ("contribute this project's pieces to stacks", its roles too), or the contribute rule offers
it (installed only where the person said yes at install).

1. Read the project's own records: README, the project's guide, dependency files, decision records (grep first; at most 150
   lines a read). Run `python "${CLAUDE_SKILL_DIR}/stacks.py" index` and `show` the entries the project overlaps.
2. List the candidates to the user in one message, one line each: new piece, new lesson (for which entry),
   correction, new stack, tools for a stack (a skill, plugin or mod that helped or failed: what for, how long),
   roles for a stack (use `sessions.py` notes to identify ongoing responsibilities across jobs and sessions). hardware lesson for local-model-runners (what a machine class measured: a new `### <GPU class>, <memory band>`
   subsection; fields: `GPU class`, `memory band`, `runner + version`, `model family + quant`, `context`,
   `measured bands`, `agent task pass`; bands as ranges, no exact serials or paths). The user picks. A pick in step 2 is not a yes to post.
3. Rules for every field, the title included:
   - Strip: host names, URLs, IP addresses, file paths, repository or branch names,
     internal product, team or system names, internal packages or libraries, table or field names, customer or
     company data, people, ticket ids, code, config values, credentials, error text, log lines, stack traces, the
     business domain or reason behind the project, vendors or products the employer chose for itself (its sign-in
     provider, its monitoring tool).
   - Write each field in your own words; never paste from the project's files or logs.
   - Scale as a rough band (a handful of users, thousands of rows), never exact scale.
   - The piece must be a general, public tool; an internal one: drop the pick.
   - A work project's name becomes a generic description ("an internal reporting web app") unless the user says
     otherwise.
4. Per pick, write the body, already stripped, to a file: `<sinter>/issues/<YYYY-MM-DD>-stacks-<short>.md`
   (`<sinter>` = the Sinter folder on this machine, the one holding `sinter.py`; the folder is gitignored). Shape:

       # stacks: <new piece|lesson|correction|new stack|tools for <stack>|roles for <stack>|hardware lesson for local-model-runners>: <name>
       Realm:
       Piece (version used):
       Project: <generic description>, machine <its --machine name>, in use since <month>, scale <rough band>
       Why chosen:
       Considered instead:
       Went well:
       Went wrong, and the fix:
       Pick it again? <yes or no, and why>

   For a role, give its generic name and responsibilities. Describe why the project needed continuity across
   tasks. Flag roles that became too narrow or never found work. Leave out account, session and agent identifiers.

5. Check the file against step 3 yourself. Print the title and body exactly as in the file, with the account it
   would post as (step 6), and post only on their yes to that print. A change the user asks for: edit the file and
   print it again. Post the file unchanged since the yes.
6. Post only when all hold: `gh api user --jq .login` prints a personal account the user confirms in that yes (never
   a work account); `gh repo view` succeeds in the Sinter folder (`sinter` in `<claude>/sinter/installed.json`: gh reads the repository from
   the clone; a zip has none); Bash is not sandboxed. Then, in that folder, `gh issue create --title "<first line, without the #>" --body-file <file>`, tell the user the issue's URL (gh prints
   it) and delete the file. Otherwise, or when the post is refused or `gh` is missing: tell the user the file's
   path; they post it from a signed-in terminal (Sinter README "Problems") or send the folder to Sinter's owner.
