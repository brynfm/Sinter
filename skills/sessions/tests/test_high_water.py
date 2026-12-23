"""j325 S1 T14 (R1, R17, R21; rev 2.5 N1, N6, N9; rev 2.6; Q3, Q4; Rulings F5, T01 M1, M4): high-water records, their
shared reader (outside_hook_high_water) and writer (sessions_high_water). conftest points ROOT at a temp folder and
refuses both real path seams."""
# testing-select: entry test
# (test_one_real_profile_dir reads every file)
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_high_water as reader
import sessions
import sessions_files
import sessions_high_water as high_water
from helpers import NOW, project

SKILL = Path(__file__).resolve().parent.parent / 'skill'
REPO = SKILL.parent.parent.parent
CLAUDE = '0b1c2d3e-4f50-4617-8293-a4b5c6d7e8f9'  # a Claude conversation id
OTHER_CLAUDE = '1c2d3e4f-5a6b-4c7d-8e9f-a0b1c2d3e4f5'  # its id after a /clear
REASON = 'test-raise'
BAD_IDS = ('../../x', 'a/b', 'a\\b', 'a:b', '.', '..', 'con', 'NUL', 'Com1', 'lpt9', 'aux.json', 'a.', '', 'x' * 129,
           'a b', 'external.' + '0' * 32)


def root() -> Path:
    return reader.ROOT


def record(session_id: str) -> Path:
    return root() / f'{reader.file_id(session_id)}.json'


def marker(session_id: str) -> Path:
    return root() / reader.KNOWN / reader.file_id(session_id)


def put(session_id: str, text: str) -> None:
    """A record file written by hand, its marker first."""
    marker(session_id).parent.mkdir(parents=True, exist_ok=True)
    marker(session_id).write_bytes(b'')
    record(session_id).write_text(text, encoding='utf-8')


def known_as_file() -> None:
    """`known/` replaced by a plain file: no marker can be written there, a record still reads."""
    known = root() / reader.KNOWN
    for each in known.iterdir():
        each.unlink()
    known.rmdir()
    known.write_bytes(b'')


def write(tmp_path, sid, previous=None):
    """A session's register write; after a /clear or fork (`previous`) its row takes the new id."""
    folder = project(tmp_path)
    payload = {'sessionId': sid, 'note': 'notes.', 'name': None, 'formerIds': [previous] if previous else []}
    before = folder / '.claude' / 'session-roles' / f'{previous}.json' if previous else None
    sessions.write_session_file(folder, payload, previous=before, stamp='2026-12-12T10:00:00Z')


def ids(tmp_path):
    with sessions._reading(project(tmp_path)) as conn:
        return {row['conversation_id'] for row in conn.execute('SELECT conversation_id FROM sessions')}


def written(tmp_path):
    """Every file under the test's folder but the project conftest sets up (`work/`)."""
    return sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob('*')
                  if path.is_file() and path.relative_to(tmp_path).parts[0] != 'work')


def child(code, *argv, env=None, flags=('-I', '-B')):
    ran = subprocess.run([sys.executable, *flags, '-c', code, str(SKILL), *argv], capture_output=True, text=True,
                         timeout=60, env=env)
    assert ran.returncode == 0, ran.stderr[-2000:]
    return ran.stdout.strip()


def test_never_raised_session_is_none():
    assert reader.read_level('pi-a') is None  # no folder at all
    high_water.raise_to('pi-other', 'personal', REASON, NOW)
    assert reader.read_level('pi-a') is None  # the folder, no record or marker of its own


def test_raise_never_lowers():
    """raisedAt = the moment the level was reached: a later call that does not raise keeps it (M2), one that does
    stamps its own `now`."""
    later = NOW + timedelta(hours=1)
    assert high_water.raise_to('pi-a', 'personal', REASON, NOW) == 'personal'
    assert high_water.raise_to('pi-a', 'own', 'other-code', later) == 'personal'
    assert high_water.raise_to('pi-a', 'personal', REASON, later) == 'personal'
    assert reader.read_level('pi-a') == 'personal'
    data = json.loads(record('pi-a').read_text(encoding='utf-8'))
    assert data == {'level': 'personal', 'raisedAt': sessions._stamp(NOW), 'reasons': [REASON, 'other-code']}
    assert high_water.raise_to('pi-a', 'restricted', REASON, later) == 'restricted'
    assert reader.read_level('pi-a') == 'restricted'
    assert json.loads(record('pi-a').read_text(encoding='utf-8'))['raisedAt'] == sessions._stamp(later)


