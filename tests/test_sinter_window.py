"""scripts/sinter_window.py part 1: F0 copy + respawn, F1 preconditions, window record. Every test runs on a fake
checkout (tmp git repo, bare remote as origin) and a fake home; the module fixture confines every root and refuses the
apps the window must never start."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'sinter_window.py'
REFUSED_STEMS = {'claude', 'code', 'code-insiders', 'agy', 'antigravity', 'schtasks'}
DEV = {'GIT_AUTHOR_NAME': 'Dev', 'GIT_AUTHOR_EMAIL': 'dev@example.invalid',
       'GIT_COMMITTER_NAME': 'Dev', 'GIT_COMMITTER_EMAIL': 'dev@example.invalid'}
SINTER = {'GIT_AUTHOR_NAME': 'Sinter', 'GIT_AUTHOR_EMAIL': 'sinter@example.invalid',
          'GIT_COMMITTER_NAME': 'Sinter', 'GIT_COMMITTER_EMAIL': 'sinter@example.invalid'}
FIXED_NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=timezone.utc)
STAMP = '20261205-120000'


def _load():
    spec = importlib.util.spec_from_file_location('sinter_window', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules['sinter_window'] = module  # dataclasses resolve the module by name
    spec.loader.exec_module(module)
    return module


sw = _load()


def _stem(args) -> str:
    first = args if isinstance(args, (str, bytes, os.PathLike)) else args[0]
    text = os.fsdecode(first)
    text = text.split()[0] if isinstance(args, str) and text.split() else text
    return Path(text.strip('"')).stem.casefold()


@pytest.fixture(autouse=True)
def confine(tmp_path, monkeypatch):
    """Every root -> tmp (never TEMP/TMP: ruling P5); Path.home -> tmp home; the apps refused; seams faked."""
    home = tmp_path / 'home'
    home.mkdir()
    (home / '.gitconfig').write_text('', encoding='utf-8')
    roots = {'CLAUDE_CONFIG_DIR': home / '.claude', 'USERPROFILE': home, 'HOME': home,
             'LOCALAPPDATA': home / 'AppData' / 'Local', 'APPDATA': home / 'AppData' / 'Roaming'}
    for name, value in roots.items():
        monkeypatch.setenv(name, str(value))
    for name in ('CIDE_PI_STATE', 'CIDE_TESTS_DIR', 'XDG_CONFIG_HOME'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(home / '.gitconfig'))
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    real_init = subprocess.Popen.__init__

    def guarded(self, args, *rest, **kwargs):
        if _stem(args) in REFUSED_STEMS:
            raise AssertionError(f'test started a refused program: {args!r}')
        return real_init(self, args, *rest, **kwargs)

    monkeypatch.setattr(subprocess.Popen, '__init__', guarded)
    monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: [])
    monkeypatch.setattr(sw, 'DISK_FREE', lambda path: 1 << 40)
    monkeypatch.setattr(sw, 'ASK', lambda prompt: pytest.fail(f'unexpected question: {prompt}'))
    monkeypatch.setattr(sw, 'SPAWN', lambda *args, **kwargs: pytest.fail('unexpected spawn'))
    monkeypatch.setattr(sw, 'NOW', lambda: FIXED_NOW)
    return home


def git(cwd: Path, *args: str, env: dict, identity: dict | None = None) -> str:
    ran = subprocess.run(['git', *args], cwd=cwd, env={**env, **(identity or {})}, capture_output=True, text=True)
    assert ran.returncode == 0, f'git {args}: {ran.stderr}'
    return ran.stdout.strip()


def _build_template(base: Path, crlf: bool, env: dict) -> None:
    remote, checkout = base / 'remote.git', base / 'Dev' / 'CIDE'
    checkout.mkdir(parents=True)
    git(base, 'init', '-q', '--bare', '-b', 'main', str(remote), env=env)
    git(checkout, 'init', '-q', '-b', 'main', env=env)
    if crlf:
        git(checkout, 'config', 'core.autocrlf', 'true', env=env)
    (checkout / 'scripts').mkdir()
    data = SCRIPT.read_bytes().replace(b'\r\n', b'\n')
    (checkout / 'scripts' / 'sinter_window.py').write_bytes(data.replace(b'\n', b'\r\n') if crlf else data)
    (checkout / 'README.md').write_bytes(b'fake checkout\n')
    git(checkout, 'add', '-A', env=env)
    git(checkout, 'commit', '-q', '-m', 'base', env=env, identity=DEV)
    git(checkout, 'tag', 'pre-sinter', env=env)
    git(checkout, 'remote', 'add', 'origin', str(remote), env=env)
    git(checkout, 'push', '-q', 'origin', 'main', env=env)
    tree = git(checkout, 'rev-parse', 'HEAD^{tree}', env=env)
    renamed = git(checkout, 'commit-tree', tree, '-p', 'pre-sinter', '-m', 'rename', env=env, identity=SINTER)
    git(checkout, 'branch', 'sinter-rename', renamed, env=env)


@pytest.fixture(scope='module')
def templates(tmp_path_factory):
    """Built once per module (git is slow on Windows); each test copies one. Own env: no user or system git config."""
    base = tmp_path_factory.mktemp('templates')
    empty = base / 'empty.gitconfig'
    empty.write_text('', encoding='utf-8')
    env = {**os.environ, 'HOME': str(base), 'USERPROFILE': str(base), 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_CONFIG_GLOBAL': str(empty)}
    env.pop('XDG_CONFIG_HOME', None)
    built = {}
    for crlf in (False, True):
        folder = base / ('crlf' if crlf else 'lf')
        _build_template(folder, crlf, env)
        built[crlf] = folder
    return built


def write_full_record(claude: Path, head: str, state: str = 'cide', slug: str = 'C--fake', **fields) -> None:
    folder = claude / state / 'tests' / slug
    folder.mkdir(parents=True, exist_ok=True)
    line = {'kind': 'run', 'target': 'full', 'passed': True, 'head': head, 'fresh': True, **fields}
    with open(folder / 'runs.jsonl', 'a', encoding='utf-8') as handle:
        handle.write(json.dumps(line) + '\n')


def make_fake(tmp_path: Path, templates, crlf: bool = False, record: bool = True) -> SimpleNamespace:
    source = templates[crlf]
    shutil.copytree(source / 'Dev', tmp_path / 'Dev')
    shutil.copytree(source / 'remote.git', tmp_path / 'remote.git')
    env = dict(os.environ)
    checkout = tmp_path / 'Dev' / 'CIDE'
    git(checkout, 'remote', 'set-url', 'origin', str(tmp_path / 'remote.git'), env=env)
    roots = sw.Roots.from_env(env, checkout)
    fake = SimpleNamespace(checkout=checkout, remote=tmp_path / 'remote.git', home=tmp_path / 'home',
                           claude=roots.claude, roots=roots, env=env)
    fake.head = lambda: git(checkout, 'rev-parse', 'sinter-rename', env=env)
    if record:
        write_full_record(roots.claude, fake.head())
    return fake


@pytest.fixture
def fake(tmp_path, templates, confine, monkeypatch):
    made = make_fake(tmp_path, templates)
    made.monkeypatch, made.copy_bytes = monkeypatch, SCRIPT.read_bytes()
    return made


def as_stamp_copy(fake) -> Path:
    """The module runs as F0's child does: from the copy in the stamp folder (`fake.copy_bytes`)."""
    copy = fake.roots.stamp_folder(STAMP) / 'sinter_window.py'
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(fake.copy_bytes)
    fake.monkeypatch.setattr(sw, '__file__', str(copy))
    return copy


