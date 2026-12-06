"""Migrate, part 1 (spec M1, M2, M3 sources, M7 refusals, rehearsal guards R3): the plan writes nothing but plan.txt,
every refusal comes before a write, the saved set covers M3, a rehearsal keeps every root under DIR, the names verb
gets the validated env. Homes from old_home only (assert_old() first); every outside call faked in `seams`."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import installer_kwargs, load_installer
from old_home import SESSIONS_SKILL, TEST_SLUG, build_old_home, store_file
from test_migrate_plugins import FakeClaude, _checkout
from sinterlib import config, migrate_plan, migrate_plugins, migrate_quiet, migrate_store
from sinterlib.migrate_plan import (
    DISK_MARGIN, PLAN_FILE, REHEARSAL_LINE, ROLLBACK_FILE, STEPS, USED_STAMP_FILES, NamesResult, Refused)
from sinterlib.migrate_quiet import Proc
from sinterlib.migrate_store import RECORD_FILE, Record, SavedSources
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_AG_PLUGIN, NEW_ENV_PREFIX, NEW_MARKETPLACE, NEW_STATE, OLD_AG_PLUGIN,
    OLD_ENV_PREFIX, OLD_MARKETPLACE, OLD_STATE)

sys.path.insert(0, str(SESSIONS_SKILL))
import sessions_base  # noqa: E402
import sessions_rename_names  # noqa: E402

STAMP = '20261206-120000'
SIZES = re.compile(r'^sizes on the volume of (.+): copy (\d+) bytes, saved set (\d+) bytes, free disk (\d+) bytes$')
OUTSIDE_PID = 4242
ONE_VOLUME = 'one volume'


class FakeSessions:
    """RUN_SESSIONS in-process: the real rename-names verb on the projects folder it is given; records args and env.
    `reply` = (exit, text) instead of the verb; `forbidden` = a call fails the test (a db was about to be opened)."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.reply: tuple[int, str] | None = None
        self.forbidden = False

    def __call__(self, args, env):
        self.calls.append((list(args), dict(env)))
        assert not self.forbidden, 'RUN_SESSIONS called: a database was about to be opened'
        if self.reply is not None:
            return self.reply
        flags = list(args[2:])
        folder = flags[flags.index('--projects-folder') + 1] if '--projects-folder' in flags else None
        only = flags[flags.index('--project') + 1] if '--project' in flags else None  # rollback: one db each (M-7)
        said: list[str] = []
        try:
            code = sessions_rename_names.run_rename_names(
                Path(only or folder), folder, flags[flags.index('--from-prefix') + 1],
                flags[flags.index('--to-prefix') + 1], '--apply' in flags, '--json' in flags, say=said.append,
                only=only)
        except sessions_base.Refusal as error:
            return 2, json.dumps({'error': str(error)})
        return code, '\n'.join(said)


def _disk(faked, path) -> tuple[str, int]:
    """FREE_DISK keyed by path: (volume, free) of the first `disks` folder holding it, else one volume with `free`."""
    for folder, disk in faked.disks.items():
        if _norm(path) == _norm(folder) or _norm(path).startswith(_norm(folder) + os.sep):
            return disk
    return ONE_VOLUME, faked.free


@pytest.fixture(autouse=True)
def seams(monkeypatch, tmp_path):
    """Every seam migrate calls out through, faked: names verb, claude, process list, real home, free disk, claude
    lookup, install's predicted writes and refusals (the real view: test_migrate_install), managed folders."""
    faked = SimpleNamespace(sessions=FakeSessions(), claude=FakeClaude(), procs=[Proc(os.getpid(), 0, 'python.exe',
                                                                                       'python', None)],
                            real_home=tmp_path / 'real' / 'home', free=1 << 50, disks={},
                            claude_exe=tmp_path / 'bin' / 'claude', predicted=[], install_refusals=[], managed=[])
    monkeypatch.setattr(migrate_plan, 'RUN_SESSIONS', faked.sessions)
    monkeypatch.setattr(migrate_plugins, 'RUN_CLAUDE', faked.claude)
    monkeypatch.setattr(migrate_quiet, 'LIST_PROCESSES', lambda: list(faked.procs))
    monkeypatch.setattr(migrate_plan, 'REAL_HOME', lambda: faked.real_home)
    monkeypatch.setattr(migrate_plan, 'FREE_DISK', lambda path: _disk(faked, path))
    monkeypatch.setattr(migrate_plan, 'FIND_CLAUDE', lambda env: faked.claude_exe)
    monkeypatch.setattr(migrate_plan, 'INSTALL_PREDICTED', lambda env, checkout: list(faked.predicted))
    monkeypatch.setattr(migrate_plan, 'INSTALL_REFUSALS', lambda env, checkout: list(faked.install_refusals))
    monkeypatch.setattr(config, 'managed_folders', lambda: list(faked.managed))
    return faked


def _home(root: Path, **options):
    built = build_old_home(root, **options)
    built.assert_old()
    return built, _checkout(built.checkout, built.plugins)


def _plan(built, checkout, stamp=None, rehearse=None):
    return migrate_plan.migrate_plan(built.env, checkout, stamp, rehearse)


