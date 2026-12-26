"""merge --apply (j219, spec 2026-11-30 M1 apply order, M5 writes, M9 snapshot and undo, M10 proof, Rev 2.1 rulings):
the plan again and its id; the snapshot (database copy, file pre-images, manifest) before any write; one claimed write
transaction holding the folds, the merged note, the coordinator's data once, the record and the proof, rolled back on
any failure; the commit; then each file compared byte for byte with the plan and written whole; the dashboard's
entries for the sources dropped. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import errno
import hashlib
import json
import os
import shutil
import stat
import tempfile
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path

import sessions_role_work as work
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (AGREEMENT, command_word, config_root, DATABASE, FILES_DIR, _one_line,
                           OPENED_FILE, process_state, Refusal, REOPEN_FILE, SEEN_FILE, _stamp)
from sessions_transcript import find_transcript, read_title
from sessions_files import _claim, _reading, _writing, write_atomic
from sessions_coordination import agreement_lock
from sessions_directory import build_directory, Caller, Directory, _session_caller
from sessions_harness import short_id
from sessions_merge import _counts, MergePlan, plan_merge, _record_names
from sessions_merge_back import open_records, own_copy
from sessions_merge_files import FileChange, not_tracked, not_tracked_lines
from sessions_merge_fold import fold_source
from sessions_merge_marks import COPY_KEY, recorded, take, Taken
from sessions_merge_proof import db_proof
from sessions_merge_text import ALREADY, first_prompt, read_facts, SNAPSHOT_STAMP
from sessions_own_folder import is_linked, own_folder, refuse_linked, refuse_outside

PLAN_CHANGED = 'plan changed since the dry run: run the dry run again'
SNAPSHOT_FAILED = 'snapshot failed, nothing written: {error}'
NOT_ITS_OWN = ('merge {number} names a database copy that is no file of the backup folder ({name}): no file is '
               'written, as its earlier text would be saved there')
ROLLED_BACK = 'merge rolled back, nothing written:'
MERGED = 'merged {sources} into {new}:'
NOTHING_LEFT = 'no file left to write'
CHANGED = 'not written, changed since the plan: {path}'
NOT_WRITTEN = 'not written: {path} ({error})'
RERUN = 'run the dry run again for the files left before /rename, then apply its plan: {command}'
SOURCE_WORD = '<its id>'  # an already merged source no record holds an id of: named in ALREADY above
SPACE_WORD = '<space>'  # `--space` that is no bare word (spaces have no id form): SPACE_NAMED says it apart
SPACE_NAMED = '  <space> stands for the space {space}'
MANIFEST_FAILED = 'manifest.json not updated ({error}): its post hashes are missing; undo goes by its planned ones'
PROMPT = 'first prompt, for a fresh window named {new}:'
RENAME = '/rename {new}'
OLDER = 'the snapshot can be a moment older than the {state}'
UNDO = 'undo: sessions.py merge --undo {number} (a dry run; work done since stays)'
UNDO_BY_HAND = 'undo: no record of this merge can be read: by hand, as merge.md says under Undo'
UNDO_FILES = '  it writes no file: their text before the merge is in {folder}/ (manifest.json lists them)'
RENAMES_KEPT = ("     {path}: taken after the first apply wrote it and another session edited it (renames_kept): "
                "copying it back keeps that apply's renames")
COMMIT = 'commit the changed files (the merge commits none):'
MANIFEST = 'manifest.json'
BACKUP = 'backup'


@dataclasses.dataclass(frozen=True)
class _Snapshot:
    database: Path  # the database copy; a re-run: the first apply's
    folder: Path  # the file pre-images and manifest.json beside it
    made: tuple[Path, ...]  # what this run made: removed when the merge rolls back (it then wrote nothing)
    taken: Taken | None = None  # its row numbers; None: a re-run, whose record keeps the first apply's


def apply_merge(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace, plan_id: str) -> int:
    """`merge --apply --plan ID` (spec M1 apply order): exit 0; 1 when refused, the plan changed, the snapshot failed,
    the transaction rolled back, or a file was not written (the merge then stands; a re-run writes the rest)."""
    caller = _session_caller(root, env, writes=False)
    directory = build_directory(config_root(env), env, now, state_of=process_state, caller=caller)
    plan = plan_merge(caller, env, now, list(args.sources), args.name, args.note, args.space, directory)
    if plan.refusals or plan.plan_id != plan_id:
        print('\n'.join(['readiness: refused', *(f'  {line}' for line in plan.refusals)] if plan.refusals
                        else [PLAN_CHANGED]))
        return 1
    facts = read_facts(plan, env, directory)
    rerun = bool(plan.already_merged) and not plan.sources
    try:
        snapshot = _record_snapshot(plan) if rerun else _take_snapshot(plan, now)
    except (OSError, Refusal, store.StoreError) as error:
        print(SNAPSHOT_FAILED.format(error=error))
        return 1
    if rerun:
        lines = [ALREADY.format(names=', '.join(plan.already_merged))]
    else:
        folded, failures = _transaction(caller.root, snapshot.made,
                                        lambda conn: _fold(conn, caller, env, now, args, plan_id, snapshot))
        if failures:
            _discard(snapshot.made)
            print('\n'.join([ROLLED_BACK, *(f'  {line}' for line in failures)]))
            return 1
        lines = [MERGED.format(sources=', '.join(source.who.name for source in plan.sources), new=plan.new_name),
                 *(f'  {line}' for line in folded)]
    written, problems = _write_files(caller.root, plan.files.changes, snapshot.folder)
    _quietly(lambda: _drop_dashboard(caller.root, _merged_ids(caller.root, plan.target_id)))
    lines += problems or ([NOTHING_LEFT] if rerun and not written else [])
    if any(not line.startswith('manifest') for line in problems):
        lines += _rerun_lines(facts.script, plan, args.space, directory)
    lines += [PROMPT.format(new=plan.new_name), *first_prompt(plan, facts)]
    transcript = find_transcript(config_root(env), caller.session_id)
    if (read_title(transcript, caller.session_id) if transcript else None) != plan.new_name:
        lines.append(RENAME.format(new=plan.new_name))
    lines += ([] if rerun else [OLDER.format(state='merged state')]) + _undo(caller.root, snapshot) + _commits(caller.root, written)
    print('\n'.join(lines))
    return 1 if any(not line.startswith('manifest') for line in problems) else 0


# -- the snapshot (spec M9) -----------------------------------------------------------------------------------------

def _relative(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return Path('_outside', *path.parts[1:]).as_posix()


def _take_snapshot(plan: MergePlan, now: datetime) -> _Snapshot:
    """The database copied on a connection of its own, no transaction open (`_copy`: partial + quick_check), then each
    planned file's pre-image. A failure removes what this run made and raises: nothing written."""
    backup = own_folder(plan.caller.root, BACKUP)
    name = f'pre-merge-{plan.target_id}-{now.astimezone(timezone.utc).strftime(SNAPSHOT_STAMP)}'
    database, folder, made = backup / f'{name}.db', backup / name, []
    _copy_store(plan.caller.root, database)
    made.append(database)
    try:
        taken = take(database)
        if plan.files.changes:
            folder.mkdir()
            made.append(folder)
            _save_preimages(plan.caller.root, plan.files.changes, folder)
    except BaseException:
        _discard(made)
        raise
    return _Snapshot(database, folder, tuple(made), taken)


