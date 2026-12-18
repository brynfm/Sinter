"""Store upgrades (j727 D3, D4): a process never upgrades under code changed on disk (a rollback), and each upgrade
leaves one line in the owning install's `sinter/store-upgrades.jsonl`, which `sinter.py rollback` and
`restore-stores` read to find stores. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import re
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

import sessions_store as store
from outside_hook_core import state_dir

SCHEMA_LINE = re.compile(rb'^SCHEMA_VERSION = ([0-9]+)', re.M)  # same rule as role_fence and sinterlib/store_scan
STORE_SOURCE = Path(store.__file__).resolve()  # this process's sessions_store.py on disk; tests point it elsewhere
SKILL_DIR = Path(__file__).resolve().parent  # the install owning this skill is found from here, never from env
LOG_NAME = 'store-upgrades.jsonl'
INSTALL_DEPTH = 5  # from <write root>/skills/sessions: Claude's data = parents[1]; Antigravity's ~/.gemini parents[4]
CHANGED = 'Sinter changed under this process (rollback?): restart it; the database was not upgraded'


def disk_schema(source: Path | None = None) -> int | None:
    """SCHEMA_VERSION of sessions_store.py as it is on disk now; None when missing or unreadable."""
    try:
        found = SCHEMA_LINE.search((source or STORE_SOURCE).read_bytes())
    except OSError:
        return None
    return int(found.group(1)) if found else None


def refuse_changed_code(conn: store.Connection) -> None:
    """D3: before making or upgrading a database. The code on disk older than (or unreadable for) this process's
    schema = a rollback ran under it: an upgrade now would undo the rollback's restore."""
    on_disk = disk_schema()
    if on_disk is None or on_disk < store.SCHEMA_VERSION:
        raise store.StoreError(conn.path, CHANGED)


def upgrade(conn: store.Connection, found: int) -> None:
    """`conn` holds BEGIN IMMEDIATE on a database at `found` < SCHEMA_VERSION: D3 check, the pre-upgrade copy, the
    upgrade, and its log line once the transaction commits. The writer stays reserved through copy and upgrade; the
    copy goes through a separate idle reader (R43: backup() on the writer itself would hang)."""
    refuse_changed_code(conn)
    with contextlib.closing(store.connect(conn.path, read_only=True)) as reader:
        kept = store.backup_before_upgrade(reader, conn.path.parent, datetime.now().astimezone().date().isoformat())
    store.upgrade(conn, found)
    store.after_commit(conn, lambda: record_upgrade(conn.path, found, kept))


def install_state(skill_dir: Path | None = None) -> Path | None:
    """The state folder of the install holding this skill: the nearest one above it with its installed.json. None
    from a working tree or an unrecorded copy."""
    for folder in list((skill_dir or SKILL_DIR).parents)[:INSTALL_DEPTH]:
        if (state_dir(folder) / 'installed.json').is_file():
            return state_dir(folder)
    return None


def record_upgrade(database: Path, found: int, backup: Path, *, skill_dir: Path | None = None,
                   now: datetime | None = None) -> None:
    """D4: one line {at, store, from, to, backup, machine}; called after the upgrade commits. A failure is a warning:
    rollback still finds the store of the folder it runs in."""
    state = install_state(skill_dir)
    if state is None:
        return
    line = {'at': (now or datetime.now(timezone.utc)).isoformat(timespec='seconds'),
            'store': Path(database).resolve().as_posix(), 'from': found, 'to': store.SCHEMA_VERSION,
            'backup': Path(backup).resolve().as_posix(), 'machine': socket.gethostname().lower()}
    try:
        with (state / LOG_NAME).open('a', encoding='utf-8', newline='\n') as log:
            log.write(json.dumps(line, ensure_ascii=False) + '\n')
    except OSError as error:
        print(f'sessions.db: upgrade not recorded in {LOG_NAME} ({error}); sinter.py rollback may miss this store',
              file=sys.stderr)