def _files(root: Path) -> dict[str, tuple[bytes, int]]:
    """Every file under `root`: bytes and mtime."""
    return {str(path): (path.read_bytes(), path.stat().st_mtime_ns) for path in sorted(root.rglob('*')) if path.is_file()}


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def _edit_record(claude: Path, **changes) -> None:
    """The old record with `changes`; a value None drops the key."""
    path = claude / OLD_STATE / 'installed.json'
    record = json.loads(path.read_text(encoding='utf-8'))
    for key, value in changes.items():
        if value is None:
            record.pop(key, None)
        else:
            record[key] = value
    _write_json(path, record)


def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _volume_sizes(lines: list[str]) -> dict[str, tuple[int, int, int]]:
    """Each sizes line: the path naming its volume -> (copy, saved, free)."""
    found = [SIZES.match(line) for line in lines]
    return {match.group(1): tuple(int(value) for value in match.groups()[1:]) for match in found if match}


def _sizes(lines: list[str]) -> tuple[int, int, int]:
    found = _volume_sizes(lines)
    assert len(found) == 1, lines
    return next(iter(found.values()))


def _link_folder(link: Path, target: Path) -> None:
    """A directory junction (Windows) or symlink at `link` to `target`; skips the test when the OS allows neither."""
    if sys.platform == 'win32':
        import _winapi
        try:
            _winapi.CreateJunction(str(target), str(link))
            return
        except OSError:
            pass
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f'no junction nor symlink can be made here: {error}')


def _rehearsal(tmp_path: Path):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    return built, checkout, folder


# --- the plan ---

def test_plan_writes_nothing_lists_every_step(tmp_path):
    built, checkout = _home(tmp_path)
    before = _files(tmp_path)
    lines, refusals = _plan(built, checkout)
    assert refusals == []
    assert _files(tmp_path) == before
    for step in STEPS:
        assert any(line.startswith(f'{step}:') for line in lines), step
    for parent in (built.claude, built.gemini, built.local):
        assert any(str(parent / NEW_STATE) in line for line in lines if line.startswith('state:'))
    assert any(str(built.project) in line for line in lines if line.startswith('names:'))


def test_plan_with_stamp_writes_only_plan_txt(tmp_path):
    built, checkout = _home(tmp_path)
    before = _files(tmp_path)
    lines, refusals = _plan(built, checkout, STAMP)
    plan_file = built.claude / MIGRATION_DIR / STAMP / PLAN_FILE
    after = _files(tmp_path)
    assert refusals == [] and set(after) - set(before) == {str(plan_file)}
    assert {key: value for key, value in after.items() if key != str(plan_file)} == before
    assert plan_file.read_text(encoding='utf-8').splitlines() == lines


def test_plan_refuses_new_state_dir_with_more_than_tests(tmp_path):
    built, checkout = _home(tmp_path)
    (built.claude / NEW_STATE / 'tests' / TEST_SLUG).mkdir(parents=True)
    assert _plan(built, checkout)[1] == []
    (built.claude / NEW_STATE / 'handoffs').mkdir()
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and 'handoffs' in refusals[0] and str(built.claude / NEW_STATE) in refusals[0]


NEW_NAMES = {  # spec M2d: every other new name apply would create
    'gemini_state': lambda built: built.gemini / NEW_STATE,
    'local_state': lambda built: built.local / NEW_STATE,
    'cache': lambda built: built.claude / 'plugins' / 'cache' / NEW_MARKETPLACE,
    'data': lambda built: built.claude / 'plugins' / 'data' / f'coordinator-{NEW_MARKETPLACE}',
    'store': lambda built: built.claude / 'plugins' / 'store' / store_file('coordinator', NEW_MARKETPLACE),
    'ag_plugin': lambda built: built.gemini / 'config' / 'plugins' / NEW_AG_PLUGIN,
    'ag_data': lambda built: built.gemini / 'antigravity' / 'plugin_data' / NEW_AG_PLUGIN,
}


@pytest.mark.parametrize('name', sorted(NEW_NAMES))
def test_plan_refuses_each_pre_existing_new_name(tmp_path, name):
    built, checkout = _home(tmp_path)
    path = NEW_NAMES[name](built)
    if name == 'store':
        _write_json(path, {})
    else:
        path.mkdir(parents=True)
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and str(path) in refusals[0]


@pytest.mark.parametrize('name', USED_STAMP_FILES)
def test_plan_refuses_used_stamp_naming_a_new_one(tmp_path, name):
    built, checkout = _home(tmp_path)
    stamp_dir = built.claude / MIGRATION_DIR / STAMP
    data = {RECORD_FILE: {'done': list(STEPS)}, ROLLBACK_FILE: {'finished': '2026-12-06T12:00:00'}}.get(name, {})
    _write_json(stamp_dir / name, data)
    before = _files(tmp_path)
    refusals = _plan(built, checkout, STAMP)[1]
    assert _files(tmp_path) == before
    assert len(refusals) == 1 and STAMP in refusals[0]
    assert re.search(r'--stamp (\S+)', refusals[0]).group(1) != STAMP


@pytest.mark.parametrize('stamp', ['.', '..', 'a/b', 'a b', '', 'x.', '-x', '.x', 'NUL', 'con.txt', 'Com1', 'lpt9.log',
                                   'aux.tar.gz'])
def test_plan_refuses_stamp_text_outside_its_letters(tmp_path, stamp):
    """T9a M5: a letter or digit first, no dot last (Windows drops it), no device name with or without extension."""
    built, checkout = _home(tmp_path)
    before = _files(tmp_path)
    refusals = _plan(built, checkout, stamp)[1]
    assert len(refusals) == 1 and 'stamp' in refusals[0] and _files(tmp_path) == before


