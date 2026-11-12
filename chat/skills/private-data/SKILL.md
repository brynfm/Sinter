# private-data: build on a stand-in, never on the real file

## In chat

- Files arrive as uploads; results leave through the outputs folder (`/mnt/user-data/outputs` when it exists),
  offered as downloads.
- Hand out: `python <skill folder>/scripts/hand_out.py /mnt/user-data/outputs`, then offer `stand-in-maker.html` from
  the outputs folder as a download. The same page sits in the pack folder beside HOW-TO.md: a user who has the pack
  may take it from there.
- Stand-in upload: run `python <skill folder>/scripts/check_stand_in.py <uploaded file>` before reading it.
- Cowork (the desktop app with folder access): real file outside any folder Claude was given; the stand-in goes in
  that folder, never the real file.

## In Claude Code

- `scripts/hand_out.py` writes to a folder the user names; never a guess.
- Stand-in's path comes from the user.
- Real file's folder is never listed or read, even when it is in reach.

## Both surfaces

`<skill folder>` = the folder this file was read from; every path below is relative to it.

Real file stays on the user's PC. Stand-in maker page (`stand-in-maker.html`, beside this file) runs offline in the
user's browser: reads the real workbook there, writes `stand-in.xlsx` = same sheets, headings and column kinds, every
value made up. Claude builds on the stand-in; the user swaps real rows in locally.

### Rules

1. Confidential question first, before any file is asked for; no answer = yes.
2. Claude never opens, lists or previews a confidential file, on any surface. No AI run, remote or local, on real data.
3. Checks on confidential data hold no real value; compared locally, by the user.
4. Never paste figures or screenshots from the real file. Problem reports = words and column names only.
5. Cowork / Claude Code: real file stays outside every folder Claude was given.
6. Wrong upload: say plainly it already reached the server; delete the chat; start again with the stand-in.
7. Never upload a workbook after real data went into it (the `_about` marker survives pasting).

Page = one fixed, tested page: Claude never reads, prints or edits `stand-in-maker.html`, never regenerates it, never
writes a page of its own in its place. Only `scripts/hand_out.py` touches it.

### Steps

1. Confidential? Unknown -> ask first; no answer = yes. Not confidential -> skill ends; ordinary work.
2. File already attached -> do not open it. User says it is the real one -> rule 6 lines.
3. Hand out the page: `python <skill folder>/scripts/hand_out.py <folder>` (folder: your part above). Exit 1 -> relay
   its one line word for word, stop. Exit 0 -> give the steps of `guide.md` (download, open from the computer, pick
   the file, check the confirm screen, download `stand-in.xlsx`, read `_about`, look it over, upload it).
4. Stand-in arrives -> `python <skill folder>/scripts/check_stand_in.py <file>` before reading it. Exit 1 -> relay its
   line, stop, do not open the file. Exit 0 (`Stand-in from maker <version>.`) -> build on it.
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
