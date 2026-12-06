"""Migrate, part 2 of T10 (spec M9 (c), F9, R5, M6 refusals): `--end` takes the files as they are now as the end
state, never silently (listing, one typed yes); `--clean` removes a stamp folder and the old state folders its marker
names CLEAN_AFTER_DAYS after its own end; plan and apply refuse while a rollback is open; plain rollback refuses the
migration install. Homes from old_home only (assert_old() first, in _home); seams from the earlier migrate tests."""
from __future__ import annotations

import json
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from helpers import installer_kwargs, load_installer
from old_home import TOKENS_DB
from test_migrate_apply import STAMP, _home, _link_folder, seams  # noqa: F401 (autouse)
from test_migrate_rollback import _foreign, _never, _rollback, undo_seams  # noqa: F401 (autouse)
from test_migrate_steps import NOW, Crash, _apply, _old_folders, _stamp_dir, _tree, crash  # noqa: F401 (autouse)
from cidelib import apply as applying
from cidelib import migrate, migrate_end as end_side, migrate_plan
from cidelib import plan as planning
from cidelib import rollback as rolling
from cidelib.config import Refusal
from cidelib.migrate import PENDING_FILE
from cidelib.migrate_end import CLEAN_AFTER_DAYS
from cidelib.migrate_plan import REHEARSAL_LINE, Refused
from cidelib.migrate_rollback import MARKERS_POINT
from cidelib.migrate_store import END_FILE, INSTALLED_FILE, read_end
from cidelib.old_names import MIGRATED_MARK, MIGRATION_DIR, NEW_STATE, OLD_STATE

LATER_STAMP = '20261216-120000'
STRAY_STAMP = '20261101-120000'  # a stamp folder no marker names
INSTALL_FOLDER = '2026-12-07_100000'  # an install's backup folder name, after old_home's BACKUP_STAMP
LATER_COMMIT = 'f' * 40


def _end(built, checkout, check=False, accept=False, confirm=_never, rehearse=None, stamp=STAMP, now=NOW) -> int:
    return end_side.migrate_end(built.env, checkout, stamp, check, accept, confirm, rehearse, now=now)


def _clean(built, days: int, rehearse=None) -> list[str]:
    return end_side.migrate_clean(built.env, NOW + timedelta(days=days), rehearse)


def _main(built, checkout, *flags: str) -> int:
    return load_installer().main(['migrate', *flags], env=built.env, now=NOW, **installer_kwargs(checkout))


def _open_rollback(built, checkout, crash, point=(MARKERS_POINT, 'after')) -> None:
    crash.armed = point  # after the markers phase: markers and new records gone, the stamp reads as an old install
    with pytest.raises(Crash):
        _rollback(built, checkout, accept=True)


def _present(paths: list[Path]) -> list[Path]:
    return [path for path in paths if path.is_dir()]


# --- --end (M9 (c), F9) ---