def run_window(fake, capsys, *extra: str) -> tuple[int, str]:
    as_stamp_copy(fake)
    code = sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout), *extra], fake.env)
    return code, capsys.readouterr().out


# -- F0 ----------------------------------------------------------------------------------------------------------------


def test_f0_copies_and_respawns_outside_checkout(fake, tmp_path, monkeypatch, capsys):
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    spawned = []
    monkeypatch.setattr(sw, 'SPAWN', lambda args, cwd, env: spawned.append((list(args), Path(cwd))) or 7)

    code = sw.main(['--checkout', str(fake.checkout)], fake.env)

    folder = fake.claude / 'sinter-migration' / STAMP
    copy = folder / 'sinter_window.py'
    assert code == 7
    assert copy.read_bytes() == SCRIPT.read_bytes()
    assert spawned == [([sys.executable, str(copy), '--stamp', STAMP, '--checkout', str(fake.checkout)], folder)]
    assert not sw._under(spawned[0][1], fake.checkout)
    assert str(copy) in capsys.readouterr().out
    record = json.loads((folder / 'window.json').read_text(encoding='utf-8'))
    assert set(record['marks']['F0']) == {'before', 'after'} and record['checkout'] == str(fake.checkout)


def test_f0_refuses_a_terminal_in_the_checkout(fake, monkeypatch, capsys):
    monkeypatch.chdir(fake.checkout)
    assert sw.main(['--checkout', str(fake.checkout)], fake.env) == 1
    assert 'Refused' in capsys.readouterr().out
    assert not (fake.claude / 'sinter-migration').exists()