def test_known_missing_is_restricted():
    """R1: a marker whose record is gone (deleted, lost) reads the highest level."""
    high_water.raise_to('pi-a', 'own', REASON, NOW)
    record('pi-a').unlink()
    assert marker('pi-a').exists() and reader.read_level('pi-a') == 'restricted'


@pytest.mark.parametrize('data', [b'not json', b'[]', b'{"raisedAt": "x"}', b'\xff\xfe{', b''])
def test_corrupt_record_is_restricted(data):
    put('pi-a', '')
    record('pi-a').write_bytes(data)
    assert reader.read_level('pi-a') == 'restricted'
    record('pi-a').rename(root() / 'ag-a.json')
    assert reader.max_level_with_prefix('ag-') == 'restricted'


def test_unknown_level_value_is_restricted():
    put('pi-a', json.dumps({'level': 'secret', 'raisedAt': 'x', 'reasons': []}))
    put('ag-a', json.dumps({'level': ['own'], 'raisedAt': 'x', 'reasons': []}))
    assert reader.read_level('pi-a') == 'restricted' and reader.read_level('ag-a') == 'restricted'
    assert reader.max_level_with_prefix('ag-') == 'restricted'


def test_marker_written_before_record(monkeypatch):
    def refused(target, text):
        raise PermissionError('record write refused')
    monkeypatch.setattr(high_water, 'write_atomic', refused)
    with pytest.raises(high_water.HighWaterUnwritable):
        high_water.raise_to('pi-a', 'own', REASON, NOW)
    assert marker('pi-a').exists() and not record('pi-a').exists()
    assert reader.read_level('pi-a') == 'restricted'


def test_fork_inherits(tmp_path):
    """The re-keyed row carries its parent's level (R17: before the store write)."""
    write(tmp_path, 'pi-a')
    high_water.raise_to('pi-a', 'personal', REASON, NOW)
    write(tmp_path, 'pi-b', previous='pi-a')
    assert ids(tmp_path) == {'pi-b'}
    assert reader.read_level('pi-b') == 'personal'
    assert json.loads(record('pi-b').read_text(encoding='utf-8'))['reasons'] == [high_water.INHERITED]


def test_untainted_fork_writes_nothing(tmp_path):
    write(tmp_path, 'pi-a')
    write(tmp_path, 'pi-b', previous='pi-a')
    write(tmp_path, CLAUDE)  # a Claude /clear: no record in S1 (R17), nothing read high, nothing written
    write(tmp_path, OTHER_CLAUDE, previous=CLAUDE)
    assert not root().exists()
    high_water.inherit('pi-never', 'pi-c', NOW)
    assert not root().exists()


@pytest.mark.parametrize('session_id', BAD_IDS)
def test_id_with_separator_refused(session_id):
    """R1: an id no file can safely be named after -> None from file_id, `restricted` from read_level."""
    assert reader.file_id(session_id) is None
    assert reader.read_level(session_id) == 'restricted'


@pytest.mark.parametrize('session_id', ['pi-../../x', 'pi-a/b', 'pi-a\\b', 'pi-a:b', 'ag-a.', 'pi-' + 'x' * 126])
def test_refused_id_raise_writes_nothing(session_id):
    """A Pi or AG id (so the Claude refusal is not what stops it) no file can be named after: nothing written, the
    level it reads (`restricted`) returned."""
    assert high_water.raise_to(session_id, 'own', REASON, NOW) == 'restricted'
    assert not root().exists()


def test_reserved_names_refused_whatever_the_suffix():
    for session_id in ('con', 'CON', 'prn', 'aux', 'nul', 'com1', 'COM9', 'lpt1', 'Lpt9', 'nul.x', 'con.json'):
        assert reader.file_id(session_id) is None, session_id
    for session_id in ('com0', 'com10', 'console', 'pi-con', 'nully'):
        assert reader.file_id(session_id) == session_id


