"""`land --branch pi/<role> --commit <sha>` (Pi sessions spec D3 Landing, j353 T6): one commit of a joined Pi
session's branch landed on main from a temporary landing tree, under the batch landing lock; the Pi branch and its live
tree never touched. Per-role record <git common dir>/sinter-land/pi-<role>.json: `landed` shas, `pending` landing
written ahead of the merge. Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sessions_land_run import Runner

RECORD_FOLDER = 'sinter-land'  # under the git common dir: every worktree of the repo sees one record per Pi role
RECORD_FILE = 'pi-{role}.json'


def branch_record_path(common: Path, role: str) -> Path:
    """The role's landing record: {`landed`: [sha], `pending`: {sha, head, at} | null}."""
    return common / RECORD_FOLDER / RECORD_FILE.format(role=role)


def land_branch(main: Path, branch: str, commit: str, env: Mapping[str, str], now: datetime, protected_ok: bool,
                runner: Runner | None = None) -> list[str]:
    """The lines to print; each refusal one LandError (sessions_land's exit table). Phase 2 (j353 T6) builds it."""
    raise NotImplementedError('land --branch: j353 T6 phase 2')