def test_rollback_before_f2_changes_nothing(fake, capsys):
    code, out = run_window(fake, capsys, '--rollback')
    assert code == 0 and 'Nothing to roll back' in out


# -- F1 ----------------------------------------------------------------------------------------------------------------


OTHER_PID = os.getpid() + 1_000_000  # never this process: an own-tree exemption cannot hide the fake


def _proc(name: str, command: str = '', pid: int = OTHER_PID, parent: int = 1, cwd: str | None = None,
          created: float | None = None):
    return sw.Proc(pid, parent, name, command or name, cwd, created)


def _break_procs(name):
    def apply(fake, monkeypatch):
        monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: [_proc(name)])
    return apply


def _break_pi(fake, monkeypatch):
    runs = fake.roots.pi_state(fake.env) / 'runs'
    runs.mkdir(parents=True)
    (runs / 'j1-1.json').write_text(json.dumps({'run': 'j1-1', 'state': 'running'}), encoding='utf-8')


def _break_worktree(fake, monkeypatch):
    git(fake.checkout, 'worktree', 'add', '-q', '-b', 'other', str(fake.checkout.parent / 'linked'), env=fake.env)


def _break_tag(fake, monkeypatch):
    git(fake.checkout, 'tag', '-d', 'pre-sinter', env=fake.env)


def _break_remote(fake, monkeypatch):
    git(fake.checkout, 'commit', '-q', '--allow-empty', '-m', 'late', env=fake.env, identity=DEV)
    git(fake.checkout, 'push', '-q', 'origin', 'main', env=fake.env)
    git(fake.checkout, 'update-ref', 'refs/heads/main', 'pre-sinter', env=fake.env)


def _rewrite_branch(fake, identity, parent: bool):
    tree = git(fake.checkout, 'rev-parse', 'sinter-rename^{tree}', env=fake.env)
    args = ['commit-tree', tree, *(['-p', 'sinter-rename'] if parent else []), '-m', 'more']
    commit = git(fake.checkout, *args, env=fake.env, identity=identity)
    git(fake.checkout, 'update-ref', 'refs/heads/sinter-rename', commit, env=fake.env)
    write_full_record(fake.claude, commit)


def _break_ancestry(fake, monkeypatch):
    _rewrite_branch(fake, SINTER, parent=False)


def _break_author(fake, monkeypatch):
    _rewrite_branch(fake, {**SINTER, 'GIT_AUTHOR_NAME': 'Dev', 'GIT_AUTHOR_EMAIL': 'dev@example.invalid'}, True)