@pytest.mark.parametrize('stamp', [STAMP, 'console', 'nul1', 'com10', 'a.b-c_d', '9'])
def test_stamp_text_accepts_folder_names(tmp_path, stamp):
    assert migrate_plan.stamp_refusals(stamp, tmp_path / stamp) == []


def test_plan_refuses_half_run_naming_rollback(tmp_path, seams):
    built, checkout = _home(tmp_path)
    half = built.claude / MIGRATION_DIR / STAMP
    half.mkdir(parents=True)
    Record(half).mark(STEPS[0])
    seams.sessions.forbidden = True
    before = _files(tmp_path)
    refusals = _plan(built, checkout, 'other-stamp')[1]
    assert _files(tmp_path) == before
    assert len(refusals) == 1 and f'migrate --rollback {STAMP}' in refusals[0]
    _write_json(half / ROLLBACK_FILE, {'finished': '2026-12-06T12:30:00'})  # rolled back: a used stamp, no half run
    seams.sessions.forbidden = False
    assert _plan(built, checkout)[1] == []


def _migrated(built) -> None:
    for parent in (built.claude, built.gemini):
        (parent / NEW_STATE).mkdir(exist_ok=True)
        (parent / NEW_STATE / MIGRATED_MARK).write_text(STAMP, encoding='utf-8')


@pytest.mark.parametrize('case', ['old', 'translated', 'uninstalled_after_migrate', 'half_run', 'rolled_back'])
def test_old_install_rule(tmp_path, case):
    """I-6: an old record counts only with no translated record and no marker in its new folder; a half run counts."""
    built, _ = _home(tmp_path)
    if case == 'translated':
        for parent in (built.claude, built.gemini):
            shutil.copy2(parent / OLD_STATE / 'installed.json', (parent / NEW_STATE).mkdir() or parent / NEW_STATE)
    if case in ('uninstalled_after_migrate', 'half_run', 'rolled_back'):
        _migrated(built)  # an uninstall after migrate deletes the new record only (uninstall.py)
    if case in ('half_run', 'rolled_back'):
        (built.claude / MIGRATION_DIR / STAMP).mkdir(parents=True)
        Record(built.claude / MIGRATION_DIR / STAMP).mark(STEPS[0])
    if case == 'rolled_back':
        _write_json(built.claude / MIGRATION_DIR / STAMP / ROLLBACK_FILE, {'finished': '2026-12-06T12:30:00'})
    lines = migrate_plan.old_install(built.env)
    if case == 'old':
        assert len(lines) == 2 and all(any(str(parent / OLD_STATE) in line for line in lines)
                                       for parent in (built.claude, built.gemini))
    elif case == 'half_run':
        assert len(lines) == 1 and f'migrate --rollback {STAMP}' in lines[0]
    else:
        assert lines == []


@pytest.mark.parametrize('case', ['migrated', 'empty'])
def test_idempotent_no_op_when_nothing_old(tmp_path, seams, case):
    if case == 'migrated':
        built, checkout = _home(tmp_path)
        _migrated(built)
        env = built.env
    else:
        env = {'USERPROFILE': str(tmp_path / 'home'), 'HOME': str(tmp_path / 'home'),
               'LOCALAPPDATA': str(tmp_path / 'local'), 'APPDATA': str(tmp_path / 'appdata')}
        checkout = tmp_path / 'checkout'
    seams.sessions.forbidden = True
    seams.procs.append(Proc(OUTSIDE_PID, 1, 'Code.exe', 'Code.exe', None))  # no-op: no quiet check needed
    before = _files(tmp_path)
    lines, refusals = migrate_plan.migrate_plan(env, checkout, None)
    assert refusals == [] and lines == [migrate_plan.NOTHING_OLD] and _files(tmp_path) == before


def test_plan_prints_copy_saved_sizes_and_free_disk(tmp_path, seams):
    built, checkout = _home(tmp_path)
    seams.free = 123456789012
    lines, refusals = _plan(built, checkout)
    copy, saved, free = _sizes(lines)
    assert refusals == [] and free == seams.free
    left_out = {'claude': ('tests', 'notice'), 'gemini': (), 'local': ('pi/work', 'llama/models', 'llama/build-x')}
    expected_copy = 0
    for kind, parent in (('claude', built.claude), ('gemini', built.gemini), ('local', built.local)):
        skipped = [_norm(parent / OLD_STATE / part) for part in left_out[kind]]
        expected_copy += sum(path.stat().st_size for path in (parent / OLD_STATE).rglob('*') if path.is_file()
                             and not any(_norm(path).startswith(skip + os.sep) for skip in skipped))
    plugins = built.claude / 'plugins'
    saved_files = [built.claude / 'settings.json', *plugins.glob('*.json'),
                   *(plugins / 'store').glob(f'*_{OLD_MARKETPLACE}-*'),
                   *(plugins / 'data').glob(f'*-{OLD_MARKETPLACE}/**/*'),
                   *(built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN).rglob('*'),
                   *(built.gemini / 'antigravity' / 'plugin_data' / OLD_AG_PLUGIN).rglob('*'),
                   *migrate_plan.vscode_base(built.env).glob('Code*/User/settings.json'),
                   built.project / '.claude' / 'session-roles' / 'sessions.db']
    assert copy == expected_copy and copy > 0
    assert saved == sum(path.stat().st_size for path in saved_files if path.is_file()) and saved > 0


