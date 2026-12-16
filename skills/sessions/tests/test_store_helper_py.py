"""j325 S1 T8: the POSIX store helper (skills/sessions/skill/store/helper.py).

Subprocess tests run a tmp copy as `python -I` (or through T6's kit bootstrap, which sets SELF_TEXT) on a tmp store
with --store-root/--test-code; unit tests import the copy by path and patch its seams (EUID, STDIN_IS_TTY, OPEN_TTY,
STORE_ROOT_OF, SUDO_SETTINGS, FLUSH_INPUT, confirm). Never real sudo, never the real store. On Windows (no POSIX
ids) the owner and mode checks run as unit tests on built stat results; the POSIX-mode subprocess forms skip; a
junction stands in for the symlink. The parity test runs every T6 vector and extra edge cases through both rule
copies; the structure test compares the copied functions' normalised source."""
import ast
import hashlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_trust_change as change_module
from store_vectors import VECTORS, make_store, store_tree, vectors

LOCAL = change_module.privacy.DestinationFields(
    'pi', 'local-llama', 'http://127.0.0.1:8080/v1', 'openai-completions',
    (('openai-organization', 'org-a'), ('openai-project', 'proj-b')), 'acct-c',
    (('http', 'http://proxy-one.example:3128'),), ('/opt/llama/server', '--port', '8080'), True)
HELPER = Path(__file__).resolve().parent.parent / 'skill' / 'store' / 'helper.py'
CODE = 'k7m2p9qa'
POSIX = os.name == 'posix'
RULE = {'kind': 'rule', 'level': 'personal', 'old': None, 'new': 'org'}
PROJECT = 'git:' + 'c' * 40


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file(changes) -> dict:
    return {'schema': change_module.SCHEMA, 'changes': changes}


@pytest.fixture
def copy(tmp_path) -> Path:
    folder = tmp_path / 'kit'
    folder.mkdir()
    target = folder / 'helper.py'
    shutil.copyfile(HELPER, target)
    return target


@pytest.fixture
def helper(copy):
    spec = importlib.util.spec_from_file_location('store_helper_copy', copy)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _change_file(tmp_path: Path, data) -> tuple[Path, str]:
    raw = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=True, indent=1) + '\n').encode('ascii')
    path = tmp_path / f'change-{_sha(raw)[:12]}.json'
    path.write_bytes(raw)
    return path, _sha(raw)


def _run(copy: Path, change: Path, sha: str, store: Path, answer: str = CODE + '\n', boot: str | None = None,
         isolated: bool = True) -> subprocess.CompletedProcess:
    head = [sys.executable, *(['-I'] if isolated else []), *(['-c', boot] if boot else [])]
    argv = [*head, str(copy), str(change), '--change-sha256', sha, '--store-root', str(store), '--test-code', CODE]
    return subprocess.run(argv, input=answer.encode('ascii'), capture_output=True, timeout=60, cwd=copy.parent,
                          check=False)


def _boot(kit: Path) -> str:
    return change_module.kit_bootstrap(kit, _sha(kit.read_bytes()), 'linux')


def _tidy(store: Path) -> None:
    """POSIX: a umask of 002 would leave group write, which the helper refuses (as it should)."""
    if POSIX and store.exists():
        for path in [store, *store.rglob('*')]:
            os.chmod(path, 0o755 if path.is_dir() else 0o644)


def _store_from(tmp_path: Path, vector: Path) -> Path:
    store = tmp_path / 'store'
    make_store(vector / 'before', store)
    _tidy(store)
    return store


def _tree(folder: Path) -> dict[str, bytes]:
    if not folder.exists():
        return {}
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob('*') if path.is_file()}


def _err(ran: subprocess.CompletedProcess) -> str:
    return ran.stderr.decode('ascii')


def _write_store(store: Path, files: dict[str, object]) -> None:
    for name, data in files.items():
        path = store / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, indent=2).encode('ascii'))
    _tidy(store)


# --- vectors ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('vector', vectors('valid'), ids=lambda path: path.name)
def test_py_valid_vectors_write_what_shown(tmp_path, copy, vector):
    store = _store_from(tmp_path, vector)
    change, sha = _change_file(tmp_path, (vector / 'change.json').read_bytes())
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 0, _err(ran)
    out = ran.stdout.decode('ascii').splitlines()
    expected = (vector / 'expected_lines.txt').read_text(encoding='ascii').splitlines()
    assert out[0] == f'Store folder: {change_module.shown(str(store))}'
    assert out[1:1 + len(expected)] == expected
    actual, wanted = _tree(store), store_tree(vector / 'expected')
    assert set(actual) == set(wanted)
    for name, data in wanted.items():
        assert change_module.matches_expected(json.loads(data), json.loads(actual[name])), name


@pytest.mark.parametrize('vector', vectors('bad'), ids=lambda path: path.name)
def test_py_bad_vectors_exit_2(tmp_path, copy, vector):
    store = tmp_path / 'store'
    change, sha = _change_file(tmp_path, (vector / 'change.json').read_bytes())
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 2, _err(ran)
    assert (vector / 'reason.txt').read_text(encoding='ascii').strip() in _err(ran)
    assert ran.stdout == b'' and not store.exists()


