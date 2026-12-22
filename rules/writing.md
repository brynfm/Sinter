# Writing for Claude, not the user

The user rarely reads docs, specs, plans, handoffs, doctrine or memory: Claude is the reader, and every word is re-read
in context later. Write those terse, caveman-middle: no articles, filler, hedges or narrative; fragments, bullets, `->`,
`=`; rule first, evidence pointer after (`docs/evidence/`); code, paths, numbers, names exact.

Code (Claude is its reader): comments terse: what, why, constraint guarded, never restating code; docstring
one line unless the signature hides a contract; design decisions (feel, intent, user's choices) -> spec before
cutting the comment; other reasons -> spec or `docs/evidence/` (pointer where a reader would undo a guard);
history, ids -> commit message; limits: `testing.py shape`. Names full-word, the language's convention
(`isLoggedIn`, `retry_count`), never abbreviated: cryptic names cause wrong edits. Trim long comments only in edited files.
Code files: one reason to change each, behind a small interface. Past the soft line limit (`testing.py sizes`), split
along that seam before adding more; a new or growing file never passes the hard limit. Generated code, data tables,
tests: exempt. Never split cohesive code just to shrink it.

# Writing for people

Anything a person reads: replies to the user; documents for people (guides, policies, procedures, installation and
architecture documents, reports, change requests, emails, PR descriptions, published pages); a product's own words (site
and app copy, UI text, help, errors, messages it sends). The reader decides, not the type: a design document colleagues
read is for people, a spec only Claude builds from is for Claude. Plain, specific, the point first, only what that reader
needs. Never: "not X but Y" contrasts; a closing line that restates; staged openers ("Here's the thing", "Let's dive in");
threes by habit; em dashes as connectors; a bold label on every list item; chat leftovers ("Great question", "I hope this helps").

Finished text for anyone but the user in chat, product text included: cut to what its reader needs, then check it. Up to
about 5 lines or 400 characters, and longer but under a page: the Never list above. A page or more: the humanizer skill
too (embedded mode in a task, file mode on a file; code, paths and data untouched). A skill that writes such text ends
with that check, whether it says so or not; a new one says so in its last step. Never the humanizer on text for Claude
(above): it turns the fragments back into sentences.

Working language: the `language` setting, when set, is the language of text for that person; code, comments, commit
messages, Sinter doctrine, tracked shared files and text for Claude stay English. Humanizer patterns are English: on
other text skip the humanizer and say so.