def _break_committer(fake, monkeypatch):
    _rewrite_branch(fake, {**SINTER, 'GIT_COMMITTER_NAME': 'Dev', 'GIT_COMMITTER_EMAIL': 'dev@example.invalid'}, True)


def _break_record(fake, monkeypatch):
    shutil.rmtree(fake.claude / 'cide' / 'tests')
    write_full_record(fake.claude, fake.head(), fresh=False)


def _break_copy(fake, monkeypatch):
    fake.copy_bytes = SCRIPT.read_bytes() + b'# edited\n'


def _break_dirty(fake, monkeypatch):
    (fake.checkout / 'stray.txt').write_text('x', encoding='utf-8')


def _break_new_folder(fake, monkeypatch):
    (fake.checkout.parent / 'Sinter').mkdir()


def _break_new_state(fake, monkeypatch):
    (fake.claude / 'sinter' / 'tests').mkdir(parents=True)
    (fake.claude / 'sinter' / 'skills').mkdir()


def _break_held(fake, monkeypatch):
    store = fake.claude / 'plugins' / 'store'
    store.mkdir(parents=True)
    held = {'heldDones:c:/a': [{'text': 'done'}], 'heldDones:c:/b': [], 'other': [1]}
    (store / 'coordinator_cide-mods-0123.json').write_text(json.dumps(held), encoding='utf-8')


def _break_disk(fake, monkeypatch):
    monkeypatch.setattr(sw, 'DISK_FREE', lambda path: 0)


BREAKS = {
    'claude process': (_break_procs('claude.exe'), 'Claude Code is running'),
    'vs code': (_break_procs('Code.exe'), 'VS Code is running'),
    'antigravity': (_break_procs('Antigravity.exe'), 'Antigravity is running'),
    'open pi run': (_break_pi, 'Pi run j1-1 is open'),
    'linked worktree': (_break_worktree, 'linked worktrees remain'),
    'tag missing': (_break_tag, 'tag pre-sinter is missing'),
    'main not remote main': (_break_remote, 'main is not frozen at pre-sinter'),
    'branch not from tag': (_break_ancestry, 'sinter-rename does not descend from pre-sinter'),
    'author not sinter': (_break_author, 'author or committer is not Sinter'),
    'committer not sinter': (_break_committer, 'author or committer is not Sinter'),
    'no full record': (_break_record, 'no passing full fresh test record'),
    'copy not tag blob': (_break_copy, 'differs from pre-sinter:scripts/sinter_window.py'),
    'dirty tree': (_break_dirty, 'the tree is not clean'),
    'sinter folder exists': (_break_new_folder, 'already exists'),
    'new state holds more': (_break_new_state, 'holds more than tests/: skills'),
    'held done': (_break_held, '1 held Done(s) under heldDones:c:/a'),
    'low disk': (_break_disk, 'not enough free disk'),
}


@pytest.mark.parametrize('case', sorted(BREAKS))
def test_f1_lists_every_blocker(case, fake, monkeypatch, capsys):
    breaker, expected = BREAKS[case]
    breaker(fake, monkeypatch)
    code, out = run_window(fake, capsys)
    listed = [line for line in out.splitlines() if line.startswith('  - ')]
    assert code == 1
    assert len(listed) == 1 and expected in listed[0], out


def test_f1_lists_several_blockers_at_once(fake, monkeypatch, capsys):
    for case in ('claude process', 'open pi run', 'dirty tree', 'sinter folder exists', 'held done', 'low disk',
                 'author not sinter'):
        BREAKS[case][0](fake, monkeypatch)
    code, out = run_window(fake, capsys)
    listed = [line for line in out.splitlines() if line.startswith('  - ')]
    assert code == 1 and len(listed) == 7, out


def _listing(*roots: Path) -> list[tuple]:
    found = []
    for root in roots:
        for base, dirs, files in os.walk(root):
            for name in dirs + files:
                path = Path(base) / name
                stat = path.stat()
                found.append((str(path), stat.st_size if name in files else 0, stat.st_mtime_ns))
    return sorted(found)


