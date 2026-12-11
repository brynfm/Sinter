# Organisation stacks: starter folder

This folder is the shape of an organisation's own stacks folder. Copy it into a Git repository your organisation controls, replace the two `example-` entries with real ones, and point Sinter at it. Sessions then offer your stacks and pieces next to the ones Sinter ships, and nothing in this folder leaves your organisation.

## Layout

    org.json              optional: a label and a list of shipped entries to hide
    stacks/<name>.md      one stack per file
    pieces/<name>.md      one piece (a part a stack uses) per file

A name is lowercase letters, digits and hyphens, the same as the file name without `.md`. A name Sinter already ships cannot be reused: pick your own name, and hide the shipped one if you want it gone.

## Entries

An entry has the same frontmatter and sections as Sinter's own. The two examples show them. Copy one, change the frontmatter and write each section. `realm` is one of `web`, `desktop`, `game`, `tools`, `media`, `office` or `any`. `status` is `proven`, `tried`, `suggested` or `gap`; `proven_by` is filled for `proven` and `tried` and empty for the others. A stack links its pieces as `../pieces/<name>.md`; a link may name one of your pieces or one Sinter ships.

Delete both `example-` files when you add your first real entry. The check below reports any that stay.

## Hiding shipped entries

`org.json` takes a list of shipped names to leave out of what sessions are offered:

    {"name": "Your organisation", "hide": ["public-web-site"]}

This is a deny list. A stack that a later Sinter update adds shows up until you add its name here. Hiding stops a session from proposing an entry; Sinter's own skills still read the entries they depend on.

## Check it

From a machine with Sinter installed:

    python3 ~/.claude/skills/stacks/stacks.py check <this folder>

(`python` on Windows.) It prints one line per problem and exits 1 when there are any. Lines starting `warning:`, such as a Sinter stack that links an entry you hide, do not fail it. The same command can run in your repository's CI with a clone of Sinter: `python3 <clone>/skills/stacks/skill/stacks.py check .`.

## Point Sinter at it

Set `SINTER_ORG_STACKS` to the folder: an absolute path, or `~/` followed by a path under the user's home folder. Your administrator can set it once for everyone in the managed settings `env`. The kit's README.md says how, and how the folder gets onto each machine or workspace.
