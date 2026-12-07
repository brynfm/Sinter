"""Rehearsal kit tests: `rehearsal/` then the repo root lead sys.path (flat `import guard`, `sinterlib` via the root).
Autouse confinement (plan Global Constraints): real-home and temp variables -> tmp_path; the fixed rehearsal parent
is never created or changed by a test."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
REPO_ROOT = KIT.parent
if sys.path[:2] != [str(KIT), str(REPO_ROOT)]:
    sys.path[:0] = [str(KIT), str(REPO_ROOT)]

from sinterlib import rehearsal_seam  # noqa: E402  (needs the root on sys.path)
import stage  # noqa: E402

CONFINED_VARIABLES = ('CLAUDE_CONFIG_DIR', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP')


def _parent_state(parent: Path | None) -> tuple[bool, int] | None:
    if parent is None:
        return None
    try:
        return True, os.stat(parent).st_mtime_ns
    except FileNotFoundError:
        return False, 0


@pytest.fixture(autouse=True)
def confine_roots(tmp_path, monkeypatch):
    roots = tmp_path / 'confined-roots'
    for name in CONFINED_VARIABLES:
        folder = roots / name.lower()
        folder.mkdir(parents=True)
        monkeypatch.setenv(name, str(folder))
    monkeypatch.setattr(tempfile, 'tempdir', None)  # gettempdir() re-reads TEMP
    parent = rehearsal_seam.rehearsal_parent()
    before = _parent_state(parent)
    # ledger T10 pin: a make_stage with no parent lands in tmp_path; the check below stays on the real parent
    monkeypatch.setattr(stage, 'rehearsal_parent', lambda: tmp_path / 'pinned-rehearsal-parent')

    yield roots
    assert _parent_state(parent) == before, f'a test created or changed {parent}'
