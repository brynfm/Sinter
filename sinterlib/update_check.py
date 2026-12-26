"""`sinter.py update --check`: the background check the board reads. Runs update.classify (no refusing guards, no
record check: a dirty tree still learns of an update) and writes its finding to a cache. Fetches into the private
incoming namespace only: never moves a branch, never writes refs/remotes/*. Exit 0 always: a detached runner has no
one to read a failure, and a failed check keeps the old cache."""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sinterlib import config, plan, proven, roots, update
from sinterlib.update_notice import CACHE

# Once a day (owner: check rarely). The extension's CHECK_MAX_AGE_HOURS (sinterUpdate.ts) equals it, pinned by
# mods/sinter-extension/test/extension.test.js; under 24 so its daily tick never finds the last cache still fresh.
DAILY_MAX_AGE_HOURS = 23
CHECK_LOCK, APPLY_LOCK = 'update-check.lock', 'update-apply.lock'
STALE_LOCK_SECONDS = 600  # a lock this old was left by a check that died: taken over
STALE_APPLY_SECONDS = 1800  # update --apply's lock: an apply and its install end well inside this


def _state_folder(env) -> Path:
    return plan.record_path(roots.work_root(env)).parent  # the install record's folder: one source for its name


def cache_path(env) -> Path:
    return _state_folder(env) / CACHE


def lock_path(env) -> Path:
    return _state_folder(env) / CHECK_LOCK


def apply_lock_path(env) -> Path:
    return _state_folder(env) / APPLY_LOCK


def take_apply_lock(env, now: datetime) -> Path | None:
    """update --apply's lock, beside the check's; None when another apply holds it. OSError: it cannot be made."""
    lock = apply_lock_path(env)
    lock.parent.mkdir(parents=True, exist_ok=True)
    return lock if take_lock(lock, now, STALE_APPLY_SECONDS) else None


def _same_path(one, other) -> bool:
    return os.path.normcase(str(Path(one).resolve())) == os.path.normcase(str(Path(other).resolve()))


def _fresh(path: Path, clone: Path, now: datetime, max_age_hours: float) -> bool:
    """The cache was checked for this clone under max_age_hours ago. Unreadable, future-dated or another clone's: stale."""
    try:
        cached = json.loads(path.read_text(encoding='utf-8'))
        checked = datetime.fromisoformat(cached['checked'])
        same_clone = _same_path(cached['clone'], clone)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if checked.tzinfo is None:
        return False
    age = now - checked
    return same_clone and timedelta(0) <= age < timedelta(hours=max_age_hours)


def take_lock(lock: Path, now: datetime, stale_seconds: float = STALE_LOCK_SECONDS) -> bool:
    """Create the lock exclusively. Held under stale_seconds -> False; older -> unlink and try once more (another
    run winning that race, or a program holding the old one -> False). OSError when it cannot be made."""
    for attempt in range(2):
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if attempt:
                return False
            try:
                if now.timestamp() - lock.stat().st_mtime < stale_seconds:
                    return False
                lock.unlink()
            except FileNotFoundError:
                pass  # released meanwhile: try once more
            except PermissionError:
                return False
            continue
        try:
            os.write(handle, f'{os.getpid()}\n'.encode('ascii'))
        finally:
            os.close(handle)
        return True
    return False


def _write(path: Path, data: dict) -> None:
    """Whole file to a uniquely named temp file beside it, then os.replace. Replace errors swallowed: the old cache
    stays and the temp file goes."""
    temp = path.with_name(f'{path.stem}.{os.getpid()}.{uuid.uuid4().hex}.tmp')
    try:
        with open(temp, 'x', encoding='utf-8') as handle:
            handle.write(json.dumps(data, indent=2) + '\n')
        os.replace(temp, path)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass


def _finding(clone: Path, env, now: datetime) -> dict:
    situation = update.classify(clone, env)
    return {'checked': now.isoformat(timespec='seconds'), 'clone': config.posix(clone), 'head': situation.head,
            'target_branch': situation.target_branch, 'target': situation.target, 'class': situation.kind,
            'incoming': situation.incoming_count}


def check(clone: Path, env, now: datetime, max_age_hours: float = DAILY_MAX_AGE_HOURS) -> int:
    """Fresh cache -> 0 at once; not a clone's own top folder -> 0, no git network call, no cache (git would walk up
    into an enclosing repository); else, under the lock, classify and write the cache. 0 always."""
    now = now.astimezone(timezone.utc)  # a naive now is local time
    path, lock = cache_path(env), lock_path(env)
    if _fresh(path, clone, now, max_age_hours):
        return 0
    if proven.own_commits(clone, 'HEAD^{commit}') is None:
        print(f'update check: {config.posix(clone)} is not a git clone of Sinter; nothing checked.', file=sys.stderr)
        return 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not take_lock(lock, now):
            return 0
    except OSError as error:
        print(f'update check: its lock {config.posix(lock)} could not be made ({error.strerror or error}); nothing '
              'checked.', file=sys.stderr)
        return 0
    try:
        if not _fresh(path, clone, now, max_age_hours):  # another check may have finished between the read and the lock
            _write(path, _finding(clone, env, now))
    except config.Refusal as refusal:  # unreachable origin, no main, not a clone: the old cache stays
        print(f'update check: {refusal}', file=sys.stderr)
    except Exception as error:  # noqa: BLE001  a detached check never ends in a traceback; the old cache stays
        print(f'update check could not finish: {type(error).__name__}: {error}', file=sys.stderr)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass
    return 0