def test_f1_writes_nothing(fake, monkeypatch):
    _break_held(fake, monkeypatch)  # a store and a record to read, too
    before = _listing(fake.checkout.parent, fake.home, fake.remote)
    blockers = sw.preconditions(fake.roots, fake.env)
    assert [blocker.text for blocker in blockers] == [
        '1 held Done(s) under heldDones:c:/a in coordinator_cide-mods-0123.json: deliver them first']
    assert _listing(fake.checkout.parent, fake.home, fake.remote) == before
    assert not (fake.checkout / '.git' / 'FETCH_HEAD').exists()


def test_f1_asks_one_question_after_checks(fake, monkeypatch, capsys):
    events = []
    real_run = sw._run
    monkeypatch.setattr(sw, 'RUN', lambda args, **kwargs: events.append(('run', args)) or real_run(args, **kwargs))
    monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: events.append(('procs',)) or [])
    monkeypatch.setattr(sw, 'DISK_FREE', lambda path: events.append(('disk',)) or 1 << 40)
    monkeypatch.setattr(sw, 'ASK', lambda prompt: events.append(('ask', prompt)) or 'y')

    code, out = run_window(fake, capsys)

    asks = [event for event in events if event[0] == 'ask']
    assert code == 0, out
    assert len(asks) == 1 and events[-1] == asks[0]
    assert 'move Claude Code history' in asks[0][1] and str(fake.claude / 'projects') in asks[0][1]
    assert {'procs', 'disk', 'run'} <= {event[0] for event in events[:-1]}
    record = json.loads((fake.claude / 'sinter-migration' / STAMP / 'window.json').read_text(encoding='utf-8'))
    assert record['answer'] == 'y' and 'after' in record['marks']['F1']


def test_f1_refuses_without_a_y_or_n(fake, monkeypatch, capsys):
    monkeypatch.setattr(sw, 'ASK', lambda prompt: 'maybe')
    code, out = run_window(fake, capsys)
    assert code == 1 and 'y or n' in out


def test_copy_hash_uses_path_filters_on_crlf_checkout(tmp_path, templates, confine):
    crlf = make_fake(tmp_path, templates, crlf=True)
    working = (crlf.checkout / 'scripts' / 'sinter_window.py').read_bytes()
    assert b'\r\n' in working
    copy = tmp_path / 'stamp' / 'sinter_window.py'
    copy.parent.mkdir()
    copy.write_bytes(working)
    blob = git(crlf.checkout, 'rev-parse', 'pre-sinter:scripts/sinter_window.py', env=crlf.env)
    raw = hashlib.sha1(b'blob %d\0' % len(working) + working).hexdigest()
    assert raw != blob  # the bytes alone would never match: the filters are what make it match
    assert sw.copy_matches_tag(crlf.checkout, copy)
    copy.write_bytes(working + b'# edited\r\n')
    assert not sw.copy_matches_tag(crlf.checkout, copy)


def test_full_tier_reads_both_state_folders(tmp_path):
    claude = tmp_path / 'claude'
    assert not sw.full_tier_passed(claude, 'abc')
    write_full_record(claude, 'abc', state='sinter', slug='C--Dev-CIDE')
    assert sw.full_tier_passed(claude, 'abc')
    write_full_record(claude, 'def', state='cide', slug='c--Dev-CIDE')
    assert sw.full_tier_passed(claude, 'def')
    assert not sw.full_tier_passed(claude, 'other')


def test_full_tier_needs_fresh_mark(tmp_path):
    claude = tmp_path / 'claude'
    write_full_record(claude, 'abc', fresh=False)
    write_full_record(claude, 'abc', fresh='true')
    write_full_record(claude, 'abc', fresh=None)
    write_full_record(claude, 'abc', passed=False)
    write_full_record(claude, 'abc', target='root')
    assert not sw.full_tier_passed(claude, 'abc')
    write_full_record(claude, 'abc')
    assert sw.full_tier_passed(claude, 'abc')