def test_external_id_file_name_safe(tmp_path):
    name = '../evil:name\\x'
    expected = 'external.' + hashlib.sha256(name.encode('utf-8')).hexdigest()[:32]
    assert reader.file_id('external:' + name) == expected
    assert high_water.raise_to('external:' + name, 'personal', REASON, NOW) == 'personal'
    assert written(tmp_path) == [f'high-water/{expected}.json', f'high-water/known/{expected}']
    assert reader.read_level('external:' + name) == 'personal'


def test_record_writer_refuses_claude_session_before_s6(tmp_path):
    """R17 hardening (rev 2.5 N9): one explicit raise, never `assert`: `python -O` refuses too."""
    with pytest.raises(high_water.ClaudeRecordRefused) as refused:
        high_water.raise_to(CLAUDE, 'personal', REASON, NOW)
    assert not re.search(r'(?i)\bstage\b|\bS\d\b', str(refused.value))  # M5: plain words, no plan stages
    assert issubclass(high_water.ClaudeRecordRefused, high_water.HighWaterUnwritable)
    assert not root().exists()
    code = ('import sys; sys.path.insert(0, sys.argv[1]); from datetime import datetime, timezone; '
            'from pathlib import Path; import outside_hook_high_water as reader; import sessions_high_water as hw; '
            'reader.ROOT = Path(sys.argv[2])\n'
            'try:\n hw.raise_to(sys.argv[3], "personal", "x", datetime.now(timezone.utc))\n'
            'except hw.ClaudeRecordRefused:\n print("refused")')
    assert child(code, str(tmp_path / 'optimised'), CLAUDE, flags=('-I', '-B', '-O')) == 'refused'
    assert not (tmp_path / 'optimised').exists()


def test_harness_from_row_id():
    """M4: the writer's `record_harness` (raises on a Claude id) never shares a name with
    sessions_outside_rows.harness_of (returns None for one)."""
    for session_id, harness in (('pi-x', 'pi'), ('ag-x', 'antigravity'), ('external:n', 'external')):
        assert high_water.record_harness(session_id) == harness
        assert high_water.raise_to(session_id, 'own', REASON, NOW) == 'own'
        assert reader.read_level(session_id) == 'own'
    for session_id in (CLAUDE, 'pi-', 'session-x'):
        with pytest.raises(high_water.ClaudeRecordRefused):
            high_water.record_harness(session_id)
        with pytest.raises(high_water.ClaudeRecordRefused):
            high_water.raise_to(session_id, 'own', REASON, NOW)
        high_water.inherit('pi-x', session_id, NOW)  # T14 C1: a Claude child inherits nothing in S1
        assert reader.read_level(session_id) is None
    assert not hasattr(high_water, 'harness_of')


@pytest.mark.parametrize('folder', ['unreadable', 'unresolvable'])
def test_claude_rekey_skips_inherit(tmp_path, monkeypatch, folder):
    """T14 C1: S1 writes no Claude record (R17), so a Claude /clear re-key never inherits, even where the parent reads
    `restricted` (folder unreadable, or no root: a uid with no passwd entry). S6 removes the skip. An outside child
    still fails closed (test_unwritable_inherit_blocks_rekey)."""
    write(tmp_path, CLAUDE)
    if folder == 'unreadable':
        blocker = tmp_path / 'a-file'
        blocker.write_bytes(b'')
        monkeypatch.setattr(reader, 'ROOT', blocker)
    else:
        def missing():
            raise OSError('no profile folder')
        monkeypatch.setattr(reader, 'ROOT', None)
        monkeypatch.setattr(reader, 'PROFILE_DIR', missing)
        monkeypatch.setattr(reader, 'PASSWD_HOME', missing)
    assert reader.read_level(CLAUDE) == 'restricted'
    write(tmp_path, OTHER_CLAUDE, previous=CLAUDE)
    assert ids(tmp_path) == {OTHER_CLAUDE}
    assert written(tmp_path) == (['a-file'] if folder == 'unreadable' else [])


