"""Migrate, part 2 of T10 (spec M9 (c), F9, R5, M6 refusals): `--end` takes the files as they are now as the end
state, never silently (listing, one typed yes); `--clean` removes a stamp folder and the old state folders its marker
names CLEAN_AFTER_DAYS after its own end; plan and apply refuse while a rollback is open; plain rollback refuses the
migration install. Homes from old_home only (assert_old() first, in _home); seams from the earlier migrate tests."""
from __future__ import annotations

import json
import os
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from helpers import installer_kwargs, load_installer
from old_home import TOKENS_DB
from test_migrate_apply import STAMP, _home, _link_folder, seams  # noqa: F401 (autouse)
from test_migrate_rollback import _foreign, _never, _rollback, undo_seams  # noqa: F401 (autouse)
from test_migrate_steps import NOW, Crash, _apply, _old_folders, _stamp_dir, _tree, crash  # noqa: F401 (autouse)
from sinterlib import apply as applying
from sinterlib import config, migrate, migrate_end as end_side, migrate_plan
from sinterlib import plan as planning
from sinterlib import rollback as rolling
from sinterlib.config import Refusal
from sinterlib.migrate import PENDING_FILE
from sinterlib.migrate_end import CLEAN_AFTER_DAYS, CLEAN_FAILED
from sinterlib.migrate_plan import REHEARSAL_LINE, Refused
from sinterlib.migrate_rollback import MARKERS_POINT, NOTHING_TO_UNDO, RollbackRecord
from sinterlib.migrate_store import CLEANING_DIR, END_FILE, INSTALLED_FILE, RECORD_FILE, read_end
from sinterlib.old_names import MIGRATED_MARK, MIGRATION_DIR, NEW_STATE, OLD_STATE

LATER_STAMP = '20261216-120000'
STRAY_STAMP = '20261101-120000'  # a stamp folder no marker names
INSTALL_FOLDER = '2026-12-07_100000'  # an install's backup folder name, after old_home's BACKUP_STAMP
LATER_COMMIT = 'f' * 40
REAL_RMTREE = shutil.rmtree  # the fakes below call through to it


def _end(built, checkout, check=False, accept=False, confirm=_never, rehearse=None, stamp=STAMP, now=NOW) -> int:
    return end_side.migrate_end(built.env, checkout, stamp, check, accept, confirm, rehearse, now=now)


def _clean(built, days: int, rehearse=None) -> list[str]:
    return end_side.migrate_clean(built.env, NOW + timedelta(days=days), rehearse)


def _installs_ran(built) -> None:
    """Each harness's install passed: every pending.json lists none (as clear_pending leaves it); clean may go on."""
    for pending in (built.claude / MIGRATION_DIR).glob(f'*/{PENDING_FILE}'):
        pending.write_text(json.dumps({'harnesses': []}), encoding='utf-8')


def _main(built, checkout, *flags: str, now=NOW) -> int:
    return load_installer().main(['migrate', *flags], env=built.env, now=now, **installer_kwargs(checkout))


class PartRemove:
    """shutil.rmtree as clean calls it: the first path `arm` takes loses `doomed(path)` files, then PermissionError
    (a file held open, a read-only copy); every other call is the real rmtree. `calls` = each path asked."""

    def __init__(self, arm, doomed) -> None:
        self.arm, self.doomed, self.calls, self.fired = arm, doomed, [], False

    def __call__(self, path, *args, **kwargs):
        self.calls.append(Path(path))
        if not self.fired and self.arm(Path(path)):
            self.fired = True
            for each in self.doomed(Path(path)):
                each.unlink()
            raise PermissionError(13, 'held by another process', str(path))
        return REAL_RMTREE(path, *args, **kwargs)


def _cleaning(built) -> Path:
    return built.claude / MIGRATION_DIR / CLEANING_DIR


def _news(built) -> dict[Path, dict]:
    """Each new state folder (beside an old one) and its whole tree."""
    return {old.parent / NEW_STATE: _tree(old.parent / NEW_STATE) for old in _old_folders(built)
            if (old.parent / NEW_STATE).is_dir()}


def _out_of_reach(built, checkout, capsys, root: Path) -> None:
    """C-1: a stamp clean has started on is no rollback's: no half run, no open rollback, bare and named rollback
    (and --check) find nothing to undo, nothing written."""
    assert migrate_plan.half_runs(built.env) == []
    assert not any(MIGRATION_DIR in line for line in migrate_plan.old_install(built.env))
    end_side.refuse_open_rollback(built.claude)
    before = _tree(root)
    capsys.readouterr()
    for stamp in (None, STAMP):
        assert _rollback(built, checkout, stamp=stamp) == 0
        assert _rollback(built, checkout, check=True, stamp=stamp) == 0
    out = capsys.readouterr().out
    assert out.count(NOTHING_TO_UNDO) == 2 and out.count('LISTED 0') == 2 and _tree(root) == before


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