def test_own_process_tree_exempt(fake):
    checkout = str(fake.checkout)
    state = str(fake.claude / 'cide')
    procs = [
        _proc('WindowsTerminal.exe', pid=10, parent=1),
        _proc('python.exe', f'python {checkout}\\scripts\\sinter_window.py', pid=20, parent=10),
        _proc('python.exe', 'python sinter_window.py --stamp s', pid=30, parent=20),
        _proc('claude.exe', 'claude plugin list', pid=40, parent=30),  # own child: exempt
        _proc('claude.exe', pid=50, parent=1),
        _proc('node.exe', 'node C:/x/@anthropic-ai/claude-code/cli.js', pid=51, parent=1),
        _proc('Code - Insiders.exe', pid=52, parent=1),
        _proc('agy.exe', pid=53, parent=1),
        _proc('python.exe', f'python {state}/x.py', pid=54, parent=1),
        _proc('git.exe', 'git status', pid=55, parent=1, cwd=checkout),
        _proc('notepad.exe', 'notepad C:/elsewhere/a.txt', pid=56, parent=1),
    ]
    own = sw.own_pids(procs, 30)
    assert own == {10, 20, 30, 40}
    said = sw.quiet_blockers(fake.roots, procs, own)
    assert said == ['Claude Code is running: pid 50 (claude.exe)', 'Claude Code is running: pid 51 (node.exe)',
                    'VS Code is running: pid 52 (Code - Insiders.exe)', 'Antigravity is running: pid 53 (agy.exe)',
                    f'pid 54 (python.exe) uses a state folder: {fake.claude / "cide"}',
                    f'pid 55 (git.exe) works in the checkout {fake.checkout}']
    assert sw.ancestor_apps(procs, 30) == []
    inside = [_proc('Code.exe', pid=5, parent=1), *procs[1:3]]
    inside[1] = _proc('python.exe', 'python x', pid=20, parent=5)
    assert len(sw.ancestor_apps(inside, 30)) == 1 and 'VS Code' in sw.ancestor_apps(inside, 30)[0]


def test_git_calls_carry_env_and_flags(fake, monkeypatch):
    calls = []
    real_run = sw._run
    monkeypatch.setattr(sw, 'RUN', lambda args, **kwargs: calls.append((list(args), kwargs)) or real_run(args, **kwargs))
    assert sw.preconditions(fake.roots, fake.env) == []
    sw.copy_matches_tag(fake.checkout, SCRIPT)
    assert len(calls) >= 10
    for args, kwargs in calls:
        assert args[0] == 'git' and tuple(args[1:1 + len(sw.GIT_FLAGS)]) == sw.GIT_FLAGS, args
        assert sw.GIT_ENV.items() <= kwargs['env'].items(), args
    verbs = {args[1 + len(sw.GIT_FLAGS) + 2] for args, _ in calls}
    assert {'ls-remote', 'log', 'hash-object', 'worktree', 'merge-base'} <= verbs


# -- window record -----------------------------------------------------------------------------------------------------


def test_window_mark_on_disk_before_act(fake, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sw, 'SPAWN', lambda args, cwd, env: 0)
    real_copy = sw.copy_self
    seen = []

    def spy(roots, stamp):
        record = json.loads((roots.stamp_folder(stamp) / 'window.json').read_text(encoding='utf-8'))
        seen.append(record)
        return real_copy(roots, stamp)

    monkeypatch.setattr(sw, 'copy_self', spy)
    assert sw.main(['--checkout', str(fake.checkout)], fake.env) == 0
    assert 'before' in seen[0]['marks']['F0'] and 'after' not in seen[0]['marks']['F0']
    assert seen[0]['data']['F0']['copy'].endswith('sinter_window.py')
    assert not list((fake.claude / 'sinter-migration' / STAMP).glob('*.tmp'))