@pytest.mark.parametrize('vector', vectors('stale'), ids=lambda path: path.name)
def test_py_stale_exit_3(tmp_path, copy, vector):
    """Focus 5: the other terminal applied first; `old` re-read -> exit 3, nothing written."""
    store = _store_from(tmp_path, vector)
    before = _tree(store)
    change, sha = _change_file(tmp_path, (vector / 'change.json').read_bytes())
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 3, _err(ran)
    expected = (vector / 'expected_lines.txt').read_text(encoding='ascii').splitlines()
    assert ran.stdout.decode('ascii').splitlines()[1:1 + len(expected)] == expected
    assert 'stale' in _err(ran) and _tree(store) == before == store_tree(vector / 'expected')


def test_py_stale_after_confirmation(tmp_path, helper, monkeypatch):
    """Focus 5: the other terminal writes while this one waits at the prompt: the re-read under the lock sees it."""
    store = tmp_path / 'store'
    _write_store(store, {'privacy-rules.json': {'schema': 1, 'rules': {'personal': 'machine'}}})
    change, sha = _change_file(tmp_path, _file([dict(RULE, old='machine')]))
    other = json.dumps({'schema': 1, 'rules': {'personal': 'open'}}).encode('ascii')

    def other_terminal_first(tty_in, tty_out, code, flush=None):
        (store / 'privacy-rules.json').write_bytes(other)
        _tidy(store)
        return True
    monkeypatch.setattr(helper, 'confirm', other_terminal_first)
    monkeypatch.setattr(sys, 'stdin', io.StringIO(CODE + '\n'))
    argv = [str(change), '--change-sha256', sha, '--store-root', str(store), '--test-code', CODE]
    assert helper.main(argv) == 3
    assert _tree(store) == {'privacy-rules.json': other}


def test_py_change_hash_mismatch_exit_2(tmp_path, copy):
    store = tmp_path / 'store'
    change, sha = _change_file(tmp_path, _file([RULE]))
    ran = _run(copy, change, 'ab' * 32, store)
    assert ran.returncode == 2 and 'sha256' in _err(ran)
    assert ran.stdout == b'' and not store.exists()


def test_py_canonical_mismatch_exit_2(tmp_path, copy):
    store = tmp_path / 'store'
    trust = change_module.trust_change(LOCAL, 'Local', None, 'org')
    fields = dict(trust['fields'], keyless=not trust['fields']['keyless'])
    canonical = trust['canonical'].replace('"provider":"local-llama"', '"provider":"elsewhere"')
    for forged, where in ((dict(trust, fields=fields), 'changes[0].fields'),
                          (dict(trust, canonical=canonical), 'changes[0].identity')):
        change, sha = _change_file(tmp_path, _file([forged]))
        ran = _run(copy, change, sha, store)
        assert ran.returncode == 2 and where in _err(ran), _err(ran)
    assert not store.exists()


# --- helper text: first run, update, acceptance (R19, N3) -------------------------------------------------------------

def test_first_run_copies_helper_and_hash(tmp_path, copy):
    store = tmp_path / 'store'
    change, sha = _change_file(tmp_path, _file([RULE]))
    ran = _run(copy, change, sha, store, boot=_boot(copy))
    assert ran.returncode == 0, _err(ran)
    kit = copy.read_bytes()
    assert (store / 'helper.py').read_bytes() == kit
    assert (store / 'helper.sha256').read_text(encoding='ascii').strip() == _sha(kit)
    held = _tree(store)
    newer = copy.parent / 'newer' / 'helper.py'  # another kit text: refused, never written over the store's
    newer.parent.mkdir()
    newer.write_bytes(kit + b'# newer\n')
    second, sha2 = _change_file(tmp_path, _file([dict(RULE, old='org', new='machine')]))
    ran = _run(newer, second, sha2, store, boot=_boot(newer))
    assert ran.returncode == 2 and _tree(store) == held
    ran = _run(store / 'helper.py', second, sha2, store)  # the store's own helper, by path: no SELF_TEXT
    assert ran.returncode == 0, _err(ran)
    assert (store / 'helper.py').read_bytes() == kit and (store / 'helper.sha256').read_bytes() == \
        held['helper.sha256']


def test_py_selftext_refused_when_store_holds_helper(tmp_path, copy):
    store = tmp_path / 'store'
    old = b'# the store helper\n'
    _write_store(store, {'helper.py': old, 'helper.sha256': (_sha(old) + '\n').encode('ascii')})
    held = _tree(store)
    change, sha = _change_file(tmp_path, _file([RULE]))
    ran = _run(copy, change, sha, store, boot=_boot(copy))
    assert ran.returncode == 2 and 'store setup --update-helper' in _err(ran), _err(ran)
    assert _tree(store) == held


def _update(old: bytes | None, text: str) -> dict:
    return {'kind': 'helper-update', 'oldSha256': None if old is None else _sha(old),
            'newSha256': _sha(text.encode('utf-8')), 'text': text}


def test_py_helper_update_writes_helper_and_hash(tmp_path, copy):
    store = tmp_path / 'store'
    old = b'# the old store helper\n'
    _write_store(store, {'helper.py': old, 'helper.sha256': (_sha(old) + '\n').encode('ascii')})
    held = _tree(store)
    kit = copy.read_bytes()
    other, sha = _change_file(tmp_path, _file([_update(old, '# not the running helper\n')]))
    ran = _run(copy, other, sha, store, boot=_boot(copy))
    assert ran.returncode == 2 and 'helper-update' in _err(ran) and _tree(store) == held
    change, sha = _change_file(tmp_path, _file([_update(old, kit.decode('utf-8')), RULE]))
    ran = _run(copy, change, sha, store, boot=_boot(copy))
    assert ran.returncode == 0, _err(ran)
    assert (store / 'helper.py').read_bytes() == kit
    assert (store / 'helper.sha256').read_text(encoding='ascii').strip() == _sha(kit)
    assert json.loads((store / 'privacy-rules.json').read_bytes())['rules'] == {'personal': 'org'}