def test_end_names_default_stamp(tmp_path, capsys):
    """M-8 since 7fd723c: no --stamp = the last used one: one line names it (stderr under --check: stdout = LISTED)."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    capsys.readouterr()
    assert _end(built, checkout, check=True, stamp=None) == 0
    out = capsys.readouterr()
    assert out.out == 'LISTED 0\n' and out.err.splitlines() == [f'stamp {STAMP}: the last used (another: '
                                                                 f'`migrate --end --stamp <stamp>`)']
    assert _end(built, checkout, stamp=None) == 0
    assert capsys.readouterr().out.splitlines()[0] == end_side.DEFAULT_STAMP.format(stamp=STAMP)
    assert _end(built, checkout) == 0 and f'stamp {STAMP}:' not in capsys.readouterr().out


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
    _installs_ran(built)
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


def test_clean_leaves_stamp_while_install_pending(tmp_path):
    """Review N3: a direct --clean past the days while pending.json still lists a harness leaves the stamp (the
    plain-rollback guard reads it) and the old folders, one line naming each pending harness; gone once none is."""
    built, checkout = _home(tmp_path / 'home')
    assert _apply(built, checkout) == 0
    stamp_dir, olds = _stamp_dir(built), _present(_old_folders(built))
    pending = json.loads((stamp_dir / PENDING_FILE).read_text(encoding='utf-8'))['harnesses']
    assert pending and olds
    before = _tree(tmp_path)
    lines = _clean(built, CLEAN_AFTER_DAYS * 3)
    assert _tree(tmp_path) == before
    assert [line for line in lines if str(stamp_dir) in line and all(name in line for name in pending)]
    (stamp_dir / PENDING_FILE).write_text(json.dumps({'harnesses': pending[1:]}), encoding='utf-8')
    assert _clean(built, CLEAN_AFTER_DAYS * 3) and stamp_dir.is_dir() and _present(olds) == olds
    _installs_ran(built)
    assert _clean(built, CLEAN_AFTER_DAYS * 3) and not stamp_dir.exists() and _present(olds) == []


def test_clean_ignores_rolled_back_stamp(tmp_path):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0 and _rollback(built, checkout) == 0  # stamp A, rolled back at NOW
    assert migrate.migrate_apply(built.env, checkout, NOW + timedelta(days=10), LATER_STAMP, None) == 0  # B live
    _installs_ran(built)
    olds = _present(_old_folders(built))
    lines = _clean(built, CLEAN_AFTER_DAYS - 1)  # review T10b M-2: kept before its days from the finish
    assert _stamp_dir(built).is_dir() and any(line.startswith(f'kept {_stamp_dir(built)}') for line in lines)
    _clean(built, CLEAN_AFTER_DAYS)
    assert not _stamp_dir(built).exists()
    assert _stamp_dir(built, LATER_STAMP).is_dir() and _present(olds) == olds
    _clean(built, CLEAN_AFTER_DAYS + 10)
    assert not _stamp_dir(built, LATER_STAMP).exists() and _present(olds) == []


def test_clean_counts_from_marker_stamp_end(tmp_path):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _installs_ran(built)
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


def test_clean_never_removes_through_a_link(tmp_path, monkeypatch):
    """Review T10b M-1: rmtree is never asked for a linked folder (nor anything else of that stamp); a recorder pins
    the guard, since rmtree itself refuses a top-level link."""
    built, checkout = _home(tmp_path / 'home')
    assert _apply(built, checkout) == 0
    _installs_ran(built)
    linked, target = built.local / OLD_STATE, tmp_path / 'elsewhere'
    shutil.move(str(linked), str(target))
    _link_folder(linked, target)
    kept = sorted(path.relative_to(target) for path in target.rglob('*'))
    remover = PartRemove(lambda path: False, list)
    monkeypatch.setattr(end_side.shutil, 'rmtree', remover)
    lines = _clean(built, CLEAN_AFTER_DAYS)
    assert linked not in remover.calls and remover.calls == []
    assert sorted(path.relative_to(target) for path in target.rglob('*')) == kept and kept
    assert any(str(linked) in line and 'link' in line for line in lines) and _stamp_dir(built).is_dir()
    assert _present(_old_folders(built)) == _old_folders(built)


def test_clean_leaves_half_run_stamp_a_marker_names(tmp_path, crash):
    """Review T10b M-2: a half run the new folders' marker names is left, one line naming its rollback."""
    built, checkout = _home(tmp_path)
    crash.armed = ('end', 'before')
    with pytest.raises(Crash):
        _apply(built, checkout)
    assert any(new.joinpath(MIGRATED_MARK).is_file() for new in _news(built))
    before = _tree(tmp_path)
    lines = _clean(built, CLEAN_AFTER_DAYS * 3)
    assert _tree(tmp_path) == before and any(f'migrate --rollback {STAMP}' in line for line in lines)