@pytest.mark.parametrize('step', ['write_atomic', '_stored'])
def test_concurrent_raise_never_lowers(monkeypatch, step):
    """I1: raise_to reads and writes under the record's lock. A second raise of the same id while the first holds it
    (at its write, or between its read and write) refuses (fails closed); unlocked, the first's write would land
    `personal` over the second's `restricted`."""
    monkeypatch.setattr(high_water, 'LOCK_WAIT_S', 0)
    real = getattr(high_water, step)
    started, nested = [], []

    def racing(*args):
        if not started:
            started.append(args)
            try:
                nested.append(high_water.raise_to('pi-a', 'restricted', REASON, NOW))
            except high_water.HighWaterUnwritable as refusal:
                nested.append(refusal)
        return real(*args)
    monkeypatch.setattr(high_water, step, racing)
    assert high_water.raise_to('pi-a', 'personal', REASON, NOW) == 'personal'
    assert len(nested) == 1 and isinstance(nested[0], high_water.HighWaterUnwritable), nested
    assert reader.read_level('pi-a') == 'personal'
    assert sorted(path.name for path in root().iterdir()) == [reader.KNOWN, 'pi-a.json']  # lock removed after


def test_raise_and_inherit_need_no_project(tmp_path, monkeypatch):
    """Item 6: ids, ROOT and now only: no project, sessions.db, coordinator or caller lookup (S2's `pi session` raise
    verb and a Pi fork call them as they are)."""
    nowhere = tmp_path / 'nowhere'
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    for seam in ('_reading', '_writing', 'project_root'):
        monkeypatch.setattr(sessions_files, seam, lambda *args, **kwargs: pytest.fail('a project lookup'))
    assert high_water.raise_to('pi-a', 'personal', REASON, NOW) == 'personal'
    high_water.inherit('pi-a', 'pi-b', NOW)
    assert reader.read_level('pi-b') == 'personal'
    assert list(nowhere.iterdir()) == []


def test_reader_imports_no_sessions_module():
    code = ('import sys; sys.path.insert(0, sys.argv[1]); before = set(sys.modules); import outside_hook_high_water; '
            'print(sorted(m for m in set(sys.modules) - before if m.split(".")[0] not in sys.stdlib_module_names '
            'and not m.startswith("outside_hook_")))')
    assert child(code) == '[]'


@pytest.mark.parametrize('module', ['outside_hook_high_water', 'sessions_high_water', 'sessions_files',
                                    'sessions_outside_takeover', 'sessions_outside_rows', 'sessions_external',
                                    'sessions_outside', 'sessions_trust_floor'])
def test_new_modules_import_first(module):
    """Ruling F5: each imports first in a fresh interpreter (no import cycle), writing nothing."""
    assert child(f'import sys; sys.path.insert(0, sys.argv[1]); import {module}; print("ok")') == 'ok'


def test_unwritable_raise_raises(tmp_path, monkeypatch):
    blocker = tmp_path / 'a-file'
    blocker.write_bytes(b'')
    monkeypatch.setattr(reader, 'ROOT', blocker / 'high-water')
    with pytest.raises(high_water.HighWaterUnwritable, match='pi-a'):
        high_water.raise_to('pi-a', 'own', REASON, NOW)
    assert blocker.read_bytes() == b'' and written(tmp_path) == ['a-file']


def test_unwritable_inherit_blocks_rekey(tmp_path):
    """R17: an inherit that fails makes write_session_file raise before the re-key."""
    write(tmp_path, 'pi-a')
    high_water.raise_to('pi-a', 'personal', REASON, NOW)
    known_as_file()
    with pytest.raises(high_water.HighWaterUnwritable):
        write(tmp_path, 'pi-b', previous='pi-a')
    assert ids(tmp_path) == {'pi-a'} and not record('pi-b').exists()


def test_unreadable_folder_is_restricted(tmp_path, monkeypatch):
    """Q4: an unreadable high-water folder or `known/` listing -> restricted; only a missing folder -> None."""
    assert reader.read_level('pi-a') is None and reader.max_level_with_prefix('ag-') is None
    high_water.raise_to('pi-b', 'own', REASON, NOW)
    known_as_file()
    assert reader.read_level('pi-b') == 'own'  # its record still reads
    assert reader.read_level('pi-a') == 'restricted' and reader.max_level_with_prefix('ag-') == 'restricted'
    blocker = tmp_path / 'a-file'
    blocker.write_bytes(b'')
    monkeypatch.setattr(reader, 'ROOT', blocker)
    assert reader.read_level('pi-a') == 'restricted' and reader.max_level_with_prefix('ag-') == 'restricted'