def _copy_store(root: Path, target: Path) -> None:
    """The project's database copied to `target` in the backup folder, never over an earlier copy. Refusal: a link there."""
    own_folder(root, BACKUP)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(errno.EEXIST, 'a snapshot of that name exists', str(target))
    conn = store.connect(root / DATABASE)
    try:
        store._copy(conn, target)
    finally:
        conn.close()


def snapshot_refusals(plan: MergePlan) -> list[str]:
    """For the dry run: why no database copy, or on a re-run no file's earlier text, could be saved: --apply's line."""
    try:
        if plan.already_merged and not plan.sources:
            _rerun_place(plan)
        else:
            own_folder(plan.caller.root, BACKUP)
    except (OSError, Refusal, store.StoreError) as error:
        return [SNAPSHOT_FAILED.format(error=error)]
    return []


def _record_snapshot(plan: MergePlan) -> _Snapshot:
    """Re-run (Rev 2.1): no database copy; pre-images of the files still to write into the first apply's folder."""
    snapshot = _rerun_place(plan)
    if plan.files.changes:
        _save_preimages(plan.caller.root, plan.files.changes, snapshot.folder)
    return snapshot


def _rerun_place(plan: MergePlan) -> _Snapshot:
    """Where a re-run saves its pre-images: the folder of the target's merge record holding the already merged
    sources' ids, each `--from` resolved as the planner does (a name or an id start alike). Writes nothing. Refusal:
    the record names a file elsewhere, or a link is on the way."""
    records = _target_records(plan)
    ids = {sid for text in plan.already_merged for sid in _record_names(records, text, {}).ids}
    found = next((record for record in reversed(records) if any(
        sid in ids for source in record.sources for sid in source.get('ids') or ())),
        records[-1] if records else None)
    root = plan.caller.root
    database = own_copy(root, found.snapshot if found is not None and found.snapshot else f'{BACKUP}/pre-merge.db')
    if found is not None and database is None:
        raise Refusal(NOT_ITS_OWN.format(number=found.id, name=_one_line(str(found.snapshot))))
    assert database is not None
    folder = database.with_suffix('')
    for shown in (MANIFEST, *(_relative(root, change.path) for change in plan.files.changes)):
        own_folder(root, BACKUP, folder.name, *Path(shown).parts)  # an image written follows a link
    return _Snapshot(database, folder, ())