def test_clean_failing_in_old_folder_leaves_no_rollback(tmp_path, monkeypatch, capsys, undo_seams):
    """Review T10b C-1 (a), M-2: rmtree fails part way inside an old folder: the stamp is already out of every
    rollback reader's reach, --clean exits 2, the new folders untouched; the next clean finishes."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _installs_ran(built)
    olds, news = _present(_old_folders(built)), _news(built)
    first = olds[0]
    remover = PartRemove(lambda path: path == first,
                         lambda path: [sorted(each for each in path.rglob('*') if each.is_file())[0]])
    monkeypatch.setattr(end_side.shutil, 'rmtree', remover)
    capsys.readouterr()
    assert _main(built, checkout, '--clean', now=NOW + timedelta(days=CLEAN_AFTER_DAYS)) == 2
    out = capsys.readouterr().out
    assert remover.fired and any(line.startswith(f'{CLEAN_FAILED} {first}') for line in out.splitlines())
    assert not _stamp_dir(built).exists() and (_cleaning(built) / STAMP).is_dir() and first.is_dir()
    assert 'migrate --rollback' not in out
    _out_of_reach(built, checkout, capsys, tmp_path)
    lines = _clean(built, CLEAN_AFTER_DAYS)
    assert not any(line.startswith(CLEAN_FAILED) for line in lines) and _present(olds) == []
    assert not _cleaning(built).exists() and not (built.claude / MIGRATION_DIR / STAMP).exists()
    assert {new: _tree(new) for new in news} == news and migrate_plan.half_runs(built.env) == []


def test_clean_failing_in_moved_stamp_names_no_rollback(tmp_path, monkeypatch, capsys, undo_seams):
    """Review T10b C-1 (b): rmtree fails inside the stamp folder after its record and end went: no line names
    `migrate --rollback`, no rollback takes it; the next clean finishes."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _installs_ran(built)
    olds, news = _present(_old_folders(built)), _news(built)
    remover = PartRemove(lambda path: path.parent.name == CLEANING_DIR,
                         lambda path: [path / RECORD_FILE, path / END_FILE])
    monkeypatch.setattr(end_side.shutil, 'rmtree', remover)
    lines = _clean(built, CLEAN_AFTER_DAYS)
    assert remover.fired and any(line.startswith(CLEAN_FAILED) for line in lines) and _present(olds) == []
    assert not any('migrate --rollback' in line for line in lines) and migrate_plan.half_runs(built.env) == []
    _out_of_reach(built, checkout, capsys, tmp_path)
    lines = _clean(built, CLEAN_AFTER_DAYS)
    assert not any('migrate --rollback' in line or line.startswith(CLEAN_FAILED) for line in lines)
    assert not _cleaning(built).exists() and {new: _tree(new) for new in news} == news


def test_clean_rename_failing_removes_nothing(tmp_path, monkeypatch, capsys):
    """C-1 ruling: the stamp folder cannot be moved out of reach -> nothing removed, exit 2, the next clean retries."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _installs_ran(built)
    real_rename = os.rename

    def rename(source, target):
        if Path(source) == _stamp_dir(built):
            raise PermissionError(13, 'held by another process', str(source))
        return real_rename(source, target)
    monkeypatch.setattr(os, 'rename', rename)
    before = _tree(tmp_path)
    capsys.readouterr()
    assert _main(built, checkout, '--clean', now=NOW + timedelta(days=CLEAN_AFTER_DAYS)) == 2
    assert f'{CLEAN_FAILED} {_stamp_dir(built)}' in capsys.readouterr().out and _tree(tmp_path) == before
    monkeypatch.setattr(os, 'rename', real_rename)
    assert _main(built, checkout, '--clean', now=NOW + timedelta(days=CLEAN_AFTER_DAYS)) == 0
    assert not _stamp_dir(built).exists() and _present(_old_folders(built)) == []


def test_clean_counts_a_folder_gone_as_removed(tmp_path, monkeypatch, capsys):
    """Review T10b M-3: a folder gone since judging (another spelling of one parent, a removal by hand) counts as
    removed: no failure line, the stamp folder goes, exit 0."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _installs_ran(built)
    olds = _present(_old_folders(built))
    first, second = olds[0], olds[1]

    def remove(path, *args, **kwargs):
        REAL_RMTREE(path, *args, **kwargs)
        if Path(path) == first:
            REAL_RMTREE(second)  # gone before its own turn
    monkeypatch.setattr(end_side.shutil, 'rmtree', remove)
    capsys.readouterr()
    assert _main(built, checkout, '--clean', now=NOW + timedelta(days=CLEAN_AFTER_DAYS)) == 0
    assert CLEAN_FAILED not in capsys.readouterr().out
    assert _present(olds) == [] and not _stamp_dir(built).exists() and not _cleaning(built).exists()


