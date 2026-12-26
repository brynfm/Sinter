"""Putting a session store back to the backup its rolled-back code can open (j727 D2), and `sinter.py restore-stores`
(D5). Per store, in order: drain writers, copy the store aside, check nothing wrote since, restore, verify. A refused
or failed step leaves the store as it was; each outcome is printed. Every open outside the restore is `mode=ro`."""
import contextlib
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import store_scan as scan
from sinterlib.config import Refusal, posix

RESTORE_SECONDS = 30  # the restore's deadline; CPython retries a busy backup forever without one
JOIN_SECONDS = 5  # after the deadline: how long the restore thread gets to stop
ASIDE_TRIES = 2  # D2.5: a write between aside and restore -> drain and aside once more, then give up
STOP_FIRST = ('Before restoring: stop started runners and Pi sessions of these projects (a process still running the '
              'newer code writes to the store; a write after its aside copy is in neither).')
COMMAND = 'sinter.py restore-stores --apply'
RESTORED, UNTOUCHED, CHECK = 'restored', 'untouched', 'check'  # UNTOUCHED: refused for a reason a retry may clear
# RR27-F1: apply output names the stop and its reason in one line, never the whole STOP_FIRST again
RETRY = (f'Stop the runners and Pi sessions of these projects first (a write during the restore blocks it); '
         f'then: {COMMAND}')
NOT_STARTED, COPIED, UNKNOWN = 'not started', 'copied', 'unknown'  # how far the restore thread got
REFUSED = 'refused'  # RR27-F2: an explicit refusal before any copy; any other NOT_STARTED reads the store after


class Untouched(Exception):
    """A step refused: the store is as it was."""


class Late(Exception):
    """The deadline passed inside a backup: its progress callback aborts the copy."""


def _deadline(seconds: float):
    end = time.monotonic() + seconds

    def progress(status, remaining, total):
        if time.monotonic() > end:
            raise Late()
    return progress


def _drain(store: Path) -> None:
    """D2.3: a write already in flight finishes first (BEGIN IMMEDIATE taken and released)."""
    if not store.is_file():
        raise Untouched('it is gone since the survey')
    try:
        if (journal := scan.foreign_journal(store)) is not None:
            raise Untouched(f'{posix(journal)} was not written by Sinter: move it aside, then run this again')
        conn = scan.read_only(store, mode='rw')  # rw: a store gone since the survey is never made empty
        guard = scan.guard(store)
        try:
            guard.begin(conn)
            if not guard.end(conn):
                raise sqlite3.OperationalError('a reader held on')
        finally:
            guard.close()
            if not conn.in_transaction:  # else the guard holds it
                conn.close()
    except OSError as error:
        raise Untouched(f'its journal could not be read ({error})') from None
    except scan.journal_refused() as error:
        raise Untouched(str(error)) from None
    except sqlite3.Error as error:
        raise Untouched(f'a writer held it past {scan.BUSY_SECONDS} s ({error})') from None


def _aside_name(store: Path, version: int, now: datetime) -> Path:
    base = store.parent / 'backup' / f'rolled-back-v{version}-{now.strftime("%Y-%m-%d_%H%M%S")}.db'
    target, number = base, 0
    while any(os.path.lexists(str(target) + part) for part in ('', '.partial', '-journal', '-wal')):
        number += 1
        target = base.with_name(f'{base.stem}-{number:04d}.db')
    return target


def _take_aside(store: Path, version: int, now: datetime) -> Path:
    """D2.4: an idle reader copies the store to <aside>.partial (made exclusively), checked, then renamed."""
    target = _aside_name(store, version, now)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial, made = target.with_name(target.name + '.partial'), False
    try:
        partial.open('xb').close()
        made = True
        reader = scan.read_only(store)
        try:
            copy, guard = sqlite3.connect(partial, isolation_level=None), scan.guard(partial)
            try:
                guard.keep_copy(copy)
                reader.backup(copy, pages=-1, progress=_deadline(RESTORE_SECONDS))
                good = (copy.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
                        and copy.execute('PRAGMA user_version').fetchone()[0] == version)
            finally:
                guard.close()
                copy.close()
        finally:
            reader.close()
        if not good:
            raise Untouched('its aside copy failed the check')
        if os.path.lexists(target):
            raise Untouched(f'the aside name was taken meanwhile: {posix(target)}')
        os.replace(partial, target)
        return target
    except (OSError, sqlite3.Error, Late) as error:
        raise Untouched(f'the aside copy failed ({type(error).__name__}: {error})') from None
    finally:
        if made:
            with contextlib.suppress(OSError):
                partial.unlink()