def test_plan_refuses_low_disk(tmp_path, seams):
    built, checkout = _home(tmp_path)
    copy, saved, _ = _sizes(_plan(built, checkout)[0])
    seams.free = copy + saved + DISK_MARGIN
    assert _plan(built, checkout)[1] == []
    seams.free -= 1
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and 'free disk' in refusals[0]


def test_plan_refuses_low_disk_per_volume(tmp_path, seams):
    """T9a M2: the saved set lands on the stamp folder's volume, each state copy on its new folder's: each volume
    holds its own share + margin."""
    built, checkout = _home(tmp_path)
    copy, saved, _ = _sizes(_plan(built, checkout, STAMP)[0])
    local_new = built.local / NEW_STATE
    seams.disks = {built.local: ('L', 1 << 50)}
    found = _volume_sizes(_plan(built, checkout, STAMP)[0])
    stamp_dir = str(built.claude / MIGRATION_DIR / STAMP)
    assert set(found) == {stamp_dir, str(local_new)}
    local_copy, local_saved, _ = found[str(local_new)]
    stamp_copy, stamp_saved, _ = found[stamp_dir]
    assert local_copy > 0 and local_saved == 0 and stamp_saved == saved and local_copy + stamp_copy == copy
    seams.free = stamp_copy + saved + DISK_MARGIN
    seams.disks = {built.local: ('L', local_copy + DISK_MARGIN - 1)}
    refusals = _plan(built, checkout, STAMP)[1]
    assert len(refusals) == 1 and 'free disk' in refusals[0] and str(local_new) in refusals[0]
    seams.disks = {built.local: ('L', local_copy + DISK_MARGIN)}
    assert _plan(built, checkout, STAMP)[1] == []


def test_free_disk_reads_the_nearest_existing_parent(tmp_path):
    volume, free = migrate_plan._free_disk(tmp_path / 'not' / 'yet')
    assert volume == str(tmp_path.stat().st_dev) and free > 0


@pytest.mark.parametrize('case', ['write_set_outside', 'nothing_old'])
def test_plan_txt_only_when_write_set_passed_and_something_old(tmp_path, seams, case):
    """T9a M1: a rehearsal write-set refusal writes nothing (plan.txt included); a no-op makes no stamp folder."""
    built, checkout, folder = _rehearsal(tmp_path)
    if case == 'write_set_outside':
        seams.predicted = [tmp_path / 'outside' / 'settings.json']
    else:
        _migrated(built)
    before = _files(tmp_path)
    refusals = _plan(built, checkout, STAMP, rehearse=folder)[1]
    assert bool(refusals) == (case == 'write_set_outside'), refusals
    assert _files(tmp_path) == before and not (built.claude / MIGRATION_DIR).exists()


@pytest.mark.parametrize('where', ['main', 'drop_in'])
def test_plan_refuses_managed_old_marketplace(tmp_path, seams, where):
    built, checkout = _home(tmp_path / 'machine')
    folder = tmp_path / 'managed'
    seams.managed = [folder]
    _write_json(folder / 'managed-settings.json', {'permissions': {'allow': []}})
    assert _plan(built, checkout)[1] == []
    if where == 'main':
        path = _write_json(folder / 'managed-settings.json', {'extraKnownMarketplaces': {OLD_MARKETPLACE: {}}})
    else:
        path = _write_json(folder / 'managed-settings.d' / '10-policy.json',
                           {'strictKnownMarketplaces': [{'name': OLD_MARKETPLACE}]})
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and str(path) in refusals[0]


@pytest.mark.parametrize('triggered', [True, False])
def test_plan_refuses_missing_claude_only_when_triggered(tmp_path, seams, triggered):
    built, checkout = _home(tmp_path, **({} if triggered else {'plugins': {}, 'marketplace': False}))
    seams.claude_exe = None
    refusals = _plan(built, checkout)[1]
    if triggered:
        assert len(refusals) == 1 and 'claude' in refusals[0]
    else:
        assert refusals == []


@pytest.mark.parametrize('triggered', [True, False])
def test_plan_refuses_missing_mods_only_when_triggered(tmp_path, triggered):
    built, _ = _home(tmp_path, **({} if triggered else {'plugins': {}, 'marketplace': False}))
    bare = tmp_path / 'bare'
    bare.mkdir()
    refusals = _plan(built, bare)[1]
    assert refusals == ([refusals[0]] if triggered else []) and (not triggered or str(bare / 'mods') in refusals[0])


@pytest.mark.parametrize('refusal', ['scope', 'options'])
def test_plan_refuses_non_user_scope_and_other_config_keys(tmp_path, refusal):
    built, checkout = _home(tmp_path, **({'scope': 'project'} if refusal == 'scope' else {}))
    if refusal == 'options':
        settings = json.loads((built.claude / 'settings.json').read_text(encoding='utf-8'))
        settings['pluginConfigs'][f'coordinator@{OLD_MARKETPLACE}']['extra'] = 1
        _write_json(built.claude / 'settings.json', settings)
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and ('scope project' if refusal == 'scope' else 'extra') in refusals[0]


# --- the saved set (M3) ---

def _vscode(built, flavour: str, *rest: str) -> Path:
    path = migrate_plan.vscode_base(built.env).joinpath(flavour, 'User', *rest, 'settings.json')
    if not path.exists():
        _write_json(path, {'workbench.colorTheme': 'x'})
    return path


def _plugins(built) -> Path:
    return built.claude / 'plugins'