def _target_records(plan: MergePlan) -> list[store.MergeRecord]:
    """The target's merge records that still stand, oldest first."""
    with _reading(plan.caller.root) as conn:
        return [record for record in open_records(conn) if record.target == plan.target_id] \
            if conn is not None else []


def _save_preimages(root: Path, changes: list[FileChange], folder: Path) -> None:
    """Each file's text as the plan read it, at its path under the board root; manifest.json: path, pre hash, post
    (None until written), planned (the planned after's hash, saved now: a write whose post never reached the manifest
    still has a hash undo goes by; T9-m8). Re-run: a file whose bytes hash to its entry's post or planned is the first
    apply's write: its image and pre stay, that hash becomes the post (review I2, T9-m8). One never written takes the
    bytes read now, so undo never takes back an edit another session made since; so does one the first apply wrote
    and another session edited since, marked `renames_kept`: the first apply's renames stay in it (T9-m7 ruling)."""
    entries = _manifest(folder)
    for change in changes:
        relative = _relative(root, change.path)
        entry, data = entries.get(relative) or {}, change.before.encode('utf-8')
        now, planned = _sha(data), _sha(change.after.encode('utf-8'))
        if now in {entry.get('post'), entry.get('planned')} - {None}:
            entries[relative] = {**entry, 'post': now, 'planned': planned}
            continue
        image = folder / relative
        refuse_linked(image)  # itself too: _write_bytes follows a link
        image.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes(image, data)
        entries[relative] = {'path': relative, 'pre': now, 'post': None, 'planned': planned,
                             **({'renames_kept': True} if entry.get('post') is not None else {})}
    _write_manifest(folder, entries)


def _write_manifest(folder: Path, entries: dict[str, dict]) -> None:
    write_atomic(folder / MANIFEST, json.dumps(list(entries.values()), indent=1) + '\n')