def _restore(backup: Path, store: Path, counter: bytes) -> tuple[str, str | None]:
    """D2.5: the backup copied over the live store by the backup API, in a thread with a deadline: (how far it got,
    the error). `counter`: the store's change counter at its aside, checked once more just before the copy. The caller
    reads the real state after (step 6): never assumed from this result."""
    outcome: dict = {'phase': NOT_STARTED}
    try:
        source = scan.read_only(backup, check_same_thread=False)
    except sqlite3.Error as error:
        return REFUSED, f'its backup did not open ({error})'
    try:
        live = scan.read_only(store, mode='rw', check_same_thread=False)
    except sqlite3.Error as error:
        source.close()
        return NOT_STARTED, f'the store did not open ({error})'

    def work():
        guard = scan.guard(store)
        try:
            mode = guard.delete_mode(live)
            if mode != 'delete':
                outcome['phase'], outcome['error'] = REFUSED, f'its journal stays {mode}'
                return
            def writes_seen() -> int:  # by others; asked through `live`: a second handle on the file would drop its lock
                return live.execute('PRAGMA data_version').fetchone()[0]

            seen = guard.take(live, writes_seen)
            is_moved = scan.change_counter(store) != counter
            if not is_moved:
                try:
                    guard.keep(live)  # waits for a writer, whose rows no aside copy has
                except sqlite3.OperationalError as error:
                    outcome['phase'], outcome['error'] = REFUSED, f'it could not be locked ({error})'
                    return
                is_moved = writes_seen() != seen
            if is_moved:
                outcome['phase'], outcome['error'] = REFUSED, 'a write came after its aside copy'
                return
            outcome['phase'] = COPIED
            source.backup(live, pages=-1, progress=_deadline(RESTORE_SECONDS))
        except Late:
            outcome['error'] = f'not done in {RESTORE_SECONDS} s'
        except BaseException as error:  # noqa: BLE001 - reported; the state is read after
            outcome['error'] = f'{type(error).__name__}: {error}'
        finally:
            guard.close()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(RESTORE_SECONDS + JOIN_SECONDS)
    if thread.is_alive():
        live.interrupt()
        thread.join(JOIN_SECONDS)
    if thread.is_alive():
        return UNKNOWN, 'the restore did not stop when interrupted'
    source.close()
    if not live.in_transaction:  # else the guard holds it
        live.close()
    return outcome['phase'], outcome.get('error')