def test_py_update_current_is_actual_bytes(tmp_path, copy):
    """helper.sha256 edited to match the update's oldSha256; the bytes differ: stale, nothing written."""
    store = tmp_path / 'store'
    actual, recorded = b'# the bytes on disk\n', b'# what the record claims\n'
    _write_store(store, {'helper.py': actual, 'helper.sha256': (_sha(recorded) + '\n').encode('ascii')})
    held = _tree(store)
    change, sha = _change_file(tmp_path, _file([_update(recorded, '# new helper\n')]))
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 3, _err(ran)
    assert _tree(store) == held


# --- store folder (owner, mode, symlink) ------------------------------------------------------------------------------

def _stat(mode: int, uid: int = 1000) -> os.stat_result:
    return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))


def test_py_preexisting_folder_refused(helper):
    """Unit (every OS): the verdict on a stat result; owner = root, or the euid in test runs."""
    verdict = helper.entry_verdict
    assert verdict(_stat(stat.S_IFDIR | 0o755), 1000, True) is None
    assert verdict(_stat(stat.S_IFREG | 0o644), 1000, False) is None
    assert verdict(_stat(stat.S_IFDIR | 0o777), 1000, True) == 'group or others may write'
    assert verdict(_stat(stat.S_IFDIR | 0o775), 1000, True) == 'group or others may write'
    assert verdict(_stat(stat.S_IFREG | 0o646), 1000, False) == 'group or others may write'
    assert 'owned by uid 501' in verdict(_stat(stat.S_IFDIR | 0o755, uid=501), 0, True)
    assert verdict(_stat(stat.S_IFLNK | 0o777), 1000, True) == 'a symlink'
    assert verdict(_stat(stat.S_IFREG | 0o644), 1000, True) == 'not a folder'
    assert verdict(_stat(stat.S_IFIFO | 0o644), 1000, False) == 'not a regular file'
    assert verdict(_stat(stat.S_IFDIR | 0o777), None, True) is None  # no POSIX ids (Windows test runs): type only


@pytest.mark.skipif(not POSIX, reason='POSIX modes: Windows has no group or other write bits')
def test_py_preexisting_folder_refused_posix(tmp_path, copy):
    store = tmp_path / 'store'
    _write_store(store, {'privacy-rules.json': {'schema': 1, 'rules': {}}})
    change, sha = _change_file(tmp_path, _file([RULE]))
    for path, mode in ((store, 0o777), (store / 'privacy-rules.json', 0o666)):
        os.chmod(path, mode)
        held = _tree(store)
        ran = _run(copy, change, sha, store)
        assert ran.returncode == 2 and str(path) in _err(ran) and 'may write' in _err(ran), _err(ran)
        assert _tree(store) == held
        _tidy(store)


def test_py_symlink_store_refused(tmp_path, copy):
    real, store = tmp_path / 'elsewhere', tmp_path / 'store'
    real.mkdir()
    _tidy(real)
    if POSIX:
        os.symlink(real, store)
    else:  # symlinks need a privilege here; a junction is the same redirect
        import _winapi
        _winapi.CreateJunction(str(real), str(store))
    change, sha = _change_file(tmp_path, _file([RULE]))
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 2 and 'symlink' in _err(ran), _err(ran)
    assert list(real.iterdir()) == []


@pytest.mark.skipif(not POSIX, reason='a symlinked file needs the symlink privilege on Windows')
def test_py_symlinked_store_file_refused(tmp_path, copy):
    store, target = tmp_path / 'store', tmp_path / 'target.json'
    store.mkdir()
    _tidy(store)
    target.write_text(json.dumps({'schema': 1, 'rules': {'personal': 'machine'}}), encoding='ascii')
    os.symlink(target, store / 'privacy-rules.json')
    change, sha = _change_file(tmp_path, _file([dict(RULE, old='machine')]))
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 2 and 'symlink' in _err(ran)
    assert json.loads(target.read_text(encoding='ascii'))['rules'] == {'personal': 'machine'}


@pytest.mark.skipif(not POSIX, reason='POSIX modes')
def test_py_written_modes_posix(tmp_path, copy):
    store = tmp_path / 'store'
    old = os.umask(0o077)  # a tight umask must not leave files unreadable to the reader
    try:
        vector = VECTORS / 'valid' / 'floor_confirm_unicode'
        change, sha = _change_file(tmp_path, (vector / 'change.json').read_bytes())
        ran = _run(copy, change, sha, store)
    finally:
        os.umask(old)
    assert ran.returncode == 0, _err(ran)
    assert stat.S_IMODE(os.stat(store).st_mode) == 0o755
    assert stat.S_IMODE(os.stat(store / 'privacy-floor').st_mode) == 0o755
    for path in store.rglob('*.json'):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o644, path


# --- store contents ---------------------------------------------------------------------------------------------------

