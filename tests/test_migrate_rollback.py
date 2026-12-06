"""Migrate rollback, part 1 of T10 (spec M6): refusals before any write, the listing with one typed yes, the steps
in order (bulk back first), a killed apply or rollback rerun to the pre-run state. Homes from old_home only
(assert_old() first, in _home); seams from test_migrate_apply and test_migrate_steps."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import installer_kwargs, load_installer
from old_home import SESSION_ROLE, TOKENS_DB, _session_named
from test_migrate_apply import (  # noqa: F401 (seams: autouse)
    OUTSIDE_PID, ROOTS_OUTSIDE, STAMP, _edit_record, _home, _write_json, seams)
from test_migrate_plugins import _checkout
from test_migrate_steps import NOW, Crash, _apply, _bulk, _stamp_dir, _tree, crash  # noqa: F401 (autouse)
from sinterlib import config, migrate_plan, migrate_plugins, migrate_rollback as rollback_side, migrate_store
from sinterlib.migrate_end import migrate_end
from sinterlib.migrate_plan import REHEARSAL_LINE, ROLLBACK_FILE, STEPS
from sinterlib.migrate_quiet import Proc
from sinterlib.migrate_rollback import MARKERS_POINT, ROLLBACK_STEPS, RollbackRecord
from sinterlib.migrate_store import (
    BULK_FILE, CRASH_BULK, CRASH_CREATED, CRASH_INSTALLED, CRASH_MARKER, CRASH_NEW_DIR, CREATED_FILE, NEW_DIRS_FILE,
    RECORD_FILE, SAVED_FILE, update_end)
from sinterlib.old_names import (
    MIGRATION_DIR, NEW_EXTENSION, NEW_SESSION_PREFIX, NEW_STATE, OLD_ENV_PREFIX, OLD_EXTENSION, OLD_MARKETPLACE,
    OLD_SESSION_PREFIX, OLD_STATE)

STORE_POINTS = [(CRASH_CREATED, 'after'), (CRASH_NEW_DIR, 'after'), (CRASH_BULK, 'after'),  # listed, not made yet
                (CRASH_INSTALLED, 'before'), (CRASH_MARKER, 'before')]  # the new record, then the marker, not written
APPLY_POINTS = [*((step, when) for step in STEPS for when in ('before', 'after')),
                *((step, when) for step in migrate_plugins.CRASH_STEPS for when in ('before', 'after')),
                *STORE_POINTS]
ROLLBACK_POINTS = [(MARKERS_POINT, 'after'),
                   *((f'rollback:{step}', when) for step in ROLLBACK_STEPS for when in ('before', 'after'))]


@pytest.fixture(autouse=True)
def undo_seams(monkeypatch):
    faked = SimpleNamespace(tty=True, extensions='', editor_calls=[])
    monkeypatch.setattr(rollback_side, 'STDIN_IS_TTY', lambda: faked.tty)

    def editor(args, env):
        faked.editor_calls.append(list(args))
        return 0, faked.extensions
    monkeypatch.setattr(rollback_side, 'RUN_EDITOR', editor)
    return faked


def _never(prompt: str) -> str:
    raise AssertionError(f'asked for a typed yes: {prompt}')


def _rollback(built, checkout, check=False, accept=False, confirm=_never, rehearse=None, stamp=STAMP) -> int:
    return rollback_side.migrate_rollback(built.env, checkout, stamp, check, accept, confirm, rehearse, now=NOW)


def _snapshot(built) -> dict:
    """The whole fake home minus the migration folder; a project sessions.db by content (the verb rewrites its
    file), its sidecars aside."""
    skip = built.claude / MIGRATION_DIR
    found = {}
    for key, value in _tree(built.root).items():
        path = Path(key)
        if path == skip or skip in path.parents:
            continue
        if 'session-roles' in path.parts and path.name.endswith(('-wal', '-shm', '-journal', '.lock')):
            continue
        found[key] = migrate_store.content_hash(path) if path.name == 'sessions.db' else value
    return found


def _foreign(built) -> Path:
    path = built.claude / NEW_STATE / 'handoffs' / 'written-since.md'
    path.write_text('a write after the migration\n', encoding='utf-8')
    return path


@pytest.mark.parametrize('point', APPLY_POINTS, ids=[f'{step}-{when}' for step, when in APPLY_POINTS])
def test_crash_at_each_step_then_rollback_pre_run_state(tmp_path, crash, point):
    built, checkout = _home(tmp_path, plugins={'coordinator': True, 'guard': False})
    before = _snapshot(built)
    crash.armed = point
    with pytest.raises(Crash):
        _apply(built, checkout)
    assert _rollback(built, checkout, accept=True) == 0
    assert _snapshot(built) == before
    assert RollbackRecord(_stamp_dir(built)).finished() and migrate_plan.half_runs(built.env) == []


def _bulk_files(built) -> list[tuple[Path, Path, bytes]]:
    return [(path, new / path.relative_to(old), path.read_bytes()) for old, new in _bulk(built)
            for path in old.rglob('*') if path.is_file()]


@pytest.mark.parametrize('point', ROLLBACK_POINTS, ids=[f'{step}-{when}' for step, when in ROLLBACK_POINTS])
def test_rollback_killed_at_each_step_rerun_completes(tmp_path, crash, point):
    built, checkout = _home(tmp_path)
    before, bulk = _snapshot(built), _bulk_files(built)
    assert _apply(built, checkout) == 0
    settings = built.claude / 'settings.json'
    settings.write_text(settings.read_text(encoding='utf-8') + ' ', encoding='utf-8')  # listed: copy_back restores it

    def bulk_never_lost(step, when):  # C-1: every bulk file at its old or new place at every point
        assert all((old.is_file() and old.read_bytes() == data) or (new.is_file() and new.read_bytes() == data)
                   for old, new, data in bulk), (step, when)
    crash.observe, crash.armed = bulk_never_lost, point
    with pytest.raises(Crash):
        _rollback(built, checkout, accept=True)
    assert RollbackRecord(_stamp_dir(built)).open()
    assert _rollback(built, checkout) == 0  # rerun: listing skipped, so no typed yes asked
    assert _snapshot(built) == before
    assert all(old.read_bytes() == data and not new.exists() for old, new, data in bulk)


def test_steps_run_in_order_bulk_back_before_any_delete(tmp_path, crash):
    built, checkout = _home(tmp_path)
    bulk = _bulk_files(built)
    assert _apply(built, checkout) == 0
    stamp_dir = _stamp_dir(built)
    folders = migrate_store.NewDirs(stamp_dir).paths()
    crash.seen.clear()

    def check(step, when):
        if (step, when) == ('rollback:bulk', 'before'):
            assert all(folder.is_dir() for folder in folders)
        if (step, when) == ('rollback:bulk', 'after'):
            assert all(old.read_bytes() == data for old, _, data in bulk)
    crash.observe = check
    assert _rollback(built, checkout) == 0
    assert crash.seen == ROLLBACK_POINTS


def test_markers_removed_first_resolver_on_old(tmp_path, crash):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    crash.armed = (MARKERS_POINT, 'after')
    with pytest.raises(Crash):
        _rollback(built, checkout)
    for parent in (built.claude, built.gemini, built.local):
        assert migrate_plan._resolved_state(parent) == parent / OLD_STATE
    assert (built.claude / NEW_STATE / 'tests').is_dir()  # nothing moved yet


def test_nothing_to_undo_and_finished_exit_zero(tmp_path, capsys):
    built, checkout = _home(tmp_path)
    before = _tree(tmp_path)
    for stamp in (STAMP, None):
        assert _rollback(built, checkout, stamp=stamp) == 0
        assert rollback_side.NOTHING_TO_UNDO in capsys.readouterr().out
    assert _rollback(built, checkout, check=True) == 0
    assert capsys.readouterr().out == 'LISTED 0\n' and _tree(tmp_path) == before
    assert _apply(built, checkout) == 0 and _rollback(built, checkout) == 0
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _rollback(built, checkout) == 0 and rollback_side.ROLLED_BACK in capsys.readouterr().out
    assert _rollback(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'
    assert _tree(tmp_path) == before


def test_listing_asks_typed_yes_declined_writes_nothing(tmp_path, capsys, undo_seams):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    capsys.readouterr()
    assert _rollback(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'
    foreign = _foreign(built)
    before = _tree(tmp_path)
    prompts = []
    assert _rollback(built, checkout, confirm=lambda prompt: prompts.append(prompt) or 'no') == 1
    assert str(foreign) in prompts[0] and _tree(tmp_path) == before
    undo_seams.tty = False
    assert _rollback(built, checkout) == 1 and '--accept-loss' in capsys.readouterr().out
    assert _tree(tmp_path) == before and not (_stamp_dir(built) / ROLLBACK_FILE).exists()
    assert _rollback(built, checkout, check=True) == 0
    assert capsys.readouterr().out == f'LISTED 1\n  - {foreign}\n' and _tree(tmp_path) == before
    undo_seams.tty = True
    assert _rollback(built, checkout, confirm=lambda prompt: ' yes\n') == 0 and not foreign.exists()


def test_accept_loss_skips_confirm_and_no_end_no_listing(tmp_path, crash):
    built, checkout = _home(tmp_path)
    crash.armed = ('end', 'before')
    with pytest.raises(Crash):
        _apply(built, checkout)
    _foreign(built)
    assert _rollback(built, checkout) == 0  # no end.json: no listing, no yes


def test_check_stdout_protocol_rehearsal(tmp_path, capsys):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    foreign = _foreign(built)
    capsys.readouterr()
    assert _rollback(built, checkout, check=True, rehearse=folder) == 0
    assert capsys.readouterr().out.splitlines() == [REHEARSAL_LINE.format(dir=folder.resolve()), 'LISTED 1',
                                                    f'  - {foreign}']
    assert _rollback(built, checkout, accept=True, rehearse=folder) == 0


@pytest.mark.parametrize('case', ['old_missing', 'bulk_both', 'later_install', 'pruned_cache', 'claude_runs'])
def test_refusals_before_any_write(tmp_path, seams, capsys, case):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    stamp_dir = _stamp_dir(built)
    if case == 'old_missing':
        shutil.rmtree(built.local / OLD_STATE)
    elif case == 'bulk_both':
        (built.claude / OLD_STATE / 'tests' / 'x').mkdir(parents=True)
    elif case == 'later_install':
        update_end(stamp_dir, [], NOW, install_commit='a' * 40)
        record = built.claude / NEW_STATE / 'installed.json'
        record.write_text(json.dumps({**json.loads(record.read_text(encoding='utf-8')), 'commit': 'b' * 40}))
    elif case == 'pruned_cache':
        shutil.rmtree(built.claude / 'plugins' / 'cache' / OLD_MARKETPLACE)
    else:
        seams.procs.append(Proc(OUTSIDE_PID, 1, 'claude.exe', 'claude', None))
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _rollback(built, checkout, accept=True) == 1
    out = capsys.readouterr().out
    named = {'old_missing': str(built.local / OLD_STATE), 'bulk_both': str(built.claude / NEW_STATE / 'tests'),
             'later_install': 'fix forward', 'pruned_cache': 'fix forward', 'claude_runs': f'pid {OUTSIDE_PID}'}[case]
    assert named in out and _tree(tmp_path) == before and not (stamp_dir / ROLLBACK_FILE).exists()
    assert _rollback(built, checkout, check=True) == 1 and capsys.readouterr().out == ''


def test_pruned_version_folder_refused_before_any_write(tmp_path, capsys):
    """T10-M2: Claude Code prunes per version folder; a saved old-marketplace plugin's installPath gone while its
    marketplace folder survives is refused too (a state check)."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    cache = built.claude / 'plugins' / 'cache' / OLD_MARKETPLACE
    versions = sorted(path for path in cache.glob('*/*') if path.is_dir())
    assert versions
    shutil.rmtree(versions[0])
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _rollback(built, checkout, accept=True) == 1
    out = capsys.readouterr().out
    assert f'{versions[0]} is gone (pruned)' in out and 'fix forward' in out and str(cache) + ' is gone' not in out
    assert _tree(tmp_path) == before and not (_stamp_dir(built) / ROLLBACK_FILE).exists()