def test_stamp_readers_skip_dot_folders(tmp_path, crash, capsys, undo_seams):
    """C-1 ruling: a dot-folder in the migration folder (clean's CLEANING_DIR is one) is no stamp: no half run, no
    open rollback, never the default stamp, never judged by clean; here one holds an open rollback's files."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _open_rollback(built, checkout, crash)
    os.rename(_stamp_dir(built), built.claude / MIGRATION_DIR / '.hidden')
    before = _tree(tmp_path)
    assert migrate_plan.half_runs(built.env) == []
    end_side.refuse_open_rollback(built.claude)
    capsys.readouterr()
    assert _rollback(built, checkout, stamp=None) == 0 and NOTHING_TO_UNDO in capsys.readouterr().out
    assert _clean(built, CLEAN_AFTER_DAYS * 3) == [] and _tree(tmp_path) == before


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
        rolling.main(built.claude, built.claude, checkout, False, [], NOW, migration=built.claude,
                     harness=config.CLAUDE)
    assert f'migrate --rollback {STAMP}' in str(refused.value) and _tree(tmp_path) == before


def _install_folder(built, from_commit: str, data: Path | None = None) -> Path:
    """A backup folder as an install writes it, where the current installer reads (the record's folder)."""
    record = planning.record_path(data or built.claude)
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
            rolling.main(built.claude, built.claude, checkout, False, [], NOW, migration=built.claude,
                         harness=config.CLAUDE)
        assert wanted in str(refused.value)
    capsys.readouterr()
    assert load_installer().main(['rollback'], env=built.env, now=NOW, **installer_kwargs(checkout)) == 1
    assert wanted in capsys.readouterr().out
    later = {'from_commit': LATER_COMMIT}
    end_side.refuse_migration_install(built.claude, built.claude, later, config.CLAUDE)  # a later install
    assert _rollback(built, checkout, accept=True) == 0
    end_side.refuse_migration_install(built.claude, built.claude, {'from_commit': old_commit}, config.CLAUDE)


@pytest.mark.parametrize('case', ['pending', 'old_commit', 'rollback_open'])
def test_plain_rollback_antigravity_names_migrate_rollback(tmp_path, capsys, case):
    """Review T10b I-1: Antigravity's write root is its plugin folder; both guards read migrate's own root and check
    Antigravity in pending.json: (a) its install pending, (b) its newest manifest from the old commit, (c) a migrate
    rollback open (killed right after it started). The command line takes no `rollback --harness` and refuses
    Antigravity first (NOT_FOR_ANTIGRAVITY, with the Claude record set aside so Antigravity is the one recorded): pinned."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    pending = json.loads((_stamp_dir(built) / PENDING_FILE).read_text(encoding='utf-8'))['harnesses']
    assert config.ANTIGRAVITY in pending
    old_commit = json.loads((built.gemini / OLD_STATE / INSTALLED_FILE).read_text(encoding='utf-8'))['commit']
    _install_folder(built, old_commit, built.gemini)
    if case != 'pending':
        (_stamp_dir(built) / PENDING_FILE).unlink()
    if case == 'rollback_open':
        RollbackRecord(_stamp_dir(built)).start(NOW)
    before = _tree(tmp_path)
    write_root, data = config.harness_dirs(built.env, config.ANTIGRAVITY)
    with pytest.raises(Refusal) as refused:
        rolling.main(write_root, data, checkout, False, [], NOW, migration=config.config_dir(built.env),
                     harness=config.ANTIGRAVITY)
    assert f'migrate --rollback {STAMP}' in str(refused.value) and _tree(tmp_path) == before
    claude_record = planning.record_path(built.claude)
    claude_record.rename(claude_record.with_name(claude_record.name + '.aside'))
    assert config.select_harness(None, built.env).name == config.ANTIGRAVITY
    capsys.readouterr()
    before = _tree(tmp_path)
    assert load_installer().main(['rollback'], env=built.env, now=NOW, **installer_kwargs(checkout)) == 1
    out = capsys.readouterr().out
    if case == 'rollback_open':  # a half run: the old-install gate refuses first (spec line 110, review T13a I-1)
        assert f'migrate --rollback {STAMP}' in out.splitlines()[0], out
    else:
        assert out == config.NOT_FOR_ANTIGRAVITY.format(what='rollback') + '\n'
    assert _tree(tmp_path) == before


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