M3_LINES = {  # item -> (SavedSources field, plant and return the path)
    'settings': ('files', lambda built, seams: built.claude / 'settings.json'),
    'settings_local_absent': ('files', lambda built, seams: built.claude / 'settings.local.json'),
    'known_marketplaces': ('files', lambda built, seams: _plugins(built) / 'known_marketplaces.json'),
    'installed_plugins': ('files', lambda built, seams: _plugins(built) / 'installed_plugins.json'),
    'cli_volatile_absent': ('files', lambda built, seams: _plugins(built) / migrate_store.CLI_VOLATILE[0]),
    'other_top_level_json': ('files', lambda built, seams: _write_json(_plugins(built) / 'other.json', {})),
    'store': ('files', lambda built, seams: _plugins(built) / 'store' / store_file('coordinator', OLD_MARKETPLACE)),
    'data': ('dirs', lambda built, seams: _plugins(built) / 'data' / f'coordinator-{OLD_MARKETPLACE}'),
    'antigravity_plugin': ('dirs', lambda built, seams: built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN),
    'antigravity_data': ('dirs', lambda built, seams: built.gemini / 'antigravity' / 'plugin_data' / OLD_AG_PLUGIN),
    'vscode': ('files', lambda built, seams: _vscode(built, 'Code')),
    'vscode_profile': ('files', lambda built, seams: _vscode(built, 'Code', 'profiles', 'p1')),
    'vscode_insiders': ('files', lambda built, seams: _vscode(built, 'Code - Insiders')),
    'sessions_db': ('sqlite', lambda built, seams: built.project / '.claude' / 'session-roles' / 'sessions.db'),
    'install_predicted': ('files', lambda built, seams: seams.predicted.append(built.claude / 'CLAUDE.md')
                          or built.claude / 'CLAUDE.md'),
}


@pytest.mark.parametrize('item', sorted(M3_LINES))
def test_saved_set_covers_each_m3_line(tmp_path, seams, item):
    built, checkout = _home(tmp_path)
    kind, plant = M3_LINES[item]
    path = plant(built, seams)
    names = migrate_plan.names_plan(built.env, checkout)
    sources = migrate_plan.saved_sources(built.env, checkout, names)
    assert _norm(path) in {_norm(each) for each in getattr(sources, kind)}


def test_saved_set_covers_account_dirs(tmp_path):
    built, checkout = _home(tmp_path, accounts=('two',))
    sources = migrate_plan.saved_sources(built.env, checkout, [])
    account = built.account_dirs[0]
    assert {_norm(account / 'settings.json'), _norm(account / 'plugins' / 'installed_plugins.json')} <= {
        _norm(each) for each in sources.files}


def test_saved_set_excludes_state_folders_and_cache(tmp_path):
    built, checkout = _home(tmp_path)
    sources = migrate_plan.saved_sources(built.env, checkout, migrate_plan.names_plan(built.env, checkout))
    banned = [_norm(path) for path in (built.claude / OLD_STATE, built.gemini / OLD_STATE, built.local / OLD_STATE,
                                       built.claude / 'plugins' / 'cache' / OLD_MARKETPLACE)]
    every = [*sources.files, *sources.dirs, *sources.sqlite]
    assert every and (built.claude / 'plugins' / 'cache' / OLD_MARKETPLACE).is_dir()
    assert [path for path in every if any(_norm(path) == ban or _norm(path).startswith(ban + os.sep)
                                          for ban in banned)] == []


# --- the names verb (T4) ---

def test_run_sessions_gets_validated_env_not_os_environ(tmp_path, seams, monkeypatch):
    built, checkout = _home(tmp_path)
    monkeypatch.setenv(OLD_ENV_PREFIX + 'ACCOUNTS', 'from the process')
    monkeypatch.setenv('CLAUDE_PID', '1')
    names = migrate_plan.names_plan(built.env, checkout)
    assert [name.db for name in names if name.matches] == [built.project / '.claude' / 'session-roles' / 'sessions.db']
    ((args, env),) = seams.sessions.calls
    assert env == built.env
    assert args[:2] == [str(checkout / 'skills' / 'sessions' / 'skill' / 'sessions.py'), 'rename-names']
    assert args[args.index('--projects-folder') + 1] == built.projects.as_posix() and '--apply' not in args
    ran = []
    monkeypatch.setattr(subprocess, 'run', lambda command, **options: ran.append((command, options)) or
                        subprocess.CompletedProcess(command, 0, '[]', ''))
    assert migrate_plan._run_sessions(args, built.env) == (0, '[]')
    ((command, options),) = ran
    assert command == [sys.executable, *args] and options['env'] == built.env


NAMES_REPLIES = {  # carry 4: every result's error read (a dry run exits 0 with it); 2 and 3 are failures
    'dry_run_error': ((0, json.dumps([{'db': 'p/sessions.db', 'counts': {'sessions.name': 0}, 'renamed': [],
                                       'skipped': [], 'error': 'collision: oldp dev'}])), 'collision: oldp dev'),
    'refused': ((2, json.dumps({'error': 'a database is newer'})), 'refused before any write'),
    'failed': ((3, json.dumps([{'db': 'p/sessions.db', 'counts': {'sessions.name': 0}, 'renamed': [],
                                'skipped': [], 'error': 'disk I/O error'}])), 'failed during apply'),
}


@pytest.mark.parametrize('case', sorted(NAMES_REPLIES))
def test_names_refuses_each_error_and_exit_code(tmp_path, seams, case):
    built, checkout = _home(tmp_path)
    seams.sessions.reply, expected = NAMES_REPLIES[case]
    with pytest.raises(Refused) as caught:
        migrate_plan.names_plan(built.env, checkout)
    assert expected in '\n'.join(caught.value.lines)
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and expected in refusals[0]