def test_mark_before_twice_keeps_first_data(fake, monkeypatch):
    window = sw.Window.at(fake.roots, STAMP)
    window.mark('F2', 'before', moved='first')
    first = json.loads(window.path.read_text(encoding='utf-8'))
    later = datetime(2026, 12, 5, 13, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(sw, 'NOW', lambda: later)
    again = sw.Window.at(fake.roots, STAMP)
    again.mark('F2', 'before', moved='second')
    assert json.loads(again.path.read_text(encoding='utf-8')) == first
    assert again.started('F2') and not again.done('F2') and again.open()
    again.mark('F2', 'after')
    again.mark('F9', 'after')
    assert again.done('F2') and not again.open()
    assert again.last_after_time() == later.isoformat(timespec='seconds')
    with pytest.raises(ValueError):
        again.mark('F10', 'before')


# -- review round 1 ----------------------------------------------------------------------------------------------------


def test_stamp_rerun_from_inside_checkout_is_refused(fake, monkeypatch, capsys):
    monkeypatch.chdir(fake.checkout)
    code, out = run_window(fake, capsys)
    listed = [line for line in out.splitlines() if line.startswith('  - ')]
    assert code == 1
    assert len(listed) == 1 and 'this terminal works in' in listed[0] and str(fake.checkout) in listed[0], out


def test_stamp_run_outside_stamp_folder_is_refused(fake, capsys):
    code = sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout)], fake.env)
    out = capsys.readouterr().out
    assert code == 1 and 'Refused' in out and '--stamp ' + STAMP in out
    assert not (fake.roots.stamp_folder(STAMP) / 'window.json').exists()


def test_corrupt_window_record_is_refused(fake, capsys):
    record = fake.roots.stamp_folder(STAMP) / 'window.json'
    record.parent.mkdir(parents=True)
    record.write_text('{not json', encoding='utf-8')
    code, out = run_window(fake, capsys)
    assert code == 1 and f'Refused: window record unreadable: {record}. Nothing changed.' in out
    assert record.read_text(encoding='utf-8') == '{not json'


def test_names_needs_a_boundary_after_the_folder():
    folder = Path('C:/Dev/CIDE')
    assert not sw._names('git bundle create C:/Dev/CIDE-history-x.bundle', folder)
    assert not sw._names('python C:\\Dev\\CIDE2\\x.py', folder)
    for command in ('cd C:/Dev/CIDE', 'python C:\\Dev\\CIDE\\x.py', 'git -C "C:/Dev/CIDE" log', "x 'c:/dev/cide'",
                    'x C:/Dev/CIDE --flag'):
        assert sw._names(command, folder), command


def test_quiet_blockers_take_the_model_server_from_env(fake, tmp_path):
    pi = tmp_path / 'pi-state' / 'pi'
    server = [_proc('llama-server.exe', f'llama-server --model {pi.parent / "llama"}/m.gguf')]
    assert sw.quiet_blockers(fake.roots, server, set()) == []
    said = sw.quiet_blockers(fake.roots, server, set(), env={'CIDE_PI_STATE': str(pi)})
    assert len(said) == 1 and 'uses a state folder' in said[0]


def test_a_parent_younger_than_its_child_is_a_reused_pid():
    procs = [
        _proc('Code.exe', pid=10, parent=1, created=500.0),  # took the pid of the terminal that started 20
        _proc('python.exe', pid=20, parent=10, created=100.0),
        _proc('git.exe', pid=30, parent=20, created=200.0),
        _proc('claude.exe', pid=40, parent=20, created=50.0),  # older than 20: its parent pid was reused by 20
    ]
    assert sw.own_pids(procs, 20) == {20, 30}
    assert sw.ancestor_apps(procs, 20) == []
    procs[0] = _proc('Code.exe', pid=10, parent=1, created=90.0)
    assert sw.own_pids(procs, 20) == {10, 20, 30}
    assert len(sw.ancestor_apps(procs, 20)) == 1


