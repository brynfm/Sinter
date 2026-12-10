"""Migrate's close (spec M9 (c), F9, R5): `migrate --end` takes the files as they are now as the end state again,
never silently: the listing against the current end.json first, one typed yes to absorb it (refused without a
terminal; --accept-loss skips it), end.json written, then clean. `migrate --clean`, per stamp folder: the live stamp
(the one the new state folders' `.migrated` names), CLEAN_AFTER_DAYS after its own end.json, no rollback started and
no install pending -> its stamp folder moved into CLEANING_DIR first (out of every rollback's reach), then the old
state folders its marker names, then the moved folder; a finished rollback's stamp -> its folder only, days from
the finish; any other stamp left, one line. Plain `rollback` refuses the migration install
(refuse_migration_install). Roots from `env` only. No backup tool walks <claude> (T10b Step 0): nothing to skip."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path

from sinterlib import config
from sinterlib import migrate_plan as plan_side
from sinterlib import migrate_rollback as rollback_side
from sinterlib.config import Refusal, config_dir
from sinterlib.migrate import PENDING_FILE
from sinterlib.migrate_plan import REHEARSAL_LINE, ROLLBACK_FILE, Refused
from sinterlib.migrate_store import (
    CLEANING_DIR, END_FILE, INSTALLED_FILE, RECORD_FILE, CreatedList, NewDirs, Record, SavedSet, format_listed, listing,
    read_end, read_saved, stamp_folders, verb_restored, write_end)
from sinterlib.old_names import MIGRATED_MARK, MIGRATION_DIR, NEW_INSTALLER, NEW_STATE, OLD_STATE

CLEAN_AFTER_DAYS = 14  # R5: from a live stamp's own end.json, or a rolled-back stamp's rollback finish
CLEAN_FAILED = 'could not remove'  # a clean line starting so = a removal failed: the next clean tries again
DEFAULT_STAMP = 'stamp {stamp}: the last used (another: `migrate --end --stamp <stamp>`)'


def _json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _marker_stamp(new: Path) -> str | None:
    """The stamp id a new state folder's `.migrated` holds (M4.2), when it reads as a stamp folder name."""
    try:
        stamp = (new / MIGRATED_MARK).read_text(encoding='utf-8').strip()
    except OSError:
        return None
    return stamp if plan_side.STAMP_TEXT.fullmatch(stamp) and not stamp.endswith('.') else None


# --- --end (M9 (c), F9) ---

def _not_ended(stamp_dir: Path | None) -> str | None:
    if stamp_dir is None or not (stamp_dir / RECORD_FILE).is_file():
        return f'no migration record{"" if stamp_dir is None else f" in {stamp_dir}"}: nothing to end'
    if (stamp_dir / ROLLBACK_FILE).exists():
        return f'{stamp_dir}: its rollback started: nothing to end'
    if Record(stamp_dir).half_run() or read_end(stamp_dir) is None:
        return (f'{stamp_dir}: the migration stopped half way: run `migrate --rollback {stamp_dir.name}`, then start '
                'over')
    return None


def _outside(stamp_dir: Path, saved: SavedSet, rehearse: Path) -> list[str]:
    """A rehearsal: end.json's folder and every root the listing walks under DIR (a copied stamp names others)."""
    paths = [stamp_dir, *(Path(key) for key in saved.files), *CreatedList(stamp_dir).paths(),
             *NewDirs(stamp_dir).paths()]
    folder = rehearse.resolve()
    return [f'rehearsal: {path} (read or written by --end) is not under {folder}'
            for path in plan_side._dedupe(paths) if not plan_side._under(path, folder)]