@pytest.mark.parametrize('case', ['empty', 'missing'])
def test_names_plan_refuses_empty_projects_folder_in_real_run(tmp_path, seams, case):
    built, checkout = _home(tmp_path)
    _edit_record(built.claude, projects_folder='' if case == 'empty' else None)
    seams.sessions.forbidden = True
    with pytest.raises(Refused):
        migrate_plan.names_plan(built.env, checkout)
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and 'projects_folder' in refusals[0] and seams.sessions.calls == []


# --- the quiet check (M1) ---

def test_no_rehearse_quiet_check_unscoped(tmp_path, seams):
    built, checkout = _home(tmp_path / 'machine')
    seams.procs.append(Proc(OUTSIDE_PID, 1, 'Code.exe', 'Code.exe', str(tmp_path / 'elsewhere')))
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and f'pid {OUTSIDE_PID}' in refusals[0]


@pytest.mark.parametrize('where', ['old_prefix', 'new_prefix', 'default'])
def test_quiet_check_reads_pi_state_override(tmp_path, where):
    """carry 6: the Pi state override is honoured (either prefix), else the resolved local state's pi folder."""
    built, checkout = _home(tmp_path / 'machine')
    if where == 'default':
        runs = built.local / OLD_STATE / 'pi' / 'runs'
    else:
        prefix = OLD_ENV_PREFIX if where == 'old_prefix' else NEW_ENV_PREFIX
        built.env[prefix + 'PI_STATE'] = str(tmp_path / 'pistate')
        runs = tmp_path / 'pistate' / 'runs'
    _write_json(runs / 'r9.json', {'state': 'running'})
    refusals = _plan(built, checkout)[1]
    assert len(refusals) == 1 and 'r9' in refusals[0]


# --- rehearsal (R2-C1, R3 M-1..M-4) ---

def test_rehearse_prints_line_and_scopes_quiet_check(tmp_path, seams):
    built, checkout, folder = _rehearsal(tmp_path)
    seams.procs.append(Proc(OUTSIDE_PID, 1, 'Code.exe', 'Code.exe', str(tmp_path / 'elsewhere')))
    lines, refusals = _plan(built, checkout, rehearse=folder)
    assert lines[0] == REHEARSAL_LINE.format(dir=folder.resolve()) and refusals == []
    seams.procs.append(Proc(OUTSIDE_PID + 1, 1, 'Code.exe', 'Code.exe', str(folder / 'projects')))
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert len(refusals) == 1 and f'pid {OUTSIDE_PID + 1}' in refusals[0]


def test_rehearse_refuses_projects_folder_outside_dir_before_any_db_open(tmp_path, seams):
    built, checkout, folder = _rehearsal(tmp_path)
    outside = tmp_path / 'outside'
    shutil.copytree(built.projects, outside)
    _edit_record(built.claude, projects_folder=outside.as_posix())
    db = outside / built.project.name / '.claude' / 'session-roles' / 'sessions.db'
    before = (db.read_bytes(), db.stat().st_mtime_ns)
    seams.sessions.forbidden = True
    lines, refusals = _plan(built, checkout, rehearse=folder)
    assert lines == [REHEARSAL_LINE.format(dir=folder.resolve())]
    assert len(refusals) == 1 and 'projects_folder' in refusals[0]
    assert seams.sessions.calls == [] and (db.read_bytes(), db.stat().st_mtime_ns) == before


ROOTS_OUTSIDE = ('CLAUDE_CONFIG_DIR', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'checkout', 'record root',
                 'PI_STATE')


@pytest.mark.parametrize('name', ROOTS_OUTSIDE)
def test_rehearse_refuses_root_outside_dir(tmp_path, seams, name):
    built, checkout, folder = _rehearsal(tmp_path)
    outside = tmp_path / 'outside' / 'x'
    if name == 'checkout':
        checkout = _checkout(outside, built.plugins)
    elif name == 'record root':
        _edit_record(built.claude, root=outside.as_posix())
    elif name == 'PI_STATE':
        built.env[OLD_ENV_PREFIX + name] = str(outside)
    else:
        built.env[name] = str(outside)
    seams.sessions.forbidden = True
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert any(name in line and str(outside.resolve()) in line for line in refusals), refusals
    assert seams.sessions.calls == []


def test_rehearse_refuses_write_set_path_outside_dir(tmp_path, seams):
    built, checkout, folder = _rehearsal(tmp_path)
    outside = tmp_path / 'outside' / 'settings.json'
    seams.predicted = [outside]
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert len(refusals) == 1 and str(outside) in refusals[0]
    inside = folder / 'in'
    sources = SavedSources(files=[inside / 'a', outside], dirs=[tmp_path / 'outside' / 'd'],
                           sqlite=[tmp_path / 'outside' / 's.db'])
    names = [NamesResult(tmp_path / 'outside' / 'n.db', {'sessions.name': 1}, [], [], None)]
    refusals = migrate_plan.write_set_refusals(sources, names, tmp_path / 'outside' / 'stamp',
                                               [inside / 'new', tmp_path / 'outside' / 'new'], folder)
    named = ['settings.json', 'd', 's.db', 'n.db', 'stamp', 'new']
    assert len(refusals) == len(named) and all(str(tmp_path / 'outside' / part) in line
                                               for part, line in zip(named, refusals))


