---
name: private-data
description: "Use when a file's data is confidential, or a file or folder is marked private: a stand-in is made on the user's PC and Claude builds on it."
---

# private-data: build on a stand-in, never on the real file

Real file stays on the user's PC. Stand-in maker page (`stand-in-maker.html`, beside this file) runs offline in the
user's browser: reads the real workbook there, writes `stand-in.xlsx` = same sheets, headings and column kinds, every
value made up. Claude builds on the stand-in; the user swaps real rows in locally.

## Rules

All surfaces.

1. Confidential question first, before any file is asked for; no answer = yes.
2. Claude never opens, lists or previews a confidential file, on any surface. No AI run, remote or local, on real data.
3. Checks on confidential data hold no real value; compared locally, by the user.
4. Never paste figures or screenshots from the real file. Problem reports = words and column names only.
5. Cowork / Claude Code: real file stays outside every folder Claude was given, or in a path marked private at any
   level.
6. Wrong upload: say plainly it already reached the server; delete the chat; start again with the stand-in.
7. Never upload a workbook after real data went into it (the `_about` marker survives pasting).

Page = one fixed, tested page: Claude never reads, prints or edits `stand-in-maker.html`, never regenerates it, never
writes a page of its own in its place. Only `scripts/hand_out.py` touches it.

## Steps

1. Confidential? Unknown -> ask first; no answer = yes. Not confidential -> skill ends; ordinary work.
2. File already attached -> do not open it. User says it is the real one -> rule 6 lines.
3. Hand out the page: `python "${CLAUDE_SKILL_DIR}/scripts/hand_out.py" <folder>`. Exit 1 -> relay its one line
   word for word, stop. Exit 0 -> give the steps of `${CLAUDE_SKILL_DIR}/guide.md` (download, open from the computer,
   pick the file, check the confirm screen, download `stand-in.xlsx`, read `_about`, look it over, upload it).
4. Stand-in arrives -> `python "${CLAUDE_SKILL_DIR}/scripts/check_stand_in.py" <file>` before reading it. Exit 1 ->
   relay its line, stop, do not open the file. Exit 0 (`Stand-in from maker <version>.` or `Stand-in from Pi generator
   <version>.`) -> build on it.
5. Build what was asked on the stand-in, by the stacks skill's `dashboard` or `presentation` entry:
   - Excel dashboard workbook (piece `excel-workbook`): data sheets keep the stand-in's sheet names, heading row and
     columns; dashboard sheet reads them by whole-column formulas or tables (any row count).
     Check sheet: rows per data sheet; per number column total / filled / empty / text-not-number.
     Filters: no fixed filter on a real value. `_about` left out of the result.
   - Deck: .pptx only, never a Slides artifact. Each real figure = visible token `[[Net amount Q3]]`. Charts = native
     PowerPoint charts on stand-in data, `STAND-IN` in each chart title. Reply lists every token and chart; real values
     typed in PowerPoint by the user.
6. Close: local steps in plain words:
   - Workbook: paste the real rows over the stand-in rows from the first data row; delete leftover stand-in rows;
     refresh. Compare the check sheet with Excel's status bar Sum and Count on the source column.
   - Deck: type the real values; last step search `[[` and `STAND-IN`: none left.
   - Then rules 5, 6, 7 in plain words.

## In Claude Code

Same steps.
- `hand_out.py` writes to a folder the user names; never a guess.
- Stand-in's path comes from the user.
- Real file's folder is never listed or read, even when it is in reach.
- Real file inside a project -> offer to mark its folder: the sessions skill's `privacy mark <folder>` at the default
  `restricted` (gitignored, Read denied, project-guide block). A lower level only on the user's word; never suggest
  lowering. Marked = private at any level: Claude reads none.
- Pi route: `pi models` lists a local model, or the machine privacy store trusts one -> read
  `${CLAUDE_SKILL_DIR}/pi-route.md` before step 3: Pi may make the stand-in from the real file instead of the page.