def test_py_unparseable_file_needs_reset(tmp_path, copy):
    store = tmp_path / 'store'
    _write_store(store, {'trust.json': b'{"schema": 1, "destinations": {'})
    held = _tree(store)
    change, sha = _change_file(tmp_path, _file([change_module.trust_change(LOCAL, 'Local', None, 'org')]))
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 2 and 'trust.json' in _err(ran) and 'reset' in _err(ran), _err(ran)
    assert _tree(store) == held


def test_py_reset_of_parseable_file_refused(tmp_path, copy):
    store = tmp_path / 'store'
    _write_store(store, {'privacy-rules.json': {'schema': 1, 'rules': {'own': 'open'}}})
    held = _tree(store)
    reset = {'kind': 'reset', 'file': 'privacy-rules.json', 'oldSha256': _sha(held['privacy-rules.json'])}
    change, sha = _change_file(tmp_path, _file([reset]))
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 2 and 'parses' in _err(ran), _err(ran)
    assert _tree(store) == held


def _floor_record(project: str = PROJECT, roots=('/srv/example',), marks=None) -> dict:
    return {'schema': 1, 'project': project, 'roots': list(roots), 'marks': marks or {'docs/': 'own'}}


def test_py_one_floor_file_per_project(tmp_path, copy):
    """T5 counts no floor when two files name one project (review M4): the helper never adds to that."""
    floor = {'kind': 'floor', 'project': PROJECT, 'root': '/srv/example', 'path': 'docs/', 'old': 'own',
             'new': 'restricted'}
    store = tmp_path / 'store'
    _write_store(store, {'privacy-floor/a.json': _floor_record(), 'privacy-floor/b.json': _floor_record()})
    held = _tree(store)
    change, sha = _change_file(tmp_path, _file([floor]))
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 2 and 'a.json' in _err(ran) and 'b.json' in _err(ran), _err(ran)
    assert _tree(store) == held
    other = tmp_path / 'other'  # a new record's file name held by another project's record
    _write_store(other, {f'privacy-floor/{PROJECT.replace(":", "-")}.json': _floor_record(project='marker:' + 'd' * 32)})
    held = _tree(other)
    repoint = {'kind': 'floor-root', 'project': PROJECT, 'old': None, 'new': ['/srv/example']}
    change, sha = _change_file(tmp_path, _file([repoint]))
    ran = _run(copy, change, sha, other)
    assert ran.returncode == 2 and 'another project' in _err(ran), _err(ran)
    assert _tree(other) == held


def test_py_store_json_records_sudo_timestamp(tmp_path, helper):
    store = tmp_path / 'store'
    changes = helper.validate_change(_file([RULE]))
    helper.apply(store, helper.EUID(), changes, None, 'tty', False)
    assert json.loads((store / 'store.json').read_bytes()) == {'schema': 1, 'sudoTimestamp': 'tty'}
    assert json.loads((store / 'privacy-rules.json').read_bytes()) == {'schema': 1, 'rules': {'personal': 'org'}}


# --- confirmation (R5) ------------------------------------------------------------------------------------------------

def test_py_three_wrong_codes_abort(tmp_path, copy):
    store = tmp_path / 'store'
    change, sha = _change_file(tmp_path, _file([RULE]))
    ran = _run(copy, change, sha, store, answer='wrong1\nwrong2\nwrong3\n' + CODE + '\n')
    assert ran.returncode == 1 and 'declined' in _err(ran)
    assert not store.exists()
    ran = _run(copy, change, sha, store, answer='\n')  # an empty answer declines at once
    assert ran.returncode == 1 and not store.exists()
    ran = _run(copy, change, sha, store, answer='wrong1\nwrong2\n' + CODE + '\n')
    assert ran.returncode == 0, _err(ran)


def test_py_code_on_tty_only(helper, capsys):
    tty_out = io.StringIO()
    assert helper.confirm(io.StringIO('wrong\n' + CODE + '\n'), tty_out, CODE)
    seen = capsys.readouterr()
    assert tty_out.getvalue().count(CODE) == 2 and CODE not in seen.out + seen.err
    assert not helper.confirm(io.StringIO('a\nb\nc\n' + CODE + '\n'), io.StringIO(), CODE)
    assert not helper.confirm(io.StringIO(''), io.StringIO(), CODE)  # end of input


def test_py_code_is_fresh_and_long(helper):
    codes = [helper.confirmation_code() for _ in range(2)]
    assert codes[0] != codes[1] and all(len(code) >= 6 for code in codes)

    class Recorder:
        calls = 0

        def choice(self, alphabet):
            self.calls += 1
            return alphabet[-1]
    rng = Recorder()
    code = helper.confirmation_code(rng=rng)
    assert rng.calls == len(code) >= 6  # every character from the CSPRNG passed in (default: secrets)


def _root(helper, monkeypatch, tmp_path, tty_in: str = '\n') -> tuple[list, io.StringIO]:
    called: list = []
    tty_out = io.StringIO()
    monkeypatch.setattr(helper, 'EUID', lambda: 0)
    monkeypatch.setattr(helper, 'STDIN_IS_TTY', lambda: True)
    monkeypatch.setattr(helper, 'OPEN_TTY', lambda: called.append('tty') or (io.StringIO(tty_in), tty_out))
    monkeypatch.setattr(helper, 'STORE_ROOT_OF', lambda platform: called.append('root') or tmp_path / 'store')
    monkeypatch.setattr(helper, 'SUDO_SETTINGS', lambda: called.append('sudo') or (None, []))
    monkeypatch.setattr(helper, 'FLUSH_INPUT', lambda stream: called.append('flush'))
    return called, tty_out


