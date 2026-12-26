"""land: after a branch landed, a note on a fix among its commits that names no `Escape: <stage>` (testing.py escapes
counts them). Never a refusal: only the session knows whether the fix mends work that had landed before."""

from __future__ import annotations

import re
from pathlib import Path

from sessions_land_state import LandError, run_git

A_FIX = re.compile(r'\bfix(?:es|ed)?\b', re.IGNORECASE)
NO_STAGE = ('Note: {shas} reads as a fix and names no stage. A fix to work that had already landed ends its commit '
            'message with `Escape: <stage>`, the earliest check that should have caught it (the stages: `testing.py '
            'escapes`). Nothing to redo here; do it in the next one.')
FIELD, RECORD = '\x1f', '\x1e'


def escape_note(main: Path, base: str, tip: str) -> list[str]:
    """[NO_STAGE] for the commits of base..tip whose subject says fix without the trailer; [] otherwise, git failing
    included."""
    try:
        shown = run_git(main, 'log', '--no-merges', '--format=%h%x1f%s%x1f%(trailers:key=Escape,valueonly)%x1e',
                        f'{base}..{tip}')
    except LandError:  # the landing is done: its own line must still be printed
        return []
    if shown.returncode != 0:
        return []
    text = shown.stdout if isinstance(shown.stdout, str) else shown.stdout.decode('utf-8', 'replace')
    rows = [record.strip('\n').split(FIELD) for record in text.split(RECORD) if record.strip()]
    shas = [row[0] for row in rows if len(row) == 3 and A_FIX.search(row[1]) and not row[2].strip()]
    return [NO_STAGE.format(shas=', '.join(shas))] if shas else []
