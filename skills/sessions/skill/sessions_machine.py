"""Machine record: each project's count of chats working at once, in one local folder, and the machine total (j497).

Records hold folder name, counts and a time only: no path. Text only: nothing here refuses or stops work."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ENV_PLACES_DIR = 'SINTER_PLACES_DIR'
SCHEMA = 1
STALE_SECONDS = 600
MACHINE_FILE = 'machine.json'
REPLACE_TRIES = 3  # Windows: a reader holding the target open refuses the replace for a moment
REPLACE_PAUSE = 0.03
TOTAL_HINT = ' (sessions.py machine --places N sets the total)'


def places_dir(env: Mapping[str, str]) -> Path:
    """Same local state parent for every project of this user (rule as the test queue's folder)."""
    if override := env.get(ENV_PLACES_DIR):
        return Path(override)
    if sys.platform == 'win32':
        base = Path(env.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        base = Path.home() / '.local' / 'state'
    return base / 'sinter' / 'places'


def project_key(root: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(root.resolve())).encode('utf-8')).hexdigest()[:16]


def _name(project: Path) -> str:
    """Folder name; a drive or filesystem root has none: the key then."""
    return project.resolve().name or project_key(project)


def _replace(source: str, target: Path) -> None:
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_PAUSE)


def _atomic_write(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=target.parent, prefix=target.name + '.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(text.encode('utf-8'))
        _replace(temp_name, target)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def write_record(env: Mapping[str, str], project: Path, *, at_once: int | None, held: int, now: datetime) -> bool:
    """False when the folder cannot be written (read-only sandbox); never raises."""
    try:
        record = {'schema': SCHEMA, 'name': _name(project), 'at_once': at_once, 'held': held,
                  'updated': now.isoformat()}
        _atomic_write(places_dir(env) / f'{project_key(project)}.json', json.dumps(record))
        return True
    except (OSError, ValueError):
        return False


def machine_total(env: Mapping[str, str], threads: int) -> int | None:
    """None = off (places 0). Unset = a quarter of the threads, at least 1."""
    try:
        data = json.loads((places_dir(env) / MACHINE_FILE).read_text(encoding='utf-8'))
        places = data.get('places') if isinstance(data, dict) else None
    except (OSError, ValueError):
        places = None
    if isinstance(places, int) and not isinstance(places, bool) and places >= 0:
        return places or None
    return max(1, threads // 4)


def write_total(env: Mapping[str, str], places: int) -> bool:
    try:
        _atomic_write(places_dir(env) / MACHINE_FILE, json.dumps({'schema': SCHEMA, 'places': places}))
        return True
    except OSError:
        return False


@dataclass(frozen=True)
class MachineView:
    total: int | None
    working: int
    rows: list[tuple[str, int]]
    over: bool
    records: int = 0


def _fresh_record(path: Path, now: datetime) -> tuple[str, int] | None:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('schema') != SCHEMA:
            return None
        updated = datetime.fromisoformat(str(data['updated']))
        name = data['name']
        held = data.get('held')  # chats working now; at_once (the project's own cap) is shown nowhere yet
        if not isinstance(name, str) or (updated.tzinfo is None) != (now.tzinfo is None):
            return None
        if abs((now - updated).total_seconds()) > STALE_SECONDS:
            return None
        return name, held if isinstance(held, int) and not isinstance(held, bool) else 0
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _threads() -> int:
    """Logical processors; a seam: tests fix it so the default total is the same on every machine."""
    return os.cpu_count() or 1


def _sweep(paths: list[Path]) -> None:
    """Temp files a hard kill left between write and replace: gone once older than STALE_SECONDS (file clock)."""
    for path in paths:
        try:
            if time.time() - path.stat().st_mtime > STALE_SECONDS:
                path.unlink()
        except OSError:
            pass


def machine_view(env: Mapping[str, str], now: datetime, threads: int | None = None,
                 exclude: str | None = None) -> MachineView:
    """`exclude`: a project key whose file is skipped (its row comes from memory)."""
    folder = places_dir(env)
    rows: list[tuple[str, int]] = []
    try:
        found = list(folder.iterdir())
    except OSError:
        found = []
    _sweep([p for p in found if p.suffix == '.tmp'])
    paths = sorted(p for p in found if p.suffix == '.json' and p.name != MACHINE_FILE and p.stem != exclude)
    for path in paths:
        if (row := _fresh_record(path, now)) is not None:
            rows.append(row)
    rows.sort()
    total = machine_total(env, threads if threads is not None else _threads())
    working = sum(count for _, count in rows)
    return MachineView(total, working, rows, total is not None and working > total, len(rows))


def machine_line(view: MachineView, wrote: bool, asked: bool = False) -> str | None:
    """None unless over the total, or more than one project reports. The total shows only when exceeded or asked
    (`sessions.py machine`): j790, a count 'of N' read as a quota."""
    if view.total is None or not (view.over or view.records > 1):
        return None
    parts = ', '.join(f'{name} {count}' for name, count in view.rows)
    line = f'Machine: {view.working} chats working ({parts})'
    if view.over:
        line += f' - past the recommended {view.total}' + TOTAL_HINT
    elif asked:
        line += f'; recommended at most {view.total}'
    if not wrote:
        line += '; machine record not written here'
    return line


def over_numbers(view: MachineView) -> str:
    """machine_line past the total, for a reader outside Claude: the others' folder names are not this project's to tell,
    and its list of private names does not know them."""
    return f'Machine: {view.working} chats working, past the recommended {view.total}.'


def _with_row(view: MachineView, name: str, held: int) -> MachineView:
    """The view with this project's row added from memory: its record could not be written (its file, if any, was
    left out of `view`, so it counts once)."""
    rows = sorted([*view.rows, (name, held)])
    working = view.working + held
    over = view.total is not None and working > view.total
    return dataclasses.replace(view, working=working, rows=rows, over=over, records=view.records + 1)


def refresh(env: Mapping[str, str], project: Path, *, at_once: int | None, held: int,
            now: datetime) -> tuple[MachineView, str | None] | None:
    """Board, grant, advance: write this project's record, then read the machine. A folder that cannot be written
    counts this project from memory, and the line says so. None on any failure: callers never fail on it."""
    try:
        wrote = write_record(env, project, at_once=at_once, held=held, now=now)
        view = machine_view(env, now, exclude=None if wrote else project_key(project))
        if not wrote:
            view = _with_row(view, _name(project), held)
        line = machine_line(view, wrote)
        if line is None and not wrote and view.total is not None:
            line = 'Machine: this project only; machine record not written here'
        return view, line
    except (OSError, ValueError, RuntimeError):
        return None


def run_machine(env: Mapping[str, str], now: datetime, places: int | None) -> int:
    if places is not None:
        if places < 0:
            print('--places needs 0 or more (0 = off).')
            return 2
        if not write_total(env, places):
            print('machine record not written here')
            return 1
        print(f'Machine places: {places or "off"}.')
        return 0
    view = machine_view(env, now)
    line = machine_line(view, True, asked=True)
    if line is None:
        line = 'Machine: this project only' + (f'; recommended at most {view.total}' if view.total else '') + '.'
    print(line)
    return 0