def migrate_end(env: Mapping[str, str], checkout: Path, stamp: str | None, check_only: bool, accept_loss: bool,
                confirm: Callable[[str], str], rehearse: Path | None = None, now=None) -> int:
    """0 = end.json written (or, under check_only, the listing printed); 1 = refused or declined, end.json unchanged;
    2 = end.json could not be written. Under check_only stdout = [REHEARSAL_LINE], `LISTED n`, n path lines (M6)."""
    info = sys.stderr if check_only else sys.stdout
    now = now or datetime.now()

    def say(line: str) -> None:
        print(line, file=info)

    def refused(lines: list[str]) -> int:
        say('Refused, nothing changed:')
        for line in lines:
            say(f'  - {line}')
        return 1

    stamp_dir, problem = rollback_side._stamp_dir(env, stamp)
    if problem:
        return refused([problem])
    saved = (read_saved(stamp_dir) if stamp_dir is not None else None) or SavedSet(stamp_dir, {})
    if rehearse is not None:
        print(REHEARSAL_LINE.format(dir=rehearse.resolve()))
    if not stamp and stamp_dir is not None:  # M-8 default: the last used stamp, named (stderr under --check)
        say(DEFAULT_STAMP.format(stamp=stamp_dir.name))
    if rehearse is not None:
        lines = plan_side.rehearse_refusals(env, checkout, plan_side.record_roots(env), rehearse,
                                            plan_side.real_roots())
        if not lines and stamp_dir is not None:
            lines = _outside(stamp_dir, saved, rehearse)
        if lines:
            return refused(lines)
    lines = plan_side.quiet_refusals(env, rollback_side._states(env, stamp_dir), rehearse)  # M1
    problem = None if lines else _not_ended(stamp_dir)
    if lines or problem:
        return refused(lines or [problem])
    created, new_dirs, skip = CreatedList(stamp_dir), NewDirs(stamp_dir).paths(), verb_restored(saved)
    listed = listing(saved, created, new_dirs, read_end(stamp_dir), skip)
    if check_only:
        print(format_listed(listed))
        return 0
    if listed and not accept_loss:
        if not rollback_side.STDIN_IS_TTY():
            return refused([f'{len(listed)} file(s) changed since the migration ended and no terminal can take a '
                            f'typed {rollback_side.YES_WORD}: see them with --end --check, take them with '
                            '--end --accept-loss'])
        prompt = '\n'.join([f'These {len(listed)} file(s) changed since the migration ended; once taken as the end '
                            'state a rollback loses them without listing them again:',
                            *(f'  - {path}' for path in listed), f'Type {rollback_side.YES_WORD} to go on: '])
        if confirm(prompt).strip() != rollback_side.YES_WORD:
            say('declined: end.json unchanged')
            return 1
    try:
        end = write_end(stamp_dir, saved, created, new_dirs, skip, now)
    except (OSError, ValueError) as error:
        say(f'end.json not written: {type(error).__name__}: {error}')
        return 2
    say(f'end: {stamp_dir / END_FILE} holds the {len(end.hashes)} file(s) as they are now')
    try:
        lines = migrate_clean(env, now, rehearse)  # M9 (c): success calls clean (R5)
    except Refused as outside:
        lines = outside.lines
    for line in lines:
        say(line)
    return 0


# --- --clean (R5) ---

def _parents(env: Mapping[str, str]) -> list[Path]:
    """Every state folder parent: the <claude> parents, ~/.gemini, the local root (as plan_side.state_folders)."""
    return plan_side._dedupe([*plan_side.claude_parents(env), plan_side.gemini_root(env), plan_side.local_root(env)])