@pytest.mark.parametrize('marketplace', [False, True])
def test_no_plugin_machine_and_same_commit_not_refused(tmp_path, marketplace):
    built, checkout = _home(tmp_path, marketplace=marketplace, plugins={})
    assert _apply(built, checkout) == 0
    assert not (built.claude / 'plugins' / 'cache' / OLD_MARKETPLACE).exists()
    record = json.loads((built.claude / NEW_STATE / 'installed.json').read_text(encoding='utf-8'))
    update_end(_stamp_dir(built), [], NOW, install_commit=record['commit'])
    assert _rollback(built, checkout, accept=True) == 0


def test_exit_1_before_start_2_after(tmp_path, crash, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    failed = []

    def disk_error(step, when):
        if (step, when) == ('rollback:created', 'before') and not failed:
            failed.append(step)
            raise OSError('disk gone')
    crash.observe = disk_error
    assert _rollback(built, checkout) == 2
    assert 'disk gone' in capsys.readouterr().out and RollbackRecord(_stamp_dir(built)).open()
    assert _rollback(built, checkout) == 0 and RollbackRecord(_stamp_dir(built)).finished()


def test_sessions_db_rows_since_migrate_kept(tmp_path, seams):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    import sessions_files
    sessions_files.write_session_file(built.project, {
        'sessionId': '0b1d2c3e-0000-4000-8000-000000000009', 'name': NEW_SESSION_PREFIX + 'later', 'note': 'later',
        'cwd': str(built.project), 'updatedAt': '2026-12-06T13:00:00Z'})
    assert _rollback(built, checkout) == 0  # the db is never listed: the verb keeps its rows
    assert _session_named(built.project, OLD_SESSION_PREFIX + SESSION_ROLE)
    assert _session_named(built.project, OLD_SESSION_PREFIX + 'later')
    args = seams.sessions.calls[-1][0]
    assert args[args.index('--project') + 1] == str(built.project) and '--apply' in args
    assert args[args.index('--from-prefix') + 1] == NEW_SESSION_PREFIX


REVERSE_REPLIES = {'refused': (2, json.dumps({'error': 'a database is newer'})),
                   'failed': (3, json.dumps([{'db': 'p/sessions.db', 'error': 'disk I/O error'}])),
                   'result_error': (0, json.dumps([{'db': 'p/sessions.db', 'error': 'collision: x'}]))}


@pytest.mark.parametrize('case', sorted(REVERSE_REPLIES))
def test_names_reverse_failure_stops_naming_db_and_copy(tmp_path, seams, monkeypatch, capsys, case):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    monkeypatch.setattr(migrate_plan, 'RUN_SESSIONS', lambda args, env: REVERSE_REPLIES[case]
                        if '--project' in args else seams.sessions(args, env))
    assert _rollback(built, checkout) == 2
    out = capsys.readouterr().out
    assert str(built.project / '.claude' / 'session-roles' / 'sessions.db') in out and 'saved copy' in out
    assert RollbackRecord(_stamp_dir(built)).open()


def test_pre_existing_new_tests_kept_and_orphan_mark_removed(tmp_path):
    built, checkout = _home(tmp_path)
    own = built.claude / NEW_STATE / 'tests' / 'c--dev-newonly' / 'record.jsonl'
    own.parent.mkdir(parents=True)
    own.write_text('only here\n', encoding='utf-8')
    assert _apply(built, checkout) == 0
    cache = built.claude / 'plugins' / 'cache' / OLD_MARKETPLACE
    assert list(cache.rglob('.orphaned_at'))
    assert _rollback(built, checkout, accept=True) == 0
    assert own.read_text(encoding='utf-8') == 'only here\n' and list(cache.rglob('.orphaned_at')) == []
    assert [child.name for child in (built.claude / NEW_STATE).iterdir()] == ['tests']


@pytest.mark.parametrize('holds', [False, True])
def test_last_step_printed(tmp_path, capsys, undo_seams, holds):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    undo_seams.extensions = f'{NEW_EXTENSION}\n' if holds else 'other.one\n'
    capsys.readouterr()
    assert _rollback(built, checkout) == 0
    out = capsys.readouterr().out
    assert f'checkout {"0" * 40}' in out and 'install --machine home --apply' in out
    assert (f'--remove-extension {NEW_EXTENSION}' in out) == holds and 'install --harness antigravity --apply' in out
    claude = [line for line in out.splitlines() if 'install --machine home' in line]
    plan, apply = [line for line in claude if '--apply' not in line], [line for line in claude if '--apply' in line]
    assert len(plan) == 1 and len(apply) == 1, claude
    # M3: the old installer refuses --remove-extension without --apply; M2: without it NEW is never a remove item
    assert '--remove-extension' not in plan[0] and ('--remove-extension' in apply[0]) == holds, claude
    assert f'remove {NEW_EXTENSION}' not in plan[0] and f'install (or update) {OLD_EXTENSION}' in plan[0], plan


@pytest.mark.parametrize('flags', [['--check'], ['--accept-loss'], ['--apply', '--rollback']])
def test_cli_flags_without_rollback_refused(tmp_path, seams, capsys, flags):
    built, checkout = _home(tmp_path)
    before = _tree(tmp_path)
    assert load_installer().main(['migrate', *flags], env=built.env, **installer_kwargs(checkout)) == 1
    assert _tree(tmp_path) == before


def test_cli_rollback_dispatch(tmp_path, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    main = load_installer().main
    capsys.readouterr()
    assert main(['migrate', '--rollback', STAMP, '--check'], env=built.env, **installer_kwargs(checkout)) == 0
    assert capsys.readouterr().out == 'LISTED 0\n'
    assert main(['migrate', '--rollback', '--accept-loss'], env=built.env, **installer_kwargs(checkout)) == 0
    assert RollbackRecord(_stamp_dir(built)).finished()


def _rehearsed(tmp_path):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    return built, checkout, folder


def _refused_rehearsal(built, checkout, tmp_path, capsys, folder) -> list[str]:
    """A rehearsed rollback refused: exit 1, nothing written, no rollback.json; the lines it printed."""
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _rollback(built, checkout, accept=True, rehearse=folder) == 1
    assert _tree(tmp_path) == before and not (_stamp_dir(built) / ROLLBACK_FILE).exists()
    return capsys.readouterr().out.splitlines()


@pytest.mark.parametrize('name', ROOTS_OUTSIDE)
def test_rehearse_rollback_refuses_root_outside_dir(tmp_path, seams, capsys, name):
    built, checkout, folder = _rehearsed(tmp_path)
    outside = tmp_path / 'outside' / 'x'
    if name == 'checkout':
        checkout = _checkout(outside, built.plugins)
    elif name == 'record root':
        _edit_record(built.claude, root=outside.as_posix())
    elif name == 'PI_STATE':
        built.env[OLD_ENV_PREFIX + name] = str(outside)
    else:
        built.env[name] = str(outside)
    seams.sessions.calls.clear()
    seams.sessions.forbidden = True
    lines = _refused_rehearsal(built, checkout, tmp_path, capsys, folder)
    assert any(name in line and str(outside.resolve()) in line for line in lines), lines


@pytest.mark.parametrize('case', ['empty', 'missing'])
def test_rehearse_rollback_refuses_empty_projects_folder(tmp_path, seams, capsys, case):
    built, checkout, folder = _rehearsed(tmp_path)
    _edit_record(built.claude, projects_folder='' if case == 'empty' else None)
    seams.sessions.calls.clear()
    seams.sessions.forbidden = True
    lines = _refused_rehearsal(built, checkout, tmp_path, capsys, folder)
    assert any('rehearsal:' in line and 'projects_folder' in line for line in lines), lines


@pytest.mark.parametrize('case', ['drive_root', 'real_home_parent', 'real_config_parent', 'real_projects_parent'])
def test_rehearse_rollback_refuses_dir_drive_root_or_real_ancestor(tmp_path, seams, capsys, case):
    built, checkout, _ = _rehearsed(tmp_path)
    real_projects = tmp_path / 'realprojects' / 'all'
    _write_json(seams.real_home / '.claude' / OLD_STATE / 'installed.json', {'projects_folder': real_projects.as_posix()})
    folder = {'drive_root': Path(tmp_path.anchor), 'real_home_parent': seams.real_home.parent,
              'real_config_parent': seams.real_home, 'real_projects_parent': real_projects.parent}[case]
    seams.sessions.calls.clear()
    seams.sessions.forbidden = True
    lines = _refused_rehearsal(built, checkout, tmp_path, capsys, folder)
    assert any(line.startswith(f'  - rehearsal: {folder.resolve()} ') for line in lines), lines


def _list_raw(path: Path, key: str, items: list) -> None:
    """A stamp list file with `items` appended as given (add() refuses a path already there; these pins need one)."""
    data = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    data[key] = [*data.get(key, []), *items]
    path.write_text(json.dumps(data), encoding='utf-8')


@pytest.mark.parametrize('listed_in', ['saved', 'created', 'new_dirs', 'old_dirs', 'bulk'])
def test_rehearse_rollback_refuses_write_set_outside_dir(tmp_path, seams, capsys, listed_in):
    """A stamp folder naming a path outside DIR (copied from a real run): the rollback would write there (_outside)."""
    built, checkout, folder = _rehearsed(tmp_path)
    stamp_dir = _stamp_dir(built)
    outside = tmp_path / 'outside' / 'x.json'
    if listed_in == 'saved':
        data = json.loads((stamp_dir / SAVED_FILE).read_text(encoding='utf-8'))
        data['files'][str(outside)] = {'path': str(outside), 'present': False}
        (stamp_dir / SAVED_FILE).write_text(json.dumps(data), encoding='utf-8')
    elif listed_in in ('created', 'new_dirs'):
        _list_raw(stamp_dir / (CREATED_FILE if listed_in == 'created' else NEW_DIRS_FILE), 'paths', [str(outside)])
    elif listed_in == 'old_dirs':
        migrate_store.Record(stamp_dir).add_old_dir(outside)
    else:
        _list_raw(stamp_dir / BULK_FILE, 'moves', [[str(outside), str(folder / 'in' / 'x.json')]])
    lines = _refused_rehearsal(built, checkout, tmp_path, capsys, folder)
    assert f'  - rehearsal: {outside} (written by rollback) is not under {folder.resolve()}' in lines, lines


def test_rehearse_rollback_reads_new_record_when_old_cleaned(tmp_path, capsys):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    shutil.rmtree(built.claude / OLD_STATE)
    capsys.readouterr()
    assert _rollback(built, checkout, accept=True, rehearse=folder) == 1
    out = capsys.readouterr().out
    assert 'rehearsal:' not in out and f'{built.claude / OLD_STATE}: the old state folder is missing' in out


# --- review T10a: missing pins (I-2) and fixes ---

def test_listing_skips_sqlite_sidecars(tmp_path, capsys):
    """I-3: -wal/-shm beside the new tokens.db and beside a created database never listed: after --end, in --check;
    the rollback asks no yes."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    created = built.claude / 'made-by-migrate.db'
    migrate_store.CreatedList(_stamp_dir(built)).add(created)
    with contextlib.closing(sqlite3.connect(created)) as database:
        database.execute('create table made (value)')
        database.commit()
    assert migrate_end(built.env, checkout, STAMP, False, True, _never, now=NOW) == 0  # absorbs the created db
    databases = [built.claude / NEW_STATE / TOKENS_DB, created]
    assert all(database.is_file() for database in databases)

    def sidecars(data: bytes) -> None:
        for database in databases:
            for ending in ('-wal', '-shm'):
                database.with_name(database.name + ending).write_bytes(data)
    sidecars(b'one')
    assert migrate_end(built.env, checkout, STAMP, False, False, _never, now=NOW) == 0  # nothing listed: no yes
    sidecars(b'two')
    capsys.readouterr()
    assert migrate_end(built.env, checkout, STAMP, True, False, _never, now=NOW) == 0
    assert capsys.readouterr().out == 'LISTED 0\n'
    assert _rollback(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'
    assert _rollback(built, checkout) == 0


def test_new_dirs_refuses_while_bulk_at_new_place(tmp_path):
    """C-1, C-3 in the step itself (the public path stops at bulk first): a new folder holding bulk at its new place,
    or whose old folder is missing, is kept and named."""
    built, checkout = _home(tmp_path)
    bulk = _bulk_files(built)
    assert _apply(built, checkout) == 0
    stamp_dir = _stamp_dir(built)
    undo = rollback_side.Undo(built.env, checkout, stamp_dir, migrate_store.read_saved(stamp_dir))
    holding = [folder for folder in migrate_store.NewDirs(stamp_dir).paths()
               if any(rollback_side._under(new, folder) for _, new, _ in bulk)]
    lines = rollback_side.step_new_dirs(undo)
    assert holding and all(folder.is_dir() for folder in holding)
    assert all(new.read_bytes() == data for _, new, data in bulk)
    assert all(any(line.startswith(f'new_dirs: {folder} kept: bulk ') for line in lines) for folder in holding)
    assert rollback_side.step_bulk(undo) == []
    old, new = built.claude / OLD_STATE, built.claude / NEW_STATE
    shutil.rmtree(old)
    assert rollback_side.step_new_dirs(undo) == [f'new_dirs: {new} kept: its old state folder {old} is missing']
    assert new.is_dir()


@pytest.mark.parametrize('listed_in', ['created', 'new_dirs'])
def test_created_and_new_dirs_never_delete_verb_restored_db(tmp_path, listed_in):
    """Carry 3: the verb's database (rows written since migrate kept) is never deleted, nor a folder holding it."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    stamp_dir = _stamp_dir(built)
    database = migrate_store.verb_restored(migrate_store.read_saved(stamp_dir))[0]
    if listed_in == 'created':
        _list_raw(stamp_dir / CREATED_FILE, 'paths', [str(database.parent), str(database)])
    else:
        (database.parents[2] / OLD_STATE).mkdir()  # its old folder there: only the verb-restored skip keeps it
        _list_raw(stamp_dir / NEW_DIRS_FILE, 'paths', [str(database.parents[1])])
    assert _rollback(built, checkout, accept=True) == 0
    assert database.is_file() and _session_named(built.project, OLD_SESSION_PREFIX + SESSION_ROLE)


TEMP_ENDINGS = ('.tmp', '.tmp-wal', '.tmp-shm', '.tmp-journal')  # migrate_store._temp_beside after a hard kill


def _temps_beside(path: Path) -> list[Path]:
    made = [path.with_name(f'{path.name}.a1b2_c3d{ending}') for ending in TEMP_ENDINGS]
    for temp in made:
        temp.write_bytes(b'half a copy')
    return made


def test_created_step_removes_temp_siblings(tmp_path):
    """Carry 4, M-6: a created path's mkstemp siblings and their SQLite sidecars go with it; other names stay."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    made = built.claude / 'made-by-migrate.json'
    migrate_store.CreatedList(_stamp_dir(built)).add(made)
    made.write_text('{}', encoding='utf-8')
    temps = _temps_beside(made)
    others = [made.with_name(made.name + '.a1b2c3.tmp'), made.with_name(made.name + '.a1b2c3d4.tmp.old'),
              made.with_name('other.json.a1b2c3d4.tmp')]
    for other in others:
        other.write_bytes(b'not a temp of it')
    assert _rollback(built, checkout, accept=True) == 0
    assert not made.exists() and [temp for temp in temps if temp.exists()] == []
    assert all(other.read_bytes() == b'not a temp of it' for other in others)


def test_saved_paths_temp_siblings_swept(tmp_path):
    """M-6: temps beside a saved path (apply's settings writes, a killed copy_back) swept: the pre-run state exact. A
    verb-restored database's are not migrate's (copy_back never writes it): kept."""
    built, checkout = _home(tmp_path)
    before = _snapshot(built)
    assert _apply(built, checkout) == 0
    saved = migrate_store.read_saved(_stamp_dir(built))
    settings = built.claude / 'settings.json'
    database = migrate_store.verb_restored(saved)[0]
    assert settings in [Path(key) for key in saved.files] and database.is_file()
    _temps_beside(settings)
    foreign = database.with_name(database.name + '.a1b2c3d4.tmp')
    foreign.write_bytes(b'not migrate')
    assert _rollback(built, checkout, accept=True) == 0
    assert foreign.read_bytes() == b'not migrate'
    foreign.unlink()
    assert _snapshot(built) == before


@pytest.mark.parametrize('case', ['present_before', 'made_listed', 'made_not_listed'])
def test_cli_config_files_removed_only_when_listed(tmp_path, case):
    """Carry 9: <claude>/.claude.json and backups/ go only when created.json lists them (absent before the first CLI
    call)."""
    built, checkout = _home(tmp_path)
    cli_config, backups = built.claude / '.claude.json', built.claude / 'backups'
    if case == 'present_before':
        cli_config.write_text('{"kept": true}', encoding='utf-8')
        backups.mkdir()
        (backups / 'one.json').write_text('{}', encoding='utf-8')
    before = _snapshot(built)
    assert _apply(built, checkout) == 0
    stamp_dir = _stamp_dir(built)
    listed = migrate_store.CreatedList(stamp_dir).paths()
    assert (cli_config in listed and backups in listed) is (case != 'present_before')
    if case == 'made_not_listed':
        data = json.loads((stamp_dir / CREATED_FILE).read_text(encoding='utf-8'))
        data['paths'] = [path for path in data['paths'] if Path(path) not in (cli_config, backups)]
        (stamp_dir / CREATED_FILE).write_text(json.dumps(data), encoding='utf-8')
    assert _rollback(built, checkout, accept=True) == 0
    if case == 'made_not_listed':
        assert cli_config.is_file() and backups.is_dir()
    else:
        assert _snapshot(built) == before


def test_check_on_open_rollback_prints_listing_writes_nothing(tmp_path, crash, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    foreign = _foreign(built)
    crash.armed = ('rollback:created', 'before')
    with pytest.raises(Crash):
        _rollback(built, checkout, accept=True)
    stamp_dir = _stamp_dir(built)
    assert RollbackRecord(stamp_dir).open()
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _rollback(built, checkout, check=True) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:1] == [f'LISTED {len(lines) - 1}'] and f'  - {foreign}' in lines[1:]
    assert all(line.startswith('  - ') for line in lines[1:])
    assert _tree(tmp_path) == before and RollbackRecord(stamp_dir).open()


def test_rollback_runs_without_path_is_junction(tmp_path, monkeypatch):
    """I-1: Path.is_junction is Python 3.12+ and the floor is 3.10: a rollback never needs it."""
    built, checkout = _home(tmp_path)
    before = _snapshot(built)
    assert _apply(built, checkout) == 0

    def absent(self):
        raise AttributeError(f'{type(self).__name__!r} object has no attribute is_junction (Python 3.10)')
    monkeypatch.setattr(Path, 'is_junction', absent, raising=False)
    assert _rollback(built, checkout, accept=True) == 0 and _snapshot(built) == before


def test_open_rollback_refuses_pruned_cache_skips_commit_check(tmp_path, crash, capsys):
    """M-1: a cache pruned between a stopped rollback and its rerun is refused too; the commit check is not run on a
    rerun (the markers phase removed the new record)."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    stamp_dir = _stamp_dir(built)
    record = json.loads((built.claude / NEW_STATE / 'installed.json').read_text(encoding='utf-8'))
    update_end(stamp_dir, [], NOW, install_commit=record['commit'])
    crash.armed = (MARKERS_POINT, 'after')
    with pytest.raises(Crash):
        _rollback(built, checkout, accept=True)
    cache, held = built.claude / 'plugins' / 'cache' / OLD_MARKETPLACE, tmp_path / 'held-cache'
    shutil.move(cache, held)
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _rollback(built, checkout) == 2  # open: a refusal exits 2
    assert f'{cache} is gone' in capsys.readouterr().out
    assert _tree(tmp_path) == before and RollbackRecord(stamp_dir).open()
    shutil.move(held, cache)
    assert _rollback(built, checkout) == 0 and RollbackRecord(stamp_dir).finished()


def test_rolled_back_already_prints_last_step_again(tmp_path, capsys):
    """M-3: a kill after finish() or a lost terminal loses the last step: a second run prints it again."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    capsys.readouterr()
    assert _rollback(built, checkout) == 0
    first = capsys.readouterr().out
    last = first[first.index('last step:'):]
    before = _tree(tmp_path)
    assert _rollback(built, checkout) == 0
    out = capsys.readouterr().out
    assert rollback_side.ROLLED_BACK in out and out.endswith(last) and _tree(tmp_path) == before
    assert _rollback(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'


def test_last_step_antigravity_only_no_claude_install(tmp_path, capsys):
    """M-4: a machine with only the Antigravity install gets no Claude install lines."""
    built, checkout = _home(tmp_path)
    (built.claude / OLD_STATE / 'installed.json').unlink()
    assert config.CLAUDE not in migrate_plan.recorded_harnesses(built.env)
    assert _apply(built, checkout) == 0
    capsys.readouterr()
    assert _rollback(built, checkout, accept=True) == 0
    out = capsys.readouterr().out
    assert 'install --machine' not in out and 'install --harness antigravity --apply' in out and 'checkout ' in out


@pytest.mark.parametrize('where', ['start_folder', 'path'])
def test_editor_lookup_skips_start_folder(tmp_path, monkeypatch, where):
    """M-5: Python 3.10, 3.11 on Windows search the starting folder first even with an explicit PATH: an editor found
    only there never runs."""
    start, listed = tmp_path / 'start', tmp_path / 'bin'
    for folder in (start, listed):
        folder.mkdir()
    found = (start if where == 'start_folder' else listed) / 'code.exe'
    found.write_bytes(b'')
    monkeypatch.chdir(start)
    monkeypatch.setattr(shutil, 'which', lambda name, mode=os.F_OK | os.X_OK, path=None: str(found))
    ran = []
    monkeypatch.setattr(subprocess, 'run', lambda args, **options: ran.append(list(args))
                        or subprocess.CompletedProcess(args, 0, f'{NEW_EXTENSION}\n'))
    result = rollback_side._run_editor(['code', '--list-extensions'], {'PATH': str(listed)})
    if where == 'start_folder':
        assert result == (127, 'code: not found') and ran == []
    else:
        assert result == (0, f'{NEW_EXTENSION}\n') and ran == [[str(found), '--list-extensions']]


def test_default_stamp_prefers_time_names_then_newest_record(tmp_path, capsys):
    """M-8: stamps are free text: a custom name sorting after the time stamps is not "the last"; with no time name,
    the newest record.json; the output names the stamp chosen."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    custom = built.claude / MIGRATION_DIR / 'zz-custom'
    custom.mkdir()
    shutil.copy2(_stamp_dir(built) / RECORD_FILE, custom / RECORD_FILE)
    RollbackRecord(custom).finish(NOW)
    capsys.readouterr()
    assert _rollback(built, checkout, stamp=None) == 0
    out = capsys.readouterr().out
    assert rollback_side.ROLLED_BACK not in out and RollbackRecord(_stamp_dir(built)).finished()
    assert rollback_side.DEFAULT_STAMP.format(stamp=STAMP) in out
    other = tmp_path / 'other'
    for name, seconds in (('b-older', 1_000_000_000), ('a-newer', 1_100_000_000)):
        folder = other / MIGRATION_DIR / name
        folder.mkdir(parents=True)
        (folder / RECORD_FILE).write_text('{}', encoding='utf-8')
        os.utime(folder / RECORD_FILE, (seconds, seconds))
    assert rollback_side._stamp_dir({'CLAUDE_CONFIG_DIR': str(other)}, None) == (other / MIGRATION_DIR / 'a-newer', None)