@pytest.mark.parametrize('record_root', [True, False])  # M5: an install given --root records it; one without, none
def test_old_record_roots_fallback_order(tmp_path, seams, record_root):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder, record_root=record_root)
    outside = (tmp_path / 'outside').as_posix()
    _write_json(built.claude / NEW_STATE / 'installed.json', {'projects_folder': outside, 'root': outside})
    projects = built.projects.as_posix()
    assert (migrate_plan.old_record_roots(built.claude)
            == migrate_plan.RecordRoots(projects if record_root else '', projects))  # the old record, never the new
    shutil.rmtree(built.claude / OLD_STATE)  # cleaned: only the new folder's record left
    assert migrate_plan.old_record_roots(built.claude) == migrate_plan.RecordRoots(outside, outside)
    seams.sessions.forbidden = True
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert any('projects_folder' in line for line in refusals) and seams.sessions.calls == []
    (built.claude / NEW_STATE / 'installed.json').unlink()
    assert migrate_plan.old_record_roots(built.claude) is None
    (built.gemini / OLD_STATE / 'installed.json').unlink()  # the Antigravity record is the last fallback (T9a M3)
    assert migrate_plan.record_roots(built.env) is None
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert any('install record' in line for line in refusals) and seams.sessions.calls == []


def test_antigravity_only_record_bounds_names_and_rehearsal(tmp_path, seams):
    """T9a M3: a machine with only the Antigravity install: its record's projects_folder bounds the names step (one
    helper for the rehearsal guard and the verb)."""
    built, checkout, folder = _rehearsal(tmp_path)
    (built.claude / OLD_STATE / 'installed.json').unlink()
    ag_projects = folder / 'ag-projects'
    shutil.copytree(built.projects, ag_projects)
    _edit_record(built.gemini, projects_folder=ag_projects.as_posix())
    assert migrate_plan.record_roots(built.env).projects_folder == ag_projects.as_posix()
    assert _plan(built, checkout, rehearse=folder)[1] == []
    args = seams.sessions.calls[-1][0]
    assert args[args.index('--projects-folder') + 1] == ag_projects.as_posix()
    outside = tmp_path / 'outside'
    _edit_record(built.gemini, projects_folder=outside.as_posix())
    seams.sessions.calls.clear()
    seams.sessions.forbidden = True
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert any('projects_folder' in line and str(outside.resolve()) in line for line in refusals), refusals
    assert seams.sessions.calls == []


@pytest.mark.parametrize('case', ['empty', 'missing'])
def test_rehearse_refuses_empty_projects_folder(tmp_path, seams, case):
    built, checkout, folder = _rehearsal(tmp_path)
    _edit_record(built.claude, projects_folder='' if case == 'empty' else None)
    seams.sessions.forbidden = True
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert len(refusals) == 1 and 'projects_folder' in refusals[0] and seams.sessions.calls == []


@pytest.mark.parametrize('case', ['drive_root', 'real_home_parent', 'real_config_parent', 'real_projects_parent'])
def test_rehearse_refuses_dir_drive_root_or_real_ancestor(tmp_path, seams, case):
    """R3 M-2 with carry 1: the real roots come from REAL_HOME (the OS), never env nor Path.home()."""
    built, checkout, _ = _rehearsal(tmp_path)
    real_projects = tmp_path / 'realprojects' / 'all'
    _write_json(seams.real_home / '.claude' / OLD_STATE / 'installed.json', {'projects_folder': real_projects.as_posix()})
    folder = {'drive_root': Path(tmp_path.anchor), 'real_home_parent': seams.real_home.parent,
              'real_config_parent': seams.real_home, 'real_projects_parent': real_projects.parent}[case]
    seams.sessions.forbidden = True
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert any(line.startswith(f'rehearsal: {folder.resolve()} ') for line in refusals), refusals
    assert seams.sessions.calls == []


def test_rehearse_refuses_old_state_folder_linked_outside_dir(tmp_path, seams):
    """T9a I1: the bulk moves take files out of each old state folder: a link there to a folder outside DIR would move
    real bulk into DIR, so the write set holds the old folders too (resolved)."""
    built, checkout, folder = _rehearsal(tmp_path)
    old = built.local / OLD_STATE
    outside = tmp_path / 'outside' / OLD_STATE
    outside.parent.mkdir()
    shutil.move(old, outside)
    _link_folder(old, outside)
    before = _files(tmp_path)
    refusals = _plan(built, checkout, STAMP, rehearse=folder)[1]
    assert len(refusals) == 1 and str(old) in refusals[0] and str(outside.resolve()) in refusals[0], refusals
    assert _files(tmp_path) == before and not (built.claude / MIGRATION_DIR).exists()


@pytest.mark.parametrize('linked, refused', [('llama', True), ('pi', True), ('llama/models', False)])
def test_rehearse_refuses_bulk_parent_linked_outside_dir(tmp_path, seams, linked, refused):
    """T9a I3: a bulk move renames each bulk path inside its parent: a link at `<old>/llama` or `<old>/pi` to outside DIR
    would move real models or Pi work into DIR, so each bulk parent is in the write set (resolved). A link at the bulk
    path itself moves whole (the link, not its target): allowed."""
    built, checkout, folder = _rehearsal(tmp_path)
    link = built.local / OLD_STATE / linked
    outside = tmp_path / 'outside' / link.name
    outside.parent.mkdir()
    shutil.move(link, outside)
    _link_folder(link, outside)
    before = _files(tmp_path)
    refusals = _plan(built, checkout, STAMP, rehearse=folder)[1]
    if not refused:
        assert refusals == []  # a plan with no refusal writes its plan.txt: no tree check here
        return
    assert len(refusals) == 1 and str(link) in refusals[0] and str(outside.resolve()) in refusals[0], refusals
    assert _files(tmp_path) == before and not (built.claude / MIGRATION_DIR).exists()