def _time(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


def _when(start: datetime | None, now, paths: list[Path], what: str) -> tuple[list[Path], str]:
    if start is None:
        return [], f'left {what}: its time cannot be read'
    due = start + timedelta(days=CLEAN_AFTER_DAYS)
    try:
        ready = now >= due
    except TypeError:  # one time with a zone, one without
        return [], f'left {what}: its time {start.isoformat()} cannot be compared with now'
    return (paths, '') if ready else ([], f'kept {what} until {due.isoformat(timespec="seconds")}')


def _pending(stamp_dir: Path) -> list[str]:
    """The harnesses PENDING_FILE lists (as migrate_install reads it; unreadable = none)."""
    listed = (_json(stamp_dir / PENDING_FILE) or {}).get('harnesses')
    return [each for each in listed if isinstance(each, str)] if isinstance(listed, list) else []


def _judge(stamp_dir: Path, olds: list[Path] | None, now) -> tuple[list[Path], str]:
    """(paths to remove: old state folders first, the stamp folder last; [] = none now) and the line when none."""
    rollback = _json(stamp_dir / ROLLBACK_FILE)
    if rollback is not None or (stamp_dir / ROLLBACK_FILE).exists():
        finished = (rollback or {}).get('finished')
        if not finished:
            return [], (f'left {stamp_dir}: its rollback is open: finish it with `migrate --rollback '
                        f'{stamp_dir.name}`')
        return _when(_time(finished), now, [stamp_dir], f'{stamp_dir} (rolled back)')
    if olds is None:
        return [], f'left {stamp_dir}: no new state folder names it in {MIGRATED_MARK}'
    end = read_end(stamp_dir)
    if Record(stamp_dir).half_run() or end is None:
        return [], (f'left {stamp_dir}: the migration stopped half way: run `migrate --rollback {stamp_dir.name}`, '
                    'then start over')
    pending = _pending(stamp_dir)
    if pending:  # review N3: plain rollback's guard (migration_install) reads this stamp until each install ran
        return [], (f'left {stamp_dir} and the old state folders it replaced: install pending for '
                    f'{", ".join(pending)}; run each install first')
    return _when(_time(end.time), now, [*(old for old in olds if old.exists()), stamp_dir],
                 f'{stamp_dir} and the old state folders it replaced')


def _linked(paths: list[Path]) -> list[str]:
    """A link or junction is never removed through: its line, the first one only; rmtree refuses a top-level one
    anyway (3.8+ treats a junction as a link), this gives the clear line and keeps the stamp in reach."""
    return [f'left {path}: a link; remove it by hand (the stamp folder stays until then)'
            for path in paths if config.is_link(path)][:1]


def _remove(paths: list[Path]) -> list[str]:
    """Old state folders first, the moved stamp folder last; stops at the first failure (the moved folder then stays
    under CLEANING_DIR: the next clean finishes it). A path gone already counts as removed (M-3)."""
    lines = []
    for path in paths:
        linked = _linked([path])
        if linked:
            return lines + linked
        try:
            shutil.rmtree(path)
        except OSError as error:
            if isinstance(error, FileNotFoundError) and not path.exists():
                lines.append(f'removed {path} (gone already)')
                continue
            return lines + [f'{CLEAN_FAILED} {path}: {type(error).__name__}: {error}; the next clean tries again']
        lines.append(f'removed {path}')
    return lines


def _clean_stamp(stamp_dir: Path, olds: list[Path] | None, now, cleaning: Path) -> list[str]:
    """One due stamp (C-1): judged again (rollback.json still absent, or its rollback still finished), then ONE
    rename into CLEANING_DIR takes it out of every stamp reader's reach before anything is removed."""
    paths, line = _judge(stamp_dir, olds, now)
    if not paths:
        return [line]
    linked = _linked(paths)
    if linked:
        return linked
    moved = cleaning / stamp_dir.name
    try:
        cleaning.mkdir(exist_ok=True)
        os.rename(stamp_dir, moved)
    except OSError as error:
        return [f'{CLEAN_FAILED} {stamp_dir}: {type(error).__name__}: {error}; nothing removed, the next clean tries '
                'again']
    return _remove([*paths[:-1], moved])


def _started(moved: Path, folder: Path, olds: dict[str, list[Path]]) -> list[Path]:
    """A stamp folder an earlier clean moved: the old folders the markers name, then itself. A stamp folder of that
    name back in reach (the name reused) owns those markers: then the moved folder alone."""
    named = [] if (folder / moved.name).exists() else olds.get(moved.name, [])
    return [*(old for old in named if old.exists()), moved]


def migrate_clean(env: Mapping[str, str], now, rehearse: Path | None = None) -> list[str]:
    """R5, per stamp folder under <claude>/MIGRATION_DIR: one line each (removed, kept until, left). First finishes
    what an earlier clean left under CLEANING_DIR: the old folders the markers name, then the moved folder. A rehearsal
    refusal raises Refused before any removal (R3 M-4)."""
    if rehearse is not None:  # clean reads no checkout: DIR stands in for it
        refusals = plan_side.rehearse_refusals(env, rehearse, plan_side.record_roots(env), rehearse,
                                               plan_side.real_roots())
        if refusals:
            raise Refused(refusals)
    folder = config_dir(env) / MIGRATION_DIR
    if not folder.is_dir():
        return []
    olds: dict[str, list[Path]] = {}
    for parent in _parents(env):
        stamp = _marker_stamp(parent / NEW_STATE)
        if stamp is not None:
            olds.setdefault(stamp, []).append(parent / OLD_STATE)
    cleaning = folder / CLEANING_DIR
    started = [_started(moved, folder, olds) for moved in stamp_folders(cleaning)]
    judged = [(stamp_dir, *_judge(stamp_dir, olds.get(stamp_dir.name), now)) for stamp_dir in stamp_folders(folder)]
    if rehearse is not None:
        removed = [path for paths in started for path in paths] + [path for _, paths, _ in judged for path in paths]
        outside = [f'rehearsal: {path} (removed by --clean) is not under {rehearse.resolve()}'
                   for path in removed if not plan_side._under(path, rehearse.resolve())]
        if outside:
            raise Refused(outside)
    lines = []
    for paths in started:
        lines += _remove(paths)
    for stamp_dir, paths, line in judged:
        lines += _clean_stamp(stamp_dir, olds.get(stamp_dir.name), now, cleaning) if paths else [line]
    with contextlib.suppress(OSError):
        cleaning.rmdir()  # only when empty: what is left there, the next clean finishes
    return lines


# --- plain rollback (M6) ---

def refuse_open_rollback(root: Path) -> None:
    """Plain `rollback`: raises Refusal while any migrate rollback is open (its markers phase put the resolver on the
    old record, so the manifest check cannot see it; review T10a). `root` = migrate's own (config.config_dir)."""
    for stamp_dir in stamp_folders(root / MIGRATION_DIR):
        if (stamp_dir / ROLLBACK_FILE).exists() and not ((_json(stamp_dir / ROLLBACK_FILE) or {}).get('finished')):
            raise Refusal(f'A migration rollback is open ({stamp_dir}): finish it with {NEW_INSTALLER} migrate '
                          f'--rollback {stamp_dir.name}. Nothing was written.')


def refuse_migration_install(root: Path, data: Path, manifest: dict, harness: str) -> None:
    """Plain `rollback` for `harness` (state under `data`): raises Refusal naming `migrate --rollback` while
    migration_install finds one. Else returns."""
    found = migration_install(root, data, manifest, harness)
    if found is not None:
        stamp_dir, what = found
        raise Refusal(f'A migration made the last change here ({stamp_dir}; {what}): undo it with '
                      f'{NEW_INSTALLER} migrate --rollback {stamp_dir.name}. Nothing was written.')


def migration_install(root: Path, data: Path, manifest: dict, harness: str) -> tuple[Path, str] | None:
    """(stamp folder, why) when only `migrate --rollback` undoes `manifest`'s install: the migration the new state
    folder's marker names can be undone (its stamp folder under migrate's own `root` holds its record) and that
    harness's install is pending or is the newest manifest (it starts from the old record's commit). Else None."""
    stamp = _marker_stamp(data / NEW_STATE)
    stamp_dir = root / MIGRATION_DIR / stamp if stamp else None
    if stamp_dir is None or not (stamp_dir / RECORD_FILE).is_file():
        return None
    harnesses = (_json(stamp_dir / PENDING_FILE) or {}).get('harnesses')
    pending = isinstance(harnesses, list) and harness in harnesses
    old_commit = (_json(data / OLD_STATE / INSTALLED_FILE) or {}).get('commit')
    if pending or (old_commit and manifest.get('from_commit') == old_commit):
        return stamp_dir, 'its install has not run yet' if pending else 'the newest install here is its install'
    return None


# --- the command line ---

def run_cli(args, env: Mapping[str, str], checkout: Path, now) -> int:
    """`migrate --end [--check | --accept-loss] [--stamp ID]` and `migrate --clean`, each with [--rehearse DIR]."""
    rehearse = Path(args.rehearse) if args.rehearse is not None else None
    if args.end:
        if args.apply or args.clean or args.rollback is not None or args.moved_from:
            print('migrate: --end goes alone (with --check, --accept-loss or --stamp); nothing done')
            return 1
        return migrate_end(env, checkout, args.stamp, args.check, args.accept_loss, rollback_side.ask, rehearse,
                           now=now)
    if args.apply or args.rollback is not None or args.moved_from or args.check or args.accept_loss or args.stamp:
        print('migrate: --clean goes alone (every stamp folder, no --stamp); nothing done')
        return 1
    if rehearse is not None:
        print(REHEARSAL_LINE.format(dir=rehearse.resolve()))
    try:
        lines = migrate_clean(env, now, rehearse)
    except Refused as refused:
        print('Refused, nothing changed:')
        for line in refused.lines:
            print(f'  - {line}')
        return 1
    for line in lines:
        print(line)
    return 2 if any(line.startswith(CLEAN_FAILED) for line in lines) else 0
