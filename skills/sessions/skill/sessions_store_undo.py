"""A stopped write, undone for a chat whose own command may not. For a hook, so nothing else of the store is loaded."""
from __future__ import annotations

import contextlib
import sys
from pathlib import Path

import outside_hook_high_water
import sqlite_journal

STORE_PLACE = ('.claude', 'session-roles', 'sessions.db')  # in a project


def recovery_folder() -> Path:
    return outside_hook_high_water.root().with_name(sqlite_journal.RECOVERY_FOLDER)


def undo_stopped_write(path: Path) -> None:
    """`path` as named below its project: never where a link leads out of that."""
    real = path.resolve()
    if real.is_relative_to(path.parents[2].resolve()):
        sqlite_journal.undo_stopped_write(real, recovery_folder)


def main(words: list[str]) -> None:
    """For harness/codex/codex_hook.py: one project's store and no other database, exit 0 whatever happens."""
    with contextlib.suppress(Exception):
        path, = map(Path, words)
        if path.is_absolute() and path.parts[-3:] == STORE_PLACE:
            undo_stopped_write(path)


if __name__ == '__main__':
    main(sys.argv[1:])