def _manifest(folder: Path) -> dict[str, dict]:
    try:
        found = json.loads((folder / MANIFEST).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {entry['path']: entry for entry in found if isinstance(entry, dict) and isinstance(entry.get('path'), str)} \
        if isinstance(found, list) else {}


def _discard(made: tuple[Path, ...] | list[Path]) -> None:
    """What this run made, newest first: its merge wrote nothing, so the copy holds nothing the database does not."""
    for path in reversed(list(made)):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                path.unlink()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- the transaction (spec M1 3-4, M3, M10) -------------------------------------------------------------------------

def _transaction(root: Path, made: tuple[Path, ...],
                 write: Callable[[store.Connection], tuple[list[str], list[str]]]) -> tuple[list[str], list[str]]:
    """`write`'s lines and failures (the fold's, the undo's); `made`: the copies taken for it. Committed only with none, else rolled back. A Refusal or ValueError
    (the plan and the rows disagree) is a failure; any other error rolls back and propagates, and an error before the
    commit (busy, disk full) removes the snapshot: its merge did not happen (final review Minor 1)."""
    committed = False
    try:
        _claim(root)
        with _writing(root) as conn:
            try:
                try:
                    with store.classified(conn.path):
                        lines, failures = write(conn)
                except (Refusal, ValueError) as error:
                    lines, failures = [], [str(error)]
                if failures:
                    store.rollback(conn)
                else:
                    store.commit(conn)
                    committed = True
            except BaseException:
                with contextlib.suppress(store.StoreError):
                    store.rollback(conn)
                raise
    except BaseException:
        if not committed:
            _discard(made)
        raise
    return lines, failures


def _fold(conn: store.Connection, caller: Caller, env: Mapping[str, str], now: datetime, args: argparse.Namespace,
          plan_id: str, snapshot: _Snapshot) -> tuple[list[str], list[str]]:
    caller = _session_caller(config_root(env), env, writes=False)  # Claude Code's records read again: a source reopened
    directory = build_directory(config_root(env), env, now, state_of=process_state, caller=caller)
    plan = plan_merge(caller, env, now, list(args.sources), args.name, args.note, args.space, directory)
    if plan.refusals or plan.plan_id != plan_id:  # M2 again on the transaction's rows: a source reopened meanwhile
        return [], plan.refusals or [PLAN_CHANGED]
    rows = [plan.target_id, *(source.session_id for source in plan.sources)]
    before = _counts(conn, rows)  # carried decision 2: inside the transaction, never the dry run's
    stamp, target = _stamp(now), plan.target_id
    conversation = store.conversation_of(conn, target) or caller.session_id  # the row's own id: always resolves
    lines: list[str] = work.keep_apart(conn, rows)
    for source in plan.sources:  # the planner's order: its wait decision and ask renumbering (task 8)
        lines += fold_source(conn, source.session_id, target, stamp, plan.new_name, conversation, source.record, {},
                             party_ids=set(rows), carry_wait=source.carry_wait)
    conn.execute('UPDATE jobs SET owner_name = ? WHERE owner = ? AND closed_at IS NULL AND owner_name IS NOT NULL '
                 'AND owner_name != ?', (plan.new_name, target, plan.new_name))  # carried decision 4: one queue name
    conn.execute('UPDATE sessions SET note = ? WHERE id = ?', (plan.note, target))
    ids = {sid for source in plan.sources for sid in source.record.get('ids') or ()}
    data, failures = _coordinator(conn, ids, conversation, plan.new_name, stamp)
    counts = before if snapshot.taken is None else {**before, COPY_KEY: recorded(conn, target, snapshot.taken)}
    number = store.record_merge(conn, target, plan.new_name, plan.plan_id,
                                _relative((caller.root / DATABASE).parent, snapshot.database), counts,
                                [source.record for source in plan.sources], plan.names, stamp)
    record = next(found for found in store.merge_records(conn) if found.id == number)
    live = {name for sid, name in directory.display.items() if name and sid not in ids and sid not in directory.merged.ids}
    return lines, failures + db_proof(conn, record, before, data, live, known={caller.session_id})


def _coordinator(conn: store.Connection, ids: set[str], conversation: str, new_name: str,
                 stamp: str) -> tuple[dict | None, list[str]]:
    """The coordinator's data read once after every fold: a source's plan items -> the target's id and NEW, its
    triage and released entries dropped; written once (the queue rebuilt from jobs). Carried decision 6: an open
    queued job the rebuild would drop is a failure."""
    data = store.read_coordinator(conn)
    if data is None:
        return None, []
    for item in data['plan'] if isinstance(data.get('plan'), list) else ():
        if isinstance(item, dict) and item.get('sessionId') in ids:
            item.update(sessionId=conversation, name=new_name)
    for part in ('triage', 'released'):
        if isinstance(data.get(part), dict):
            data[part] = {key: value for key, value in data[part].items() if key not in ids}
    queued = "SELECT id FROM jobs WHERE origin = 'queued' AND closed_at IS NULL"
    open_before = {row['id'] for row in conn.execute(queued)}
    store.write_coordinator(conn, data, stamp)
    lost = open_before - {row['id'] for row in conn.execute(queued)}
    return data, [f'coordinator queue: rebuilding it would drop j{number}' for number in sorted(lost)]


# -- the files and the dashboard (spec M1 5, M5) --------------------------------------------------------------------

def _write_files(root: Path, changes: list[FileChange], folder: Path) -> tuple[list[FileChange], list[str]]:
    """Each change re-read (the agreement under its lock) and written whole only when its bytes are still the plan's
    `before`; else skipped and named. The manifest gains each written file's post hash as soon as it is written
    (review m3: a crash later keeps it, so undo step 3 restores that file with the database)."""
    written, problems = [], []
    entries = _manifest(folder)
    unsaved: OSError | None = None  # the last manifest write's error: a later success holds every post
    for change in changes:
        shown = _relative(root, change.path)
        data = change.after.encode('utf-8')  # carried decision 1: bytes, the file's own line ends, no translation
        try:
            refuse_outside(root, change.path)
            with agreement_lock(root) if change.path == root / AGREEMENT else contextlib.nullcontext():
                if change.path.read_bytes() != change.before.encode('utf-8'):
                    problems.append(CHANGED.format(path=shown))
                    continue
                _write_bytes(change.path, data)
        except (OSError, Refusal) as error:
            problems.append(NOT_WRITTEN.format(path=shown, error=error))
            continue
        written.append(change)
        if shown in entries:
            entries[shown]['post'] = _sha(data)
            try:
                _write_manifest(folder, entries)
                unsaved = None
            except OSError as error:
                unsaved = error
    if unsaved is not None:
        problems.append(MANIFEST_FAILED.format(error=unsaved))
    return written, problems


def _write_bytes(target: Path, data: bytes) -> None:
    """`data` whole: a temporary file in the same folder, flushed, then replaced onto `target` (its mode kept). A link
    is followed first: the file it names is written, the link stays one (final review Minor 3)."""
    target = Path(os.path.realpath(target))
    descriptor, temp = tempfile.mkstemp(prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if target.exists():
            with contextlib.suppress(OSError):
                os.chmod(temp, stat.S_IMODE(target.stat().st_mode))
        store.replace_with_retries(temp, target)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)


def _quietly(call: Callable[[], None]) -> None:
    try:
        call()
    except Exception:  # noqa: BLE001 - best effort after the commit: the merge's result stands
        pass


def _merged_ids(root: Path, target: int) -> set[str]:
    """Every source id the target's merge records hold: the fold's former ids too, and a re-run after a crash finds
    them (final review Minor 8)."""
    with _reading(root) as conn:
        records = store.merge_records(conn) if conn is not None else []
    return {sid for record in records if record.target == target for source in record.sources
            for sid in source.get('ids') or () if isinstance(sid, str)}


def _drop_dashboard(root: Path, ids: set[str]) -> None:
    """The board's seen and opened entries of the sources' ids dropped; reopen.json gone when it names one."""
    folder = root / FILES_DIR / 'dashboard'
    for name in (SEEN_FILE, OPENED_FILE):
        path = folder / name

        def drop(path: Path = path) -> None:
            found = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(found, dict) and ids & set(found):
                write_atomic(path, json.dumps({key: value for key, value in found.items() if key not in ids}))
        if path.is_file() and not is_linked(path):
            _quietly(drop)
    reopen = folder / REOPEN_FILE

    def unlink() -> None:
        found = json.loads(reopen.read_text(encoding='utf-8'))
        if isinstance(found, dict) and found.get('id') in ids:
            refuse_linked(folder)
            reopen.unlink()
    if reopen.is_file():
        _quietly(unlink)


# -- the closing text (spec M1 6, M9) -------------------------------------------------------------------------------

def _rerun_lines(script: str, plan: MergePlan, space: str | None, directory: Directory) -> list[str]:
    """RERUN, then SPACE_NAMED for a `--space` no bare word (spec G4: no name as free text in a command). A source:
    its name when one bare word the re-run reads as retired, else its pool-aware id key (`_retired` reads both)."""
    retired = {name.casefold() for name in plan.names}
    if plan.sources:
        sources = [(source.who.name if source.who.name.casefold() in retired else None, source.who.session_id)
                   for source in plan.sources]
    else:
        records = _target_records(plan)
        sources = [(text, next(iter(_record_names(records, text, {}).ids), '')) for text in plan.already_merged]
    pool = [*directory.merged.ids, *(sid for _, sid in sources if sid)]
    words = [f'--from {command_word(name, short_id(sid, pool) if sid else SOURCE_WORD, pool)}'
             for name, sid in sources]
    words += [f'--space {command_word(space, SPACE_WORD)}'] if space else []
    named = [SPACE_NAMED.format(space=_one_line(space))] if space and command_word(space, SPACE_WORD) != space else []
    return [RERUN.format(command=f'python "{script}" merge ' + ' '.join(words)), *named]


def _undo(root: Path, snapshot: _Snapshot) -> list[str]:
    """The folder whenever it holds a manifest: a re-run writing no file still names the first apply's (m4)."""
    kept_as = _relative((root / DATABASE).parent, snapshot.database)
    with _reading(root) as conn:
        number = next((record.id for record in reversed(open_records(conn)) if record.snapshot == kept_as), None) \
            if conn is not None else None
    files = (snapshot.folder / MANIFEST).is_file()
    kept = sorted(path for path, entry in _manifest(snapshot.folder).items() if entry.get('renames_kept'))
    return [UNDO.format(number=number) if number is not None else UNDO_BY_HAND,
            *([UNDO_FILES.format(folder=snapshot.folder.as_posix())] if files else []),
            *(RENAMES_KEPT.format(path=path) for path in kept)]


def _commits(root: Path, written: list[FileChange]) -> list[str]:
    """COMMIT per repository for the written files git tracks; NOT_TRACKED for the rest (j238 fix 2)."""
    untracked = not_tracked(written)
    by_repository: dict[str, list[str]] = {}
    for change in written:
        if change not in untracked:
            by_repository.setdefault(change.repository.as_posix(), []).append(
                _relative(change.repository, change.path))
    advice = [COMMIT, *(f'  {repository}: {", ".join(sorted(paths))}' for repository, paths in by_repository.items())]
    return (advice if by_repository else []) + not_tracked_lines(root, untracked)