def test_folder_under_a_file_is_restricted(tmp_path, monkeypatch):
    """Q4: a high-water folder whose parent is a file (Windows reports path-not-found) is no missing folder."""
    blocker = tmp_path / 'a-file'
    blocker.write_bytes(b'')
    monkeypatch.setattr(reader, 'ROOT', blocker / 'high-water')
    assert reader.read_level('pi-a') == 'restricted' and reader.max_level_with_prefix('ag-') == 'restricted'


def test_read_level_lists_no_folder(monkeypatch):
    """M3: read_level looks the id's record and marker up by name: no folder listed, so its cost stays flat however
    many ids were ever raised. A folder whose lookup is denied still reads `restricted` (Q4)."""
    high_water.raise_to('pi-b', 'own', REASON, NOW)
    with monkeypatch.context() as listing:
        for name in ('scandir', 'listdir'):
            listing.setattr(reader.os, name, lambda *args, **kwargs: pytest.fail('a folder listed'))
        assert reader.read_level('pi-a') is None and reader.read_level('pi-b') == 'own'
    real_stat = os.stat

    def denying(folder):
        def stat(path, *args, **kwargs):
            if Path(path) == folder:
                raise PermissionError(f'denied: {path}')
            return real_stat(path, *args, **kwargs)
        return stat
    for folder in (root(), root() / reader.KNOWN):
        with monkeypatch.context() as stat_denied:
            stat_denied.setattr(reader.os, 'stat', denying(folder))
            assert reader.read_level('pi-a') == 'restricted', folder


def test_unresolvable_folder_is_restricted(monkeypatch):
    """No profile folder or passwd home: every read fails closed, every write refuses."""
    def missing():
        raise OSError('no profile folder')
    monkeypatch.setattr(reader, 'ROOT', None)
    monkeypatch.setattr(reader, 'PROFILE_DIR', missing)
    monkeypatch.setattr(reader, 'PASSWD_HOME', missing)
    assert reader.read_level('pi-a') == 'restricted' and reader.max_level_with_prefix('ag-') == 'restricted'
    with pytest.raises(high_water.HighWaterUnwritable):
        high_water.raise_to('pi-a', 'own', REASON, NOW)
    assert reader.ROOT is None  # a failure is never cached


def test_max_level_with_prefix():
    """Rev 2.5 N1: max over every `ag-` record and bare `known/ag-*` marker; other prefixes ignored."""
    assert reader.max_level_with_prefix('ag-') is None
    high_water.raise_to('pi-c', 'restricted', REASON, NOW)
    assert reader.max_level_with_prefix('ag-') is None
    high_water.raise_to('ag-a', 'own', REASON, NOW)
    high_water.raise_to('ag-b', 'personal', REASON, NOW)
    assert reader.max_level_with_prefix('ag-') == 'personal'
    (root() / reader.KNOWN / 'ag-z').write_bytes(b'')  # a marker whose record is gone
    assert reader.max_level_with_prefix('ag-') == 'restricted'
    assert reader.max_level_with_prefix('pi-') == 'restricted'