def test_py_store_root_refused_when_root(tmp_path, helper, monkeypatch, capsys):
    called, _ = _root(helper, monkeypatch, tmp_path)
    change, sha = _change_file(tmp_path, _file([RULE]))
    for extra in (['--store-root', str(tmp_path / 'store')], ['--test-code', CODE]):
        assert helper.main([str(change), '--change-sha256', sha, *extra]) == 2
        assert '--store-root and --test-code' in capsys.readouterr().err
    assert called == [] and not (tmp_path / 'store').exists()


def test_py_root_needs_terminal(tmp_path, helper, monkeypatch, capsys):
    called, _ = _root(helper, monkeypatch, tmp_path)
    change, sha = _change_file(tmp_path, _file([RULE]))
    monkeypatch.setattr(helper, 'STDIN_IS_TTY', lambda: False)
    assert helper.main([str(change), '--change-sha256', sha]) == 2
    assert 'stdin is not a terminal' in capsys.readouterr().err
    monkeypatch.setattr(helper, 'STDIN_IS_TTY', lambda: True)

    def no_tty():
        raise OSError(6, 'No such device or address')
    monkeypatch.setattr(helper, 'OPEN_TTY', no_tty)
    assert helper.main([str(change), '--change-sha256', sha]) == 2
    assert 'no terminal' in capsys.readouterr().err
    assert called == [] and not (tmp_path / 'store').exists()


def test_py_root_run_lines_and_code_on_tty_only(tmp_path, helper, monkeypatch, capsys):
    """As root (seams; stdout captured = redirected): change lines and code on the one terminal handle, lines first,
    nothing on stdout (T8 review I1: `>/dev/null` must not hide what becomes trusted); an empty answer declines."""
    called, tty_out = _root(helper, monkeypatch, tmp_path)
    monkeypatch.setattr(helper, 'confirmation_code', lambda rng=None: 'zq7wx4mn')
    change, sha = _change_file(tmp_path, _file([RULE]))
    assert helper.main([str(change), '--change-sha256', sha]) == 1
    seen, shown = capsys.readouterr(), tty_out.getvalue()
    line = 'rule for personal data: (none) -> org'
    assert seen.out == '' and 'zq7wx4mn' not in seen.err, seen
    assert 'Store folder: ' in shown and line in shown and shown.index(line) < shown.index('zq7wx4mn'), shown
    assert called == ['tty', 'root', 'flush'] and not (tmp_path / 'store').exists()


def test_py_root_flushes_typed_ahead_input(tmp_path, helper, monkeypatch):
    """T8 review M4: as root, input typed ahead (a stray Enter after the sudo password) is dropped before each
    prompt, on the terminal read from; an unelevated run (piped stdin: tests) never flushes."""
    events: list = []

    class Terminal(io.StringIO):
        def write(self, text):
            events.append('prompt' if text.startswith('To apply') else 'lines')
            return super().write(text)
    _root(helper, monkeypatch, tmp_path)
    tty_in = io.StringIO('wrong\n\n')
    monkeypatch.setattr(helper, 'OPEN_TTY', lambda: (tty_in, Terminal()))
    monkeypatch.setattr(helper, 'FLUSH_INPUT', lambda stream: events.append('flush' if stream is tty_in else stream))
    change, sha = _change_file(tmp_path, _file([RULE]))
    assert helper.main([str(change), '--change-sha256', sha]) == 1
    assert events == ['lines', 'flush', 'prompt', 'flush', 'prompt']
    monkeypatch.setattr(helper, 'EUID', lambda: None)
    monkeypatch.setattr(helper, 'FLUSH_INPUT', lambda stream: pytest.fail('an unelevated run flushed its input'))
    monkeypatch.setattr(sys, 'stdin', io.StringIO(CODE + '\n'))
    assert helper.main([str(change), '--change-sha256', sha, '--store-root', str(tmp_path / 'own'),
                        '--test-code', CODE]) == 0


def test_py_flush_input_drops_pending_terminal_input(helper, monkeypatch):
    """The POSIX flush itself, on a stand-in termios: tcflush(fd, TCIFLUSH) on the terminal read from."""
    calls: list = []

    class Termios:
        TCIFLUSH, TCOFLUSH = 'input queue', 'output queue'

        @staticmethod
        def tcflush(fd, queue):
            calls.append((fd, queue))

    class Terminal(io.StringIO):
        def fileno(self):
            return 7
    monkeypatch.setitem(sys.modules, 'termios', Termios)
    helper._flush_input(Terminal())
    assert calls == [(7, 'input queue')]


def test_py_unelevated_without_store_root_refused(tmp_path, helper, monkeypatch, capsys):
    called: list = []
    monkeypatch.setattr(helper, 'EUID', lambda: 1000)
    monkeypatch.setattr(helper, 'STORE_ROOT_OF', lambda platform: called.append(platform))
    change, sha = _change_file(tmp_path, _file([RULE]))
    assert helper.main([str(change), '--change-sha256', sha, '--test-code', CODE]) == 2
    assert 'sudo' in capsys.readouterr().err and called == []
    assert helper.main([str(change), '--change-sha256', sha, '--store-root', str(tmp_path / 's')]) == 2
    assert '--test-code' in capsys.readouterr().err and not (tmp_path / 's').exists()


# --- isolation, imports, environment, text ----------------------------------------------------------------------------

