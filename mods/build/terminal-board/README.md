# Sinter terminal board

Local developer preview for Python 3.10+ and a UTF-8 terminal. Run from the root of the Sinter checkout. The viewer uses only the standard library and needs no installation or account.

```sh
python -I -B mods/build/terminal-board --demo
python -I -B mods/build/terminal-board --demo --plain
python -I -B mods/build/terminal-board --demo --json
python -I -B mods/build/terminal-board --demo --json --links
python -I -B mods/build/terminal-board --demo --json --links all
```

The demo uses fictional data. Without `--demo`, the viewer reads the saved board at the current project root or the exact local root passed to `--project ROOT`. It never launches sessions or answers questions. It checks the terminal size as you work. It reads the board only at startup and on manual refresh. Treat output as private because titles and status lines can contain sensitive text.

Use **1**, **2** or **3** for Sessions, Needs you or Jobs. **Tab** cycles sections. Move with the arrows, **j/k**, **Home/End** or **Page Up/Down**. **Enter** toggles detail. Press **/** to filter, **Enter** to apply or **Esc** to clear. **r** refreshes, **t** changes theme and **q** quits. A pipe gets plain output by default.

Resizing the terminal keeps the current row and any filter you are typing. When the pane is too small to show the board, **q** still exits. The board ignores other keys until it fits again.

In Jobs or Needs you, press **o** to inspect the owner of a job or the sender of a request. **Esc** returns to the same row, filter and detail view. Try **2**, **o** in the demo. The Coordinator sent the first request, even though the job it blocks belongs to Export. The shortcut appears only for an exact match. Reloading, choosing a section or starting another filter clears the return position.

The number after Needs you is the one the board page shows. The list holds only the questions and commands of running chats, so its last line says how many more the board page has, such as `2 more: see the board page`.

In Needs you, **b** opens the job a request blocks when the same snapshot contains that open job. Try **2**, **b**, **o**. You go from the coordinator's request to the publishing job and then to Export. Press **Esc** twice to return to the request. The shortcut can be hidden in a very small filtered pane.

In Sessions, **Enter** shows up to three linked open jobs when space permits, current jobs first. For an editor, add `--links` to `--json` to get a top-level `jobOwners` map from job references to opaque session keys. Only unique matches across the full snapshot are included. A missing link means ownership is unresolved. Use these keys for display within this snapshot only.

Use `--json --links all` to also get `requestJobs`. It maps the full `key` of each visible request to the open job reference it blocks. Two senders can use the same request number. A job can have several requests and may have no matching session in `jobOwners`. An absent entry means there is no confirmed link in this snapshot. Never infer the link from a title or the displayed text.

The Jobs inspector and expanded session details show published counts such as `Plan 2/7` when they fit. Linked JSON includes them in the job’s existing `detail` text. Counts must be whole numbers with `0 <= done <= total` and a total from 1 to 999,999. Equal counts leave the job’s state unchanged.

Counts are as old as the saved board. Check the UTC timestamp. After an hour the banner shows the age in whole hours when space permits. **r** reloads the saved snapshot without rebuilding it or opening plan files.

## Tests and optional archive

```sh
python -I -B -m unittest discover -s mods/sinter-extension/test -p "board_*_test.py"
python -I -B mods/build/terminal-board/make_archive.py OUTPUT_FOLDER
python -I -B OUTPUT_FOLDER/sinter-board.pyz --demo
```

The tests include a keyboard check of the packaged demo in a temporary terminal. It follows a request and a job, resizes the pane during filtering and checks for a clean exit. On Windows this check uses an existing [pywinpty](https://github.com/andfoy/pywinpty) with ConPTY support and skips if the package is absent. The viewer itself has no dependency on pywinpty.

Replace `OUTPUT_FOLDER` with an existing local scratch directory outside tracked sources. The builder refuses links and existing output. The archive contains only the runtime Python sources and still requires Python. Keep it local.