def test_end_rewrites_listing_baseline(tmp_path, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    assert _end(built, checkout) == 0  # right after the end: listing empty, no typed yes asked
    foreign = _foreign(built)
    capsys.readouterr()
    assert _end(built, checkout, check=True) == 0 and capsys.readouterr().out == f'LISTED 1\n  - {foreign}\n'
    assert _end(built, checkout, confirm=lambda prompt: 'yes') == 0
    assert read_end(_stamp_dir(built)).hashes[str(foreign)] is not None
    capsys.readouterr()
    assert _end(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'
    assert _rollback(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'


def test_end_refuses_silent_absorb(tmp_path, capsys, undo_seams):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    foreign = _foreign(built)
    end_file = _stamp_dir(built) / END_FILE
    first, before = end_file.read_bytes(), _tree(tmp_path)
    prompts = []
    assert _end(built, checkout, confirm=lambda prompt: prompts.append(prompt) or 'no') == 1
    assert str(foreign) in prompts[0] and _tree(tmp_path) == before
    undo_seams.tty = False
    capsys.readouterr()
    assert _end(built, checkout) == 1 and '--accept-loss' in capsys.readouterr().out
    assert _tree(tmp_path) == before
    assert _end(built, checkout, accept=True) == 0 and end_file.read_bytes() != first
    capsys.readouterr()
    assert _end(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'


def test_end_check_stdout_protocol_rehearsal(tmp_path, capsys):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    foreign = _foreign(built)
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _end(built, checkout, check=True, rehearse=folder) == 0
    assert capsys.readouterr().out.splitlines() == [REHEARSAL_LINE.format(dir=folder.resolve()), 'LISTED 1',
                                                    f'  - {foreign}']
    assert _tree(tmp_path) == before


@pytest.mark.parametrize('case', ['no_migration', 'half_run', 'rollback_open', 'rolled_back'])
def test_end_refused_unless_migration_ended(tmp_path, crash, capsys, case):
    built, checkout = _home(tmp_path)
    if case == 'half_run':
        crash.armed = ('end', 'before')
        with pytest.raises(Crash):
            _apply(built, checkout)
    elif case != 'no_migration':
        assert _apply(built, checkout) == 0
        if case == 'rollback_open':
            _open_rollback(built, checkout, crash)
        else:
            assert _rollback(built, checkout) == 0
    capsys.readouterr()
    before = _tree(tmp_path)
    assert _end(built, checkout, accept=True) == 1 and 'Refused' in capsys.readouterr().out
    assert _end(built, checkout, check=True) == 1 and capsys.readouterr().out == ''
    assert _tree(tmp_path) == before


def test_listing_skips_sqlite_sidecars(tmp_path, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    tokens = built.claude / NEW_STATE / TOKENS_DB
    for ending in ('-wal', '-shm'):
        tokens.with_name(tokens.name + ending).write_bytes(b'sidecar')
    capsys.readouterr()
    assert _end(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'
    assert _end(built, checkout) == 0
    assert not [key for key in read_end(_stamp_dir(built)).hashes if key.endswith(('-wal', '-shm'))]
    capsys.readouterr()
    assert _rollback(built, checkout, check=True) == 0 and capsys.readouterr().out == 'LISTED 0\n'


def test_rehearse_end_reads_new_record_when_old_cleaned(tmp_path, capsys):
    """R3 I-1, the end half (the rollback half: test_migrate_rollback)."""
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    shutil.rmtree(built.claude / OLD_STATE)
    capsys.readouterr()
    assert _end(built, checkout, accept=True, rehearse=folder) == 0
    assert 'rehearsal:' not in capsys.readouterr().out


# --- --clean (R5) ---

def test_clean_after_days_removes_old_folders(tmp_path, crash):
    built, checkout = _home(tmp_path / 'ended')
    assert _apply(built, checkout) == 0
    stamp_dir, olds = _stamp_dir(built), _present(_old_folders(built))
    assert olds
    before = _tree(tmp_path)
    assert any(str(stamp_dir) in line for line in _clean(built, CLEAN_AFTER_DAYS - 1)) and _tree(tmp_path) == before
    lines = _clean(built, CLEAN_AFTER_DAYS)
    assert not stamp_dir.exists() and _present(olds) == [] and all(str(old) in '\n'.join(lines) for old in olds)
    assert all((old.parent / NEW_STATE / MIGRATED_MARK).read_text(encoding='utf-8') == STAMP for old in olds)
    assert migrate_plan.old_install(built.env) == []
    built, checkout = _home(tmp_path / 'open')
    assert _apply(built, checkout) == 0
    _open_rollback(built, checkout, crash)
    before = _tree(tmp_path)
    lines = _clean(built, CLEAN_AFTER_DAYS * 3)
    assert _tree(tmp_path) == before and any(f'migrate --rollback {STAMP}' in line for line in lines)


def test_clean_ignores_rolled_back_stamp(tmp_path):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0 and _rollback(built, checkout) == 0  # stamp A, rolled back at NOW
    assert migrate.migrate_apply(built.env, checkout, NOW + timedelta(days=10), LATER_STAMP, None) == 0  # B live
    olds = _present(_old_folders(built))
    _clean(built, CLEAN_AFTER_DAYS)
    assert not _stamp_dir(built).exists()
    assert _stamp_dir(built, LATER_STAMP).is_dir() and _present(olds) == olds
    _clean(built, CLEAN_AFTER_DAYS + 10)
    assert not _stamp_dir(built, LATER_STAMP).exists() and _present(olds) == []


def test_clean_counts_from_marker_stamp_end(tmp_path):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    stray = _stamp_dir(built, STRAY_STAMP)
    shutil.copytree(_stamp_dir(built), stray)
    data = json.loads((stray / END_FILE).read_text(encoding='utf-8'))
    data['time'] = (NOW - timedelta(days=60)).isoformat(timespec='seconds')
    (stray / END_FILE).write_text(json.dumps(data), encoding='utf-8')
    assert _end(built, checkout, now=NOW + timedelta(days=5)) == 0  # the live stamp's own end, again
    olds = _present(_old_folders(built))
    lines = _clean(built, CLEAN_AFTER_DAYS)
    assert _stamp_dir(built).is_dir() and _present(olds) == olds and stray.is_dir()
    assert any(str(stray) in line for line in lines)
    _clean(built, CLEAN_AFTER_DAYS + 5)
    assert not _stamp_dir(built).exists() and _present(olds) == [] and stray.is_dir()


def test_clean_never_removes_through_a_link(tmp_path):
    built, checkout = _home(tmp_path / 'home')
    assert _apply(built, checkout) == 0
    linked, target = built.local / OLD_STATE, tmp_path / 'elsewhere'
    shutil.move(str(linked), str(target))
    _link_folder(linked, target)
    kept = sorted(path.relative_to(target) for path in target.rglob('*'))
    lines = _clean(built, CLEAN_AFTER_DAYS)
    assert sorted(path.relative_to(target) for path in target.rglob('*')) == kept and kept
    assert any(str(linked) in line and 'link' in line for line in lines) and _stamp_dir(built).is_dir()


@pytest.mark.parametrize('verb', ['clean', 'end'])
def test_rehearse_clean_refuses_root_outside_dir(tmp_path, capsys, verb):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    assert _apply(built, checkout, rehearse=folder) == 0
    built.env['HOME'] = str(tmp_path / 'outside')
    capsys.readouterr()
    before = _tree(tmp_path)
    if verb == 'clean':
        with pytest.raises(Refused) as refused:
            _clean(built, CLEAN_AFTER_DAYS * 3, rehearse=folder)
        assert any(line.startswith('rehearsal:') for line in refused.value.lines)
        assert _main(built, checkout, '--clean', '--rehearse', str(folder)) == 1
        assert capsys.readouterr().out.splitlines()[0] == REHEARSAL_LINE.format(dir=folder.resolve())
    else:
        assert _end(built, checkout, accept=True, rehearse=folder) == 1
        assert 'rehearsal:' in capsys.readouterr().out
    assert _tree(tmp_path) == before


# --- refusals while a migration or its rollback is open (R2-I5, M6) ---

def test_apply_and_plan_refused_while_rollback_open(tmp_path, crash, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _open_rollback(built, checkout, crash)
    capsys.readouterr()
    before = _tree(tmp_path)
    wanted = f'migrate --rollback {STAMP}'
    assert any(wanted in line for line in migrate_plan.migrate_plan(built.env, checkout, None)[1])
    assert _apply(built, checkout, stamp=LATER_STAMP) == 1 and wanted in capsys.readouterr().out
    assert any(wanted in line for line in migrate_plan.old_install(built.env)) and _tree(tmp_path) == before
    assert _rollback(built, checkout, accept=True) == 0
    assert not any(wanted in line for line in migrate_plan.migrate_plan(built.env, checkout, None)[1])


def test_apply_other_stamp_refused_while_any_rollback_open(tmp_path, crash, capsys):
    """Review T10a: rollback A killed after new_dirs (new folders gone, M2 passes): apply B would migrate over the
    pre-run state, and a later `--rollback A` (open: no listing) would delete B's work."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _open_rollback(built, checkout, crash, ('rollback:new_dirs', 'after'))
    capsys.readouterr()
    before = _tree(tmp_path)
    wanted = f'migrate --rollback {STAMP}'
    assert _apply(built, checkout, stamp=LATER_STAMP) == 1 and wanted in capsys.readouterr().out
    assert any(wanted in line for line in migrate_plan.migrate_plan(built.env, checkout, LATER_STAMP)[1])
    assert _tree(tmp_path) == before


@pytest.mark.parametrize('point', [(MARKERS_POINT, 'after'), ('rollback:new_dirs', 'after')])
def test_plain_rollback_refused_while_migrate_rollback_open(tmp_path, crash, point):
    """Review T10a: an open migrate rollback leaves the resolver on the old record: refused before any manifest."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _open_rollback(built, checkout, crash, point)
    before = _tree(tmp_path)
    with pytest.raises(Refusal) as refused:
        rolling.main(built.claude, built.claude, checkout, False, [], NOW)
    assert f'migrate --rollback {STAMP}' in str(refused.value) and _tree(tmp_path) == before


def _install_folder(built, from_commit: str) -> Path:
    """A backup folder as an install writes it, where the current installer reads (the record's folder)."""
    record = planning.record_path(built.claude)
    folder = record.parent / 'backup' / INSTALL_FOLDER
    folder.mkdir(parents=True)
    manifest = {'record_before': record.read_text(encoding='utf-8'), 'from_commit': from_commit,
                'to_commit': LATER_COMMIT, 'items': []}
    (folder / applying.MANIFEST).write_text(json.dumps(manifest), encoding='utf-8')
    (folder / applying.INSTALL_DONE_MARK).write_text('installed\n', encoding='utf-8')
    return folder


def test_plain_rollback_names_migrate_rollback(tmp_path, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    old_commit = json.loads((built.claude / OLD_STATE / INSTALLED_FILE).read_text(encoding='utf-8'))['commit']
    _install_folder(built, old_commit)
    wanted = f'migrate --rollback {STAMP}'
    for pending in (True, False):  # the install still pending, then done: its manifest starts from the old commit
        if not pending:
            (_stamp_dir(built) / PENDING_FILE).unlink()
        with pytest.raises(Refusal) as refused:
            rolling.main(built.claude, built.claude, checkout, False, [], NOW)
        assert wanted in str(refused.value)
    capsys.readouterr()
    assert load_installer().main(['rollback'], env=built.env, now=NOW, **installer_kwargs(checkout)) == 1
    assert wanted in capsys.readouterr().out
    end_side.refuse_migration_install(built.claude, built.claude, {'from_commit': LATER_COMMIT})  # a later install
    assert _rollback(built, checkout, accept=True) == 0
    end_side.refuse_migration_install(built.claude, built.claude, {'from_commit': old_commit})  # rolled back


# --- the command line ---

def test_cli_end_and_clean_dispatch(tmp_path, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    capsys.readouterr()
    assert _main(built, checkout, '--end', '--check') == 0 and capsys.readouterr().out == 'LISTED 0\n'
    assert _main(built, checkout, '--end', '--stamp', STAMP) == 0
    capsys.readouterr()
    assert _main(built, checkout, '--clean') == 0 and str(_stamp_dir(built)) in capsys.readouterr().out
    assert _stamp_dir(built).is_dir()


@pytest.mark.parametrize('flags', [['--end', '--apply'], ['--end', '--clean'], ['--end', '--rollback'],
                                   ['--clean', '--check'], ['--clean', '--accept-loss'], ['--clean', '--stamp', STAMP]])
def test_cli_end_and_clean_flag_combinations_refused(tmp_path, seams, capsys, flags):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    before = _tree(tmp_path)
    assert _main(built, checkout, *flags) == 1 and _tree(tmp_path) == before