def test_py_imports_nothing_from_script_folder(tmp_path, copy):
    marker = tmp_path / 'imported'
    (copy.parent / 'json.py').write_text(f'open({str(marker)!r}, "w").close()\n', encoding='ascii')
    store = tmp_path / 'store'
    change, sha = _change_file(tmp_path, _file([RULE]))
    ran = _run(copy, change, sha, store)
    assert ran.returncode == 0, _err(ran)
    assert not marker.exists()
    ran = _run(copy, change, sha, tmp_path / 'store2', isolated=False)  # without -I: refused before any import
    assert ran.returncode == 2 and '-I' in _err(ran) and not marker.exists()


def test_py_stdlib_only_reads_no_env():
    tree = ast.parse(HELPER.read_text(encoding='utf-8'))
    imported = {alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {node.module.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
    assert not imported & {'tempfile', 'argparse', 'shutil', 'getpass'}  # each reads the environment
    names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} | \
        {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not names & {'environ', 'environb', 'getenv', 'getenvb', 'putenv', 'expanduser', 'expandvars'}
    assigned = {target.id for node in tree.body if isinstance(node, (ast.Assign, ast.AnnAssign))
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                if isinstance(target, ast.Name)}
    assert 'SELF_TEXT' not in assigned  # set only by the bootstrap's exec; absent when run by path


def test_py_runs_on_older_python():
    """macOS CLT python3 is 3.9; Linux /usr/bin/python3 may be 3.8."""
    source = HELPER.read_text(encoding='utf-8')
    tree = ast.parse(source, feature_version=(3, 8))
    newer = {'removesuffix', 'removeprefix'} & {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not newer


def test_py_refusal_text_escaped(tmp_path, copy):
    """Focus 4: a refusal quoting file text cannot move the cursor or clear the screen."""
    raw = b'{"schema": "sinter-store-change/1", "changes": [], "\\u001b[2J": 1, "\\u001b[2J": 2}'
    change, sha = _change_file(tmp_path, raw)
    ran = _run(copy, change, sha, tmp_path / 'store')
    assert ran.returncode == 2 and b'\x1b' not in ran.stderr and '\\u001b[2J' in _err(ran), _err(ran)


# --- parity with sessions_trust_change --------------------------------------------------------------------------------

def _floor(**overrides) -> dict:
    return dict({'kind': 'floor', 'project': PROJECT, 'root': '/srv/x', 'path': 'docs/', 'old': None, 'new': 'own'},
                **overrides)


def _extra_cases() -> list[object]:
    """T6's edge cases beyond the vectors: control, bidi, padding, caps, quotes, backslash-u, helper text."""
    cases: list[object] = []
    for character in ('\x1b', '\r', '\u202e', '\u2028', '\u200b', '\ue000', '\u00a0', '"', '\\u0041', '\U0001f600'):
        cases += [_file([_floor(path='docs' + character)]), _file([_floor(root='/srv/x' + character)]),
                  _file([change_module.trust_change(LOCAL._replace(start=('server' + character,)), 'Local', None,
                                                    'org')])]
    for label in ('  Local   llama  ', 'Local\u3000\u00a0 \u2003llama', 'x' * 60, 'x' * 61, 'x' * 59 + '\U0001f600',
                  '   ', 'Local\u202ellama', 'tab\there'):
        cases.append(_file([change_module.trust_change(LOCAL, label, 'org', 'machine')]))
    cases += [_file([_floor(path='a  b ')]), _file([_floor(root='/' + 'r' * 4095)]),
              _file([_floor(root='/' + 'r' * 4096)]), _file([_floor(path='C:/x')]), _file([_floor(path='a//b')]),
              _file([_floor(new=None)]), _file([_floor(), _floor(new='personal')]),
              _file([change_module.trust_change(LOCAL._replace(start=('s' * 2049,)), 'L', None, 'org')]),
              _file([change_module.trust_change(LOCAL, 'Gone', 'org', None)]),
              _file([{'kind': 'floor-root', 'project': PROJECT, 'old': ['/a', '/a'], 'new': ['/b']}]),
              _file([{'kind': 'reset', 'file': 'privacy-floor/x.json', 'oldSha256': 'a' * 64}]),
              _file([{'kind': 'reset', 'file': '../trust.json', 'oldSha256': 'a' * 64}]),
              {'schema': change_module.SCHEMA, 'changes': []}, [], 'text']
    for text in ('line one\r\n\tindented\n', 'line\rfake\n', 'form\x0cfeed\n', 'last line no newline'):
        cases.append(_file([_update(None, text)]))
    cases.append(_file([dict(_update(None, 'x\n'), newSha256='b' * 64)]))
    return cases


def _verdict(module, data) -> tuple:
    try:
        changes = module.validate_change(data)
    except ValueError as error:
        return 'refused', str(error)
    return 'valid', changes, module.render_lines(changes)


def test_py_parity_with_trust_change(helper):
    """The helper's copy of T6's rules: same verdict, same refusal text, same console lines, on every vector."""
    count = 0
    for group in ('valid', 'stale', 'bad'):
        for vector in vectors(group):
            text = (vector / 'change.json').read_text(encoding='utf-8')
            outcomes = []
            for module in (change_module, helper):
                try:
                    data = module.load_json(text)
                except ValueError as error:
                    outcomes.append(('refused', str(error)))
                    continue
                outcomes.append(_verdict(module, data))
            assert outcomes[0] == outcomes[1], vector.name
            assert outcomes[0][0] == ('refused' if group == 'bad' else 'valid'), vector.name
            count += 1
    for case in _extra_cases():
        assert _verdict(change_module, case) == _verdict(helper, case), case
        count += 1
    assert count > 60
    for name in ('SCHEMA', 'KEYS', 'REFUSED_CATEGORIES', 'LABEL_MOST', 'PATH_MOST', 'ROOT_MOST', 'FIELD_MOST',
                 'STORE_SCHEMA'):
        assert getattr(helper, name) == getattr(change_module, name), name
    assert helper.LEVELS == change_module.privacy.LEVELS and helper.TRUSTS == change_module.privacy.TRUSTS
    assert helper.IDENTITY_KEYS == change_module.store_reader.IDENTITY_KEYS
    assert (helper.TRUST_JSON, helper.RULES_JSON) == (change_module.store_reader.TRUST_JSON,
                                                      change_module.store_reader.RULES_JSON)


COPIED = ('_change', '_code', '_describe', '_destination', '_enum', '_exact', '_fields', '_group', '_helper_text',
          '_hex', '_identity_lines', '_label', '_listed', '_path', '_plain', '_project', '_root', '_roots', '_sha256',
          '_store_file', '_target', '_text', '_unique_keys', '_units', '_utf16', 'display_order', 'effect',
          'load_json', 'render_lines', 'shown', 'validate_change')  # = sessions_trust_change's, by name
RANKS = {'_level_rank': 'level_rank', '_trust_rank': 'trust_rank'}  # helper name -> outside_hook_privacy's
RENAMED = {'_parse_store': 'shaped'}  # helper name -> sessions_trust_change's (T10 review M3)
NAMES = {**RANKS, **RENAMED}


class _Normalised(ast.NodeTransformer):
    """The only substitutions a copy may make: annotations (3.8 typing) and docstrings dropped, `privacy.X` and
    `store_reader.X` -> `X`, RANKS and RENAMED names, `E.removesuffix(S)` (3.9+) -> the helper's
    `_removesuffix(E, S)`."""

    def visit_FunctionDef(self, node):
        self.generic_visit(node)
        node.name, node.returns = NAMES.get(node.name, node.name), None
        for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg]:
            if arg is not None:
                arg.annotation = None
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            node.body = node.body[1:] or [ast.Pass()]
        return node

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        return ast.Assign(targets=[node.target], value=node.value, lineno=node.lineno) if node.value else node

    def visit_Attribute(self, node):
        self.generic_visit(node)
        if isinstance(node.value, ast.Name) and node.value.id in ('privacy', 'store_reader'):
            return ast.Name(id=node.attr, ctx=node.ctx)
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'removesuffix':
            return ast.Call(func=ast.Name(id='_removesuffix', ctx=ast.Load()), args=[node.func.value, *node.args],
                            keywords=node.keywords)
        return node

    def visit_Name(self, node):
        node.id = NAMES.get(node.id, node.id)
        return node


def _functions(path: Path) -> dict:
    tree = ast.parse(path.read_text(encoding='utf-8'))
    return {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}


def test_py_copied_functions_match_their_source(helper):
    """T8 review M3: each copied function's normalised source equals its origin's, so a T6 rule change on a branch
    no vector reaches still fails here (the parity test above sees behaviour only)."""
    ours = _functions(HELPER)
    theirs = _functions(Path(change_module.__file__))
    privacy = _functions(Path(change_module.privacy.__file__))
    pairs = [(name, theirs.get(name)) for name in COPIED] + [(name, privacy.get(RANKS[name])) for name in RANKS]
    pairs += [(name, theirs.get(RENAMED[name])) for name in RENAMED]
    for name, origin in pairs:
        assert name in ours and origin is not None, name
        assert ast.unparse(_Normalised().visit(ours[name])) == ast.unparse(_Normalised().visit(origin)), name
    for platform in ('linux', 'darwin'):  # the helper's store_root drops the win32 branch: compared by value
        assert helper.store_root(platform) == change_module.privacy.store_root(platform)
    for text, suffix in (('a\r', '\r'), ('a', '\r'), ('', '\r'), ('ab', ''), ('\r\r', '\r'), ('b', 'ab')):
        assert helper._removesuffix(text, suffix) == text.removesuffix(suffix), (text, suffix)


# --- sudo ticket scope (R5) -------------------------------------------------------------------------------------------

VERSION = ('Sudo version 1.9.15p5\nSudoers policy plugin version 1.9.15p5\nSudoers path: /etc/sudoers\n'
           'Authentication timestamp timeout: 15.0 minutes\nType of authentication timestamp record: tty\n')


def test_py_sudo_timestamp(helper):
    scope = helper.sudo_timestamp
    assert scope(VERSION, ['Defaults env_reset\n']) == 'tty'
    assert scope(VERSION.replace('record: tty', 'record: ppid'), []) == 'ppid'
    assert scope(VERSION.replace('record: tty', 'record: kernel'), []) == 'kernel'
    assert scope(VERSION.replace('record: tty', 'record: global'), []) == 'global'
    assert scope(VERSION, ['Defaults:alice !tty_tickets\n']) == 'global'  # any scope counts
    assert scope(VERSION, ['Defaults ! tty_tickets\n']) == 'global'
    assert scope(VERSION, ['Defaults timestamp_type = global\n']) == 'global'
    assert scope(VERSION, ['Defaults    env_reset,\\\n    timestamp_type="global"\n']) == 'global'  # continued
    assert scope(VERSION, ['Defaults@host timestamp_type=weird\n']) == 'unknown'
    assert scope(VERSION, ['# Defaults !tty_tickets\n']) == 'tty'  # a comment
    assert scope(None, []) == 'unknown'
    assert scope('Sudo version 1.8.19\nUse a separate timestamp for each user/tty combo\n', []) == 'tty'
    assert scope('Sudo version 1.8.19\n', []) == 'unknown'


def test_py_sudoers_includes_followed(tmp_path, helper):
    main, folder = tmp_path / 'sudoers', tmp_path / 'sudoers.d'
    folder.mkdir()
    (folder / 'one').write_text('Defaults:bob !tty_tickets\n', encoding='ascii')
    (folder / 'skip.bak').write_text('Defaults timestamp_type=ppid\n', encoding='ascii')
    (folder / 'two~').write_text('Defaults timestamp_type=kernel\n', encoding='ascii')
    (tmp_path / 'sub').write_text('Defaults timestamp_type=tty\n', encoding='ascii')
    main.write_text(f'Defaults env_reset\n@includedir {folder}\n#include sub\n#include sub\n', encoding='ascii')
    texts = helper.sudoers_texts(main)
    assert len(texts) == 3 and 'bob' in texts[1] and 'timestamp_type=tty' in texts[2]
    assert helper.sudo_timestamp(VERSION, texts) == 'global'


def test_py_sudoers_missing_includedir_and_vanished_entry_skipped(tmp_path, helper, monkeypatch):
    """T8 R1 M1: sudo skips a missing #includedir folder and an entry gone between listing and reading (a dangling
    symlink); the scan does the same, so neither turns the answer `unknown`."""
    main, folder = tmp_path / 'sudoers', tmp_path / 'sudoers.d'
    folder.mkdir()
    (folder / 'one').write_text('Defaults:bob !tty_tickets\n', encoding='ascii')
    (folder / 'dangling').write_text('', encoding='ascii')
    main.write_text(f'Defaults env_reset\n#includedir {tmp_path / "gone"}\n@includedir {folder}\n', encoding='ascii')
    real_stat = helper.os.stat

    def stat(path, *args, **kwargs):
        if Path(path).name == 'dangling':
            raise FileNotFoundError(path)
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(helper.os, 'stat', stat)
    texts = helper.sudoers_texts(main)
    assert texts is not None and len(texts) == 2 and 'bob' in texts[1]


def test_py_sudoers_unread_include_unknown(tmp_path, helper):
    """T8 review M1: a sudoers file the scan cannot read or resolve may hold !tty_tickets: None -> `unknown`, never
    `tty`. A folder inside an included folder is skipped, as sudo skips it."""
    main, folder = tmp_path / 'sudoers', tmp_path / 'sudoers.d'
    (folder / 'nested').mkdir(parents=True)
    main.write_bytes(f'Defaults env_reset\n#includedir {folder}\n'.encode('ascii'))
    assert helper.sudoers_texts(main) == [main.read_bytes().decode('ascii')]
    (tmp_path / 'sudoers.%h').write_text('Defaults env_reset\n', encoding='ascii')  # sudo reads sudoers.<host>
    for line in ('#include missing', f'@includedir {tmp_path / "sudoers"}', '@include sudoers.%h'):  # a file: unlistable
        main.write_text(f'Defaults env_reset\n{line}\n', encoding='ascii')
        assert helper.sudoers_texts(main) is None, line
    assert helper.sudoers_texts(tmp_path / 'absent') is None
    for index in range(12):  # nested past the scan's depth
        (tmp_path / f'level{index}').write_text(f'#include level{index + 1}\n', encoding='ascii')
    (tmp_path / 'level12').write_text('Defaults env_reset\n', encoding='ascii')
    assert helper.sudoers_texts(tmp_path / 'level0') is None
    assert helper.sudo_timestamp(VERSION, None) == 'unknown'


@pytest.mark.parametrize('settings, scope', [
    ((VERSION.replace('record: tty', 'record: ppid'), ['Defaults env_reset\n']), 'ppid'),
    ((VERSION, None), 'unknown')], ids=['ppid', 'sudoers-unread'])
def test_py_root_run_records_sudo_scope(tmp_path, helper, monkeypatch, settings, scope):
    """T8 review M2: the root path's wiring SUDO_SETTINGS -> sudo_timestamp -> store.json, through main(). The real
    apply runs with owner None, root False: a test box holds no root-owned files to judge."""
    _, tty_out = _root(helper, monkeypatch, tmp_path, tty_in=CODE + '\n')
    monkeypatch.setattr(helper, 'confirmation_code', lambda rng=None: CODE)
    monkeypatch.setattr(helper, 'SUDO_SETTINGS', lambda: settings)
    applied: list = []
    real_apply = helper.apply

    def on_test_box(store, owner, changes, self_text, sudo, root):
        applied.append((owner, sudo, root))
        real_apply(store, None, changes, self_text, sudo, False)
    monkeypatch.setattr(helper, 'apply', on_test_box)
    change, sha = _change_file(tmp_path, _file([RULE]))
    assert helper.main([str(change), '--change-sha256', sha]) == 0
    assert applied == [(0, scope, True)]
    assert json.loads((tmp_path / 'store' / 'store.json').read_bytes()) == {'schema': 1, 'sudoTimestamp': scope}
    assert 'Applied: 1 store changes.' in tty_out.getvalue()
