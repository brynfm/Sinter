"""Per-render plan progress from project-local SDD ledgers (j775 D3)."""
from __future__ import annotations

import os
import re
import stat
from itertools import islice
from pathlib import Path

from sessions_jobs import _same_plan


# Keep leading whitespace on its own line to avoid rescanning runs of blank lines.
LEDGER_TASK = re.compile(r'^[^\S\n]*(?:[-*]\s+)?Task (\d+): complete\b', re.MULTILINE)
LEDGER_HEAD = '# SDD ledger — plan: '
LEDGER_ENTRIES = 4096  # all directory entries under .superpowers/sdd, including ordinary files
MARKER_BYTES = 16 * 1024
LEDGER_BYTES = 1024 * 1024


def _ledger_link(info: os.stat_result) -> bool:
    attributes = getattr(info, 'st_file_attributes', 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _ledger_folder(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISDIR(info.st_mode) and not _ledger_link(info)


def _ledger_text(path: Path, limit: int) -> str | None:
    """None only for an absent file. An invalid marker must never enable the legacy fallback."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if _ledger_link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError('Unsafe ledger file')
    with path.open('rb') as handle:
        if not os.path.samestat(info, os.fstat(handle.fileno())):
            raise ValueError('Ledger file changed')
        content = handle.read(limit + 1)
    if len(content) > limit:
        raise ValueError('Oversize ledger file')
    return content.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')


def _ledger_places(project: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """Index actual children only. Plan and marker text are lookup keys, never paths to open."""
    base = project / '.superpowers' / 'sdd'
    marked: dict[str, Path] = {}
    legacy: dict[str, Path] = {}
    try:
        if not _ledger_folder(base.parent) or not _ledger_folder(base):
            return {}, {}
        with os.scandir(base) as entries:
            places = [base / entry.name for entry in islice(entries, LEDGER_ENTRIES + 1)]
        if len(places) > LEDGER_ENTRIES:
            return {}, {}  # a partial index could select the wrong workspace
        for place in sorted(places):
            try:
                if not _ledger_folder(place):
                    continue
                marker = _ledger_text(place / 'plan-path', MARKER_BYTES)
                if marker is None:
                    legacy[os.path.normcase(place.name)] = place
                else:
                    marked.setdefault(os.path.normcase(marker.strip()), place)
            except (OSError, ValueError):
                pass
    except OSError:
        return {}, {}
    return marked, legacy


def _ledger_count(place: Path) -> tuple[str, int] | None:
    try:
        if all(_ledger_folder(path) for path in (place.parent.parent, place.parent, place)):
            text = _ledger_text(place / 'progress.md', LEDGER_BYTES)
            if text and text.startswith(LEDGER_HEAD):
                head, _, rest = text.partition('\n')
                plan = head[len(LEDGER_HEAD):]
                if len(plan) <= MARKER_BYTES and len(plan.encode('utf-8')) <= MARKER_BYTES:
                    return plan.strip(), len(set(LEDGER_TASK.findall(rest)))
    except (OSError, ValueError):
        pass
    return None


class PlanProgress:
    """j775 D3: one lazy snapshot per board or roadmap render. Cache evidence, never a job's floor or cap."""

    def __init__(self, project: Path) -> None:
        self.project = project
        self.places: tuple[dict[str, Path], dict[str, Path]] | None = None
        self.counts: dict[Path, tuple[str, int] | None] = {}

    def done(self, plan: str, field: int | None, total: int | None, closed: bool) -> int:
        done = field or 0
        if not closed:
            if self.places is None:
                self.places = _ledger_places(self.project)
            marked, legacy = self.places
            place = marked.get(os.path.normcase(plan)) or legacy.get(os.path.normcase(Path(plan).stem))
            if place is not None:
                if place not in self.counts:
                    self.counts[place] = _ledger_count(place)
                evidence = self.counts[place]
                if evidence is not None and _same_plan(evidence[0], plan):
                    done = max(done, evidence[1])
        return min(done, total) if total is not None else done
