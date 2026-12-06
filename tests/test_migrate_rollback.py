"""Migrate rollback, part 1 of T10 (spec M6): refusals before any write, the listing with one typed yes, the steps
in order (bulk back first), a killed apply or rollback rerun to the pre-run state. Homes from old_home only
(assert_old() first, in _home); seams from test_migrate_apply and test_migrate_steps."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import installer_kwargs, load_installer
from old_home import SESSION_ROLE, _session_named
from test_migrate_apply import OUTSIDE_PID, STAMP, _home, seams  # noqa: F401 (autouse)
from test_migrate_steps import NOW, Crash, _apply, _bulk, _stamp_dir, _tree, crash  # noqa: F401 (autouse)
from cidelib import migrate_plan, migrate_plugins, migrate_rollback as rollback_side, migrate_store
from cidelib.migrate_plan import REHEARSAL_LINE, ROLLBACK_FILE, STEPS
from cidelib.migrate_quiet import Proc
from cidelib.migrate_rollback import MARKERS_POINT, ROLLBACK_STEPS, RollbackRecord
from cidelib.migrate_store import update_end
from cidelib.old_names import (
    MIGRATION_DIR, NEW_EXTENSION, NEW_SESSION_PREFIX, NEW_STATE, OLD_MARKETPLACE, OLD_SESSION_PREFIX, OLD_STATE)

APPLY_POINTS = [*((step, when) for step in STEPS for when in ('before', 'after')),
                *((step, when) for step in migrate_plugins.CRASH_STEPS for when in ('before', 'after'))]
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


@pytest.mark.parametrize('case', ['outside_home', 'empty_projects_folder', 'real_home_parent'])
def test_rehearse_rollback_refusals(tmp_path, seams, capsys, case):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    if case == 'outside_home':
        built.env['HOME'] = str(tmp_path / 'outside')
    elif case == 'empty_projects_folder':
        record = built.claude / OLD_STATE / 'installed.json'
        record.write_text(json.dumps({**json.loads(record.read_text(encoding='utf-8')), 'projects_folder': ''}))
    else:
        folder = seams.real_home.parent
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _rollback(built, checkout, accept=True, rehearse=folder) == 1
    assert 'rehearsal:' in capsys.readouterr().out and _tree(tmp_path) == before


def test_rehearse_rollback_reads_new_record_when_old_cleaned(tmp_path, capsys):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    shutil.rmtree(built.claude / OLD_STATE)
    capsys.readouterr()
    assert _rollback(built, checkout, accept=True, rehearse=folder) == 1
    out = capsys.readouterr().out
    assert 'rehearsal:' not in out and f'{built.claude / OLD_STATE}: the old state folder is missing' in out