def test_python_inside_the_checkout_blocks(fake, monkeypatch):
    monkeypatch.setattr(sys, 'executable', str(fake.checkout / '.venv' / 'Scripts' / 'python.exe'))
    blockers = sw.preconditions(fake.roots, fake.env)
    assert len(blockers) == 1 and 'Python runs from inside the checkout' in blockers[0].text


def test_full_tier_reads_the_tests_dir_env(tmp_path):
    claude, elsewhere = tmp_path / 'claude', tmp_path / 'records'
    folder = elsewhere / 'C--Dev-CIDE'
    folder.mkdir(parents=True)
    line = {'kind': 'run', 'target': 'full', 'passed': True, 'head': 'abc', 'fresh': True}
    (folder / 'runs.jsonl').write_text(json.dumps(line) + '\n', encoding='utf-8')
    assert not sw.full_tier_passed(claude, 'abc', env={})
    assert sw.full_tier_passed(claude, 'abc', env={'CIDE_TESTS_DIR': str(elsewhere)})


# -- W1 re-review minors -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('field,value', [('checkout', 5), ('marks', []), ('answer', 3), ('data', 'x'),
                                         ('marks', {'F1': {'before': 1}})])
def test_window_record_with_a_wrong_type_is_refused(field, value, fake, capsys):
    as_stamp_copy(fake)
    window = sw.Window.at(fake.roots, STAMP)
    window.mark('F0', 'before')
    record = json.loads(window.path.read_text(encoding='utf-8'))
    record[field] = value
    window.path.write_text(json.dumps(record), encoding='utf-8')
    text = window.path.read_text(encoding='utf-8')
    for extra in ((), ('--rollback',)):
        code = sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout), *extra], fake.env)
        out = capsys.readouterr().out
        assert code == 1 and f'Refused: window record unreadable: {window.path}. Nothing changed.' in out, out
    assert window.path.read_text(encoding='utf-8') == text


def test_rollback_from_the_wrong_folder_is_refused_before_any_mark(fake, capsys):
    record = fake.roots.stamp_folder(STAMP) / 'window.json'
    code = sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout), '--rollback'], fake.env)
    assert code == 1 and 'Refused' in capsys.readouterr().out and not record.exists()
    window = sw.Window.at(fake.roots, STAMP)
    window.mark('F2', 'before')
    text = record.read_text(encoding='utf-8')
    code = sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout), '--rollback'], fake.env)
    assert code == 1 and 'Refused' in capsys.readouterr().out and record.read_text(encoding='utf-8') == text


def test_python_inside_the_checkout_through_a_link_blocks(fake, monkeypatch, tmp_path):
    link = tmp_path / 'link'
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(fake.checkout.parent), str(link))
    else:
        link.symlink_to(fake.checkout.parent, target_is_directory=True)
    try:
        roots = sw.Roots.from_env(fake.env, link / 'CIDE')
        monkeypatch.setattr(sys, 'executable', str(fake.checkout / '.venv' / 'Scripts' / 'python.exe'))
        texts = [blocker.text for blocker in sw.preconditions(roots, fake.env)]
        assert any('Python runs from inside the checkout' in text for text in texts), texts
    finally:
        os.unlink(link) if sys.platform != 'win32' else os.rmdir(link)


def test_deleted_cwd_is_a_listed_blocker(fake, monkeypatch, capsys):
    def gone(cls):
        raise FileNotFoundError(2, 'No such folder')

    monkeypatch.setattr(Path, 'cwd', classmethod(gone))
    texts = [blocker.text for blocker in sw.preconditions(fake.roots, fake.env)]
    assert len(texts) == 1 and "this terminal's folder is gone" in texts[0], texts
    assert sw.main(['--checkout', str(fake.checkout)], fake.env) == 1
    assert "this terminal's folder is gone" in capsys.readouterr().out