def test_env_cannot_move_high_water(tmp_path, monkeypatch):
    """I1: CLAUDE_CONFIG_DIR, HOME, USERPROFILE, LOCALAPPDATA, SINTER_* moved -> the same folder on win32 and linux;
    an old `cide` folder is never read."""
    profile, home = tmp_path / 'profile', tmp_path / 'home'
    monkeypatch.setattr(reader, 'PROFILE_DIR', lambda: profile)
    monkeypatch.setattr(reader, 'PASSWD_HOME', lambda: home)
    expected = {'win32': profile / 'AppData' / 'Local' / 'sinter' / 'high-water',
                'linux': home / '.local' / 'state' / 'sinter' / 'high-water'}
    assert {platform: reader.high_water_root(platform) for platform in expected} == expected
    moved = tmp_path / 'moved'
    for name in ('CLAUDE_CONFIG_DIR', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'XDG_STATE_HOME',
                 'SINTER_STATE', 'SINTER_HIGH_WATER', 'SINTER_PI_STATE'):
        monkeypatch.setenv(name, str(moved / name))
    assert {platform: reader.high_water_root(platform) for platform in expected} == expected
    stale = json.dumps({'level': 'restricted', 'raisedAt': 'x', 'reasons': []})
    for base in (profile / 'AppData' / 'Local' / 'cide', home / '.local' / 'state' / 'cide', moved / 'LOCALAPPDATA'
                 / 'sinter', moved / 'CLAUDE_CONFIG_DIR' / 'sinter'):
        (base / 'high-water' / 'known').mkdir(parents=True)
        (base / 'high-water' / 'pi-a.json').write_text(stale, encoding='utf-8')
    monkeypatch.setattr(reader, 'ROOT', None)
    assert reader.read_level('pi-a') is None and reader.ROOT == expected['win32' if sys.platform == 'win32'
                                                                         else 'linux']


@pytest.mark.skipif(sys.platform != 'win32', reason='the process token profile folder is Windows only')
def test_real_profile_dir_ignores_userprofile(tmp_path):
    """Rev 2.6 (T1 step 5): the real seam reads the token's profile folder, never USERPROFILE. Baseline (T01 M1): a
    second child with the env unchanged (this process's seam is refused). Each child prints a digest of the folder
    and whether it sits under the moved env's folder: the path itself never reaches the log. Reads, writes nothing."""
    code = ('import hashlib, json, sys; sys.path.insert(0, sys.argv[1]); import outside_hook_high_water as reader; '
            'found = str(reader.high_water_root()); print(json.dumps({"digest": hashlib.sha256(found.encode())'
            '.hexdigest(), "moved": found.lower().startswith(sys.argv[2].lower()), "cached": reader.ROOT}))')
    fake = tmp_path / 'fakehome'
    env = {**os.environ, 'USERPROFILE': str(fake), 'LOCALAPPDATA': str(fake / 'AppData' / 'Local'),
           'HOMEDRIVE': fake.drive, 'HOMEPATH': str(fake)[len(fake.drive):]}
    moved = json.loads(child(code, str(fake), env=env))
    baseline = json.loads(child(code, str(fake)))
    assert moved == baseline and not moved['moved'] and moved['cached'] is None
    assert not fake.exists()


def test_root_not_resolved_at_import(monkeypatch):
    """Rev 2.5 N6, Q3: a fresh copy of the module imports with both real path calls refused, and leaves ROOT None;
    the first use resolves it through the getter and caches it there."""
    import ctypes

    def refused(*args, **kwargs):
        raise AssertionError('a path seam called at import')
    monkeypatch.setattr(ctypes, 'WinDLL', refused, raising=False)
    monkeypatch.setitem(sys.modules, 'pwd', None)  # `import pwd` fails
    spec = importlib.util.spec_from_file_location('high_water_fresh', SKILL / 'outside_hook_high_water.py')
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    assert fresh.ROOT is None
    base = Path('C:/fresh-profile') if sys.platform == 'win32' else Path('/fresh-home')
    fresh.PROFILE_DIR = fresh.PASSWD_HOME = lambda: base
    assert fresh.root() == fresh.high_water_root() == fresh.ROOT
    assert str(fresh.ROOT).startswith(str(base))


def test_one_real_profile_dir():
    """T01 M4: one real GetUserProfileDirectoryW call in shipped Python: any other module needing the profile folder
    (T21's placeholder) imports this one."""
    found = sorted(path.relative_to(REPO).as_posix() for folder in ('skills', 'sinterlib', 'hooks', 'pi')
                   if (REPO / folder).is_dir() for path in (REPO / folder).rglob('*.py')
                   if 'tests' not in path.parts and 'GetUserProfileDirectoryW' in path.read_text(encoding='utf-8',
                                                                                                errors='replace'))
    assert found == ['skills/sessions/skill/outside_hook_high_water.py']
    assert callable(reader.user_profile_dir) and callable(reader.passwd_home)  # the real seams, by public name