def _span(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    return f'{minutes // 60} h {minutes % 60} min' if minutes >= 60 else f'{minutes} min'


def restore_one(store: scan.Store, now: datetime) -> tuple[str, list[str]]:
    """D2 for one listed store with a backup: (RESTORED or 'untouched'/'check', lines)."""
    where = posix(store.path)
    kept: Path | None = None
    try:
        for attempt in range(ASIDE_TRIES):
            _drain(store.path)
            before = scan.change_counter(store.path)
            fresh = _take_aside(store.path, store.version, now)
            if kept is not None:
                with contextlib.suppress(OSError):
                    kept.unlink()  # its later aside holds all of it
            kept = fresh
            if before is not None and scan.change_counter(store.path) == before:
                break  # nothing wrote since the aside began; the restore checks once more just before its copy
        else:
            raise Untouched('writers still running: it changed after its aside copy twice')
    except Untouched as reason:
        if kept is not None:
            with contextlib.suppress(OSError):
                kept.unlink()  # the store still holds all of it
        return UNTOUCHED, [f'  store {where}: left as it is: {reason}']
    phase, error = _restore(store.backup, store.path, before)
    if phase == UNKNOWN:  # the copy may still finish in this process: never read as settled
        return CHECK, [f'  store {where}: CHECK IT after this command ends: {error}, so a restore may still be '
                       f'running; the store as it was is in {posix(kept)}']
    if phase == REFUSED:
        with contextlib.suppress(OSError):
            kept.unlink()  # refused before any copy: the store still holds all of it
        return UNTOUCHED, [f'  store {where}: left as it is: {error}']
    found = scan.version_of(store.path)
    clean = found is not None and scan.checked(store.path, 'integrity_check')
    window = _span(scan.mtime(kept) - scan.mtime(store.backup))
    if found == store.backup_version and clean:
        return RESTORED, [f'  store {where}: restored, schema {store.version} -> {found} from backup/{store.backup.name};'
                          f' its writes since that backup ({window} before the aside) are only in the aside copy '
                          f'{posix(kept)}']
    if found == store.version and clean:
        return UNTOUCHED, [f'  store {where}: left as it is ({error or "unchanged"}); aside copy {posix(kept)}']
    return CHECK, [f'  store {where}: CHECK IT: schema now {found}, integrity {"ok" if clean else "not ok"}'
                     f'{f" ({error})" if error else ""}; the store as it was is in {posix(kept)}']


def restore_all(stores: list, target: int, now: datetime, include_elsewhere: bool) -> tuple[list[str], bool]:
    """Each listed store restored or named: (lines, every one restored). A store left for a reason a retry may clear
    adds the next step (RETRY) at the end."""
    lines, every, retry = [], True, False
    for store in stores:
        if store.version is None or store.backup is None:
            lines.append(scan.store_line(store, target))
            every = False
        elif store.elsewhere and not include_elsewhere:
            lines.append(f'  store {posix(store.path)}: left as it is: no local upgrade record, may be upgraded '
                         f'elsewhere; restoring loses those writes: add --include-elsewhere to restore it')
            every = False
        else:
            outcome, more = restore_one(store, now)
            lines += more
            every = every and outcome == RESTORED
            retry = retry or outcome == UNTOUCHED
    return lines + ([RETRY] if retry else []), every


def plan_lines(stores: list, target: int, label: str) -> list[str]:
    if not stores:
        return []
    return ([f'Session stores newer than schema {target} ({label}), which that code refuses:']
            + [scan.store_line(store, target) for store in stores] + [STOP_FIRST])


def installed_target(claude: Path) -> tuple[int | None, str]:
    path = claude / scan.STORE_ITEM
    try:
        data = path.read_bytes()
    except OSError:
        return None, posix(path)
    return scan.schema_in(data), f'the installed {posix(path)}'


def main(claude: Path, data: Path, apply: bool, include_elsewhere: bool, now: datetime) -> tuple[list[str], bool]:
    """`sinter.py restore-stores [--apply] [--include-elsewhere]`: stores only, against the installed code.
    (lines, failed)."""
    stopped = applying.stopped_rollback(data)
    if stopped is not None:
        raise Refusal(f'A rollback stopped part way ({posix(stopped)}): finish it first with sinter.py rollback '
                      f'--apply. Nothing was written.')
    target, label = installed_target(claude)
    if target is None:
        raise Refusal(f'Cannot read the schema the installed sessions code knows ({label}). Nothing was written.')
    stores = scan.survey(data, target)
    if not stores:
        return [f'No session store here is newer than schema {target} ({label}): nothing to restore.'], False
    if not apply:
        flag = ' --include-elsewhere' if any(store.elsewhere for store in stores) else ''
        return plan_lines(stores, target, label) + [f'Restore them: {COMMAND}{flag}'], False
    lines, every = restore_all(stores, target, now, include_elsewhere)
    return [f'Session stores against schema {target} ({label}):'] + lines, not every


def redo_lines(data: Path) -> list[str]:
    """D5: a redo puts the newer code back; the writes in each aside copy are not merged back."""
    return [f'  not merged back; kept at {posix(path)}' for path in scan.asides(data)]