@pytest.mark.parametrize('mode', [[], ['--apply'], ['--rollback', STAMP]])
@pytest.mark.parametrize('value', ['', ' '])
def test_rehearse_empty_value_refused(tmp_path, seams, capsys, mode, value):
    """T9a I2: `--rehearse ""` (an unset shell variable) is given, not absent: refused in every mode, nothing read."""
    built, checkout = _home(tmp_path)
    parser = load_installer().build_parser(**installer_kwargs(tmp_path))
    args = parser.parse_args(['migrate', '--stamp', STAMP, *mode, '--rehearse', value])
    before = _files(tmp_path)
    assert migrate_plan.run_cli(args, built.env, checkout, None) == 1
    assert '--rehearse needs a folder' in capsys.readouterr().out
    assert seams.sessions.calls == [] and _files(tmp_path) == before and not (built.claude / MIGRATION_DIR).exists()


@pytest.mark.parametrize('case', ['vscode_appdata_windows', 'vscode_appdata_linux', 'xdg_linux'])
def test_vscode_folder_follows_vscode_order(tmp_path, seams, monkeypatch, case):
    """T9a M4: VS Code's own order: VSCODE_APPDATA, then the platform's (Linux: XDG_CONFIG_HOME before ~/.config);
    the variable used is a rehearsal root."""
    built, checkout, folder = _rehearsal(tmp_path)
    monkeypatch.setattr(migrate_plan, 'PLATFORM', 'win32' if case.endswith('windows') else 'linux')
    variable = 'XDG_CONFIG_HOME' if case == 'xdg_linux' else 'VSCODE_APPDATA'
    for name in ('VSCODE_APPDATA', 'XDG_CONFIG_HOME'):
        if name == variable or case == 'vscode_appdata_linux':  # both set: VSCODE_APPDATA wins
            built.env[name] = str(folder / name.lower())
    settings = _write_json(folder / variable.lower() / 'Code' / 'User' / 'settings.json', {})
    assert _norm(settings) in {_norm(path) for path in migrate_plan.saved_sources(built.env, checkout, []).files}
    outside = tmp_path / 'outside' / 'x'
    built.env[variable] = str(outside)
    seams.sessions.forbidden = True
    refusals = _plan(built, checkout, rehearse=folder)[1]
    assert any(variable in line and str(outside.resolve()) in line for line in refusals), refusals


@pytest.mark.parametrize('platform, folded', [('darwin', True), ('linux', False)])
def test_under_folds_case_where_the_file_system_does(tmp_path, monkeypatch, platform, folded):
    """T9a M6: macOS volumes ignore case: DIR typed `/users` holds `/Users/me`; Linux keeps case."""
    monkeypatch.setattr(migrate_plan, 'PLATFORM', platform)
    assert migrate_plan._under(tmp_path / 'Dir' / 'me', (tmp_path / 'dir').resolve()) is folded


def test_rehearse_dir_holding_confined_home_not_refused(confine_roots, seams):
    """carry 1: a rehearsal points USERPROFILE and HOME under DIR; DIR holding that home is no real ancestor."""
    base = confine_roots.base
    built, checkout = _home(base / 'machine')
    assert Path.home() == base / 'home'
    lines, refusals = _plan(built, checkout, rehearse=base)
    assert refusals == [] and lines[0] == REHEARSAL_LINE.format(dir=base.resolve())


# --- the installer's parser ---

def test_build_parser_matches_main(tmp_path, monkeypatch):
    installer = load_installer()
    kwargs = installer_kwargs(tmp_path)
    parser = installer.build_parser(**kwargs)
    assert parser.parse_args(['install', '--machine-file']).machine_file == str(tmp_path / config.LOCAL_LIST_DEFAULT)
    plan = parser.parse_args(['migrate'])
    assert (plan.apply, plan.stamp, plan.rollback, plan.rehearse) == (False, None, None, None)
    assert parser.parse_args(['migrate', '--rollback']).rollback == ''
    full = parser.parse_args(['migrate', '--apply', '--stamp', STAMP, '--moved-from', 'old', '--rollback', STAMP,
                              '--check', '--accept-loss', '--end', '--clean', '--verify', '--rehearse', 'dir'])
    assert (full.apply, full.stamp, full.moved_from, full.rollback, full.check, full.accept_loss, full.end, full.clean,
            full.verify, full.rehearse) == (True, STAMP, 'old', STAMP, True, True, True, True, True, 'dir')
    built_with = []
    real_build = installer.build_parser
    monkeypatch.setattr(installer, 'build_parser', lambda **options: built_with.append(options) or real_build(**options))
    ran = []
    monkeypatch.setattr(migrate_plan, 'run_cli', lambda args, env, checkout, now: ran.append(
        (args.command, args.stamp, env, checkout)) or 7)
    assert installer.main(['migrate', '--stamp', STAMP], env={'X': '1'}, **kwargs) == 7
    assert built_with == [kwargs] and ran == [('migrate', STAMP, {'X': '1'}, tmp_path)]
