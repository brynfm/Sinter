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
from sinter_window_fakes import DEV, MACHINE, SHARED_URL, SINTER, STUB_ENV, build_template, git

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'sinter_window.py'
REFUSED_STEMS = {'claude', 'code', 'code-insiders', 'agy', 'antigravity', 'schtasks'}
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
    commands = {**getattr(sw, 'BRANCH_COMMANDS', {}), **getattr(sw, 'OLD_COMMANDS', {})}  # getattr: red run collects
    for crlf in (False, True):
        folder = base / ('crlf' if crlf else 'lf')
        build_template(folder, crlf, env, SCRIPT.read_bytes(), commands)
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
    stub = tmp_path / 'stub'
    stub.mkdir(exist_ok=True)
    (stub / 'editor.txt').write_text('cide.cide\n', encoding='utf-8')
    env = {**os.environ, STUB_ENV: str(stub)}
    checkout = tmp_path / 'Dev' / 'CIDE'
    git(checkout, 'remote', 'set-url', 'origin', str(tmp_path / 'remote.git'), env=env)
    roots = sw.Roots.from_env(env, checkout)
    fake = SimpleNamespace(checkout=checkout, remote=tmp_path / 'remote.git', home=tmp_path / 'home',
                           claude=roots.claude, roots=roots, env=env, stub=stub)
    fake.head = lambda: git(checkout, 'rev-parse', 'sinter-rename', env=env)
    (roots.claude / 'cide').mkdir(parents=True, exist_ok=True)
    (roots.claude / 'cide' / 'installed.json').write_text(json.dumps({'machine': MACHINE}), encoding='utf-8')
    if record:
        write_full_record(roots.claude, fake.head())
    return fake


def _editor(stub: Path):
    def run_editor(*args: str) -> subprocess.CompletedProcess:
        assert args == ('--list-extensions',), args
        return subprocess.CompletedProcess(args, 0, (stub / 'editor.txt').read_text(encoding='utf-8'), '')
    return run_editor


@pytest.fixture
def fake(tmp_path, templates, confine, monkeypatch):
    made = make_fake(tmp_path, templates)
    made.monkeypatch, made.copy_bytes = monkeypatch, SCRIPT.read_bytes()
    monkeypatch.setattr(sw, 'RUN_EDITOR', _editor(made.stub), raising=False)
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
    monkeypatch.setattr(sw, 'forward', lambda run: 0, raising=False)  # F2-F9: their own tests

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


# -- F2-F9, aborts, the old installer's last step ----------------------------------------------------------------------


class Killed(BaseException):
    """The window process dying: a BaseException, so no `except` in the window catches it."""


def at_f1_done(fake, answer: str = 'y') -> None:
    """window.json as F1 leaves it: step tests start at F2 (F1's own tests are above; its checks cost git calls)."""
    when = FIXED_NOW.isoformat(timespec='seconds')
    record = {'stamp': STAMP, 'checkout': str(fake.checkout), 'new_checkout': str(fake.roots.new_checkout),
              'answer': answer, 'machine': MACHINE, 'rehearse': None, 'data': {},
              'marks': {step: {'before': when, 'after': when} for step in ('F0', 'F1')}}
    folder = fake.roots.stamp_folder(STAMP)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'window.json').write_text(json.dumps(record), encoding='utf-8')


def record_of(fake) -> dict:
    return json.loads((fake.roots.stamp_folder(STAMP) / 'window.json').read_text(encoding='utf-8'))


def stub_log(fake) -> list[list[str]]:
    path = fake.stub / 'log.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def logged_keys(fake) -> list[str]:
    values = {'stamp': STAMP, 'old': str(fake.checkout), 'new': str(fake.roots.new_checkout), 'machine': MACHINE,
              'rehearse': None}
    table = {tuple(sw.fill(template, values)): key
             for key, template in {**sw.BRANCH_COMMANDS, **sw.OLD_COMMANDS}.items()}
    table[(*sw.fill(sw.BRANCH_COMMANDS['rename_project'], values), '--history')] = 'rename_project'
    return [table.get(tuple(argv), f'unknown {argv}') for argv in stub_log(fake)]


def fail_at(fake, *lines: str) -> None:
    (fake.stub / 'fail_at.txt').write_text(''.join(line + '\n' for line in lines), encoding='utf-8')


def f9_first_line() -> str:
    return sw.F9_TEXT.split('\n')[0]


def state(fake) -> dict:
    """What an abort puts back: files under Dev and home by content (no .git, no stamp folder), git config, refs,
    HEAD, the common dir's state folder, the editor's extensions."""
    files = {}
    for root in (fake.checkout.parent, fake.home):
        for path in root.rglob('*'):
            if '.git' not in path.parts and 'sinter-migration' not in path.parts:
                files[path.relative_to(root.parent).as_posix()] = path.read_bytes() if path.is_file() else None
    here = fake.checkout if fake.checkout.exists() else fake.roots.new_checkout
    return {'files': files, 'config': sorted(git(here, 'config', '--local', '--list', env=fake.env).splitlines()),
            'refs': git(here, 'for-each-ref', '--format=%(refname) %(objectname)', env=fake.env),
            'head': git(here, 'rev-parse', 'HEAD', env=fake.env),
            'common': sorted(path.name for path in (here / '.git').iterdir() if path.name in ('cide', 'sinter')),
            'editor': (fake.stub / 'editor.txt').read_text(encoding='utf-8')}


def assert_original(fake, before: dict) -> None:
    assert fake.checkout.is_dir() and not fake.roots.new_checkout.exists()
    after = state(fake)
    for key in before:
        assert after[key] == before[key], key


def kill_at(monkeypatch, step: str, phase: str) -> None:
    """The window dies at a mark: `before` once that mark is on disk (act not run); `after` once the act ran (mark
    not saved). The next run uses the real mark."""
    real = sw.Window.mark

    def mark(self, name, at, **data):
        if (name, at) == (step, phase):
            if at == 'before':
                real(self, name, at, **data)
            monkeypatch.setattr(sw.Window, 'mark', real)
            raise Killed(f'{name} {at}')
        real(self, name, at, **data)

    monkeypatch.setattr(sw.Window, 'mark', mark)


def window_killed(fake) -> None:
    as_stamp_copy(fake)
    with pytest.raises(Killed):
        sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout)], fake.env)


def fail_git(monkeypatch, *words: str) -> None:
    """The first git call holding `words` (adjacent) fails, once: the undo's own calls run."""
    real, left = sw.RUN, [1]

    def run(args, **kwargs):
        if args[0] == 'git' and left[0] and any(tuple(args[at:at + len(words)]) == words for at in range(len(args))):
            left[0] = 0
            return subprocess.CompletedProcess(args, 1, '', 'injected failure')
        return real(args, **kwargs)

    monkeypatch.setattr(sw, 'RUN', run)


def fail_move(monkeypatch, source: Path) -> None:
    real, left = sw.MOVE, [1]

    def move(old, new):
        if Path(old) == source and left[0]:
            left[0] = 0
            raise PermissionError(13, 'in use by another process', str(old))
        return real(old, new)

    monkeypatch.setattr(sw, 'MOVE', move)


def remotes(fake, *names: str) -> Path:
    folder = fake.remote.parent / 'remotes'
    for name in names:
        shutil.copytree(fake.remote, folder / name)
    return folder


def test_full_run_reaches_f9(fake, monkeypatch, capsys):
    monkeypatch.setattr(sw, 'ASK', lambda prompt: 'y')

    code, out = run_window(fake, capsys)

    old, new = str(fake.checkout), fake.roots.new_checkout
    assert code == 0, out
    assert stub_log(fake) == [
        ['sinter.py', 'migrate', '--stamp', STAMP],
        ['sinter.py', 'migrate', '--stamp', STAMP, '--moved-from', old, '--apply'],
        ['sinter.py', 'install', '--machine', MACHINE, '--apply'],
        ['sinter.py', 'install', '--harness', 'antigravity', '--apply'],
        ['sinter.py', 'migrate', '--verify'],
        ['skills/sessions/skill/sessions.py', 'rename-project', '--from', old, '--to', str(new), '--apply',
         '--history'],
        ['sinter.py', 'migrate', '--stamp', STAMP, '--restamp']]
    assert new.name == 'Sinter' and new.is_dir() and not fake.checkout.exists()
    config = git(new, 'config', '--local', '--list', env=fake.env).splitlines()
    assert f'sinter.sharedurl={SHARED_URL}' in config and not any(line.startswith('cide.') for line in config)
    assert 'user.name=Sinter' in config and 'user.email=sinter@example.invalid' in config
    refs = git(new, 'for-each-ref', '--format=%(refname)', env=fake.env).splitlines()
    assert 'refs/sinter/shared/main' in refs and 'refs/cide/shared/main' not in refs
    assert (new / '.git' / 'sinter' / 'state.json').is_file() and not (new / '.git' / 'cide').exists()
    assert git(new, 'rev-parse', 'HEAD', env=fake.env) == git(new, 'rev-parse', 'sinter-rename', env=fake.env)
    record = record_of(fake)
    assert record['machine'] == MACHINE and all('after' in record['marks'][step] for step in sw.STEPS[1:])
    assert (fake.roots.stamp_folder(STAMP) / 'plan.txt').read_text(encoding='utf-8').startswith('plan:')
    tail = out.split(f9_first_line())[1]
    assert tail.index('/rename sinter coordinator') < tail.index('/rename sinter dev')
    assert tail.count('claude --resume') == 6 and '--rollback' in tail


def test_stub_rejects_unexpected_argv_and_window_aborts(fake, monkeypatch, capsys):
    ran = subprocess.run([sys.executable, str(fake.checkout / 'cide.py'), 'install', '--bogus'], env=fake.env,
                         capture_output=True, text=True)
    assert ran.returncode == 2
    at_f1_done(fake)
    before = state(fake)
    monkeypatch.setitem(sw.BRANCH_COMMANDS, 'plan', (*sw.BRANCH_COMMANDS['plan'], '--bogus'))

    code, out = run_window(fake, capsys)

    assert code == 1 and 'Stopped at F4' in out, out
    assert ['sinter.py', 'migrate', '--stamp', STAMP, '--bogus'] in stub_log(fake)
    assert_original(fake, before)


@pytest.mark.parametrize('step', ['F2', 'F3', 'F4', 'F5', 'F6', 'F7'])
def test_failure_at_each_step_restores_original(step, fake, monkeypatch, capsys):
    at_f1_done(fake)
    before = state(fake)
    if step == 'F2':
        fail_move(monkeypatch, fake.checkout)
    elif step == 'F3':
        fail_git(monkeypatch, 'merge')
    else:
        fail_at(fake, {'F4': 'plan 1', 'F5': 'apply 1', 'F6': 'install_ag 1', 'F7': 'verify 1'}[step])

    code, out = run_window(fake, capsys)

    assert code == 1 and f'Stopped at {step}' in out, out
    assert_original(fake, before)
    if step in ('F6', 'F7'):
        assert logged_keys(fake)[-3:] == ['rollback_in_run', 'old_plan', 'old_apply_remove']


@pytest.mark.parametrize('point', ['prune', 'email', 'ref', 'common'])
def test_f3_interrupted_part_way_restores(point, fake, monkeypatch, capsys):
    at_f1_done(fake)
    before = state(fake)
    if point == 'common':
        fail_move(monkeypatch, fake.roots.new_checkout / '.git' / 'cide')
    else:
        words = {'prune': ('worktree', 'prune'), 'email': ('user.email', 'sinter@example.invalid'),
                 'ref': ('update-ref', '-d')}[point]
        fail_git(monkeypatch, *words)

    code, out = run_window(fake, capsys)

    assert code == 1 and 'Stopped at F3' in out, out
    assert_original(fake, before)


def test_f3_origin_switched_then_abort_puts_url_back(fake, capsys):
    folder = remotes(fake, 'CIDE.git', 'Sinter.git')
    git(fake.checkout, 'remote', 'set-url', 'origin', str(folder / 'CIDE.git'), env=fake.env)
    at_f1_done(fake)
    before = state(fake)
    fail_at(fake, 'plan 1')

    code, out = run_window(fake, capsys)

    assert code == 1 and 'Stopped at F4' in out, out
    assert record_of(fake)['data']['F3']['origin_set'] == str(folder / 'Sinter.git')
    assert git(fake.checkout, 'config', 'remote.origin.url', env=fake.env) == str(folder / 'CIDE.git')
    assert_original(fake, before)


def test_f6_killed_mid_install_uses_in_run_rollback(fake, monkeypatch, capsys):
    at_f1_done(fake)
    before = state(fake)
    real = sw.RUN

    def run(args, **kwargs):
        if 'antigravity' in args:
            raise Killed('mid install')
        return real(args, **kwargs)

    monkeypatch.setattr(sw, 'RUN', run)
    window_killed(fake)
    monkeypatch.setattr(sw, 'RUN', real)
    (fake.stub / 'log.jsonl').unlink()

    code, out = run_window(fake, capsys)

    assert code == 1, out
    assert logged_keys(fake) == ['rollback_in_run_check', 'rollback_in_run', 'old_plan', 'old_apply_remove']
    assert_original(fake, before)


def test_f8_failure_completes_with_rerun_line(fake, capsys):
    at_f1_done(fake)
    fail_at(fake, 'rename_project 2 a file is held')

    code, out = run_window(fake, capsys)

    record = record_of(fake)
    assert code == 0, out
    assert record['data']['F8']['exit'] == 2 and 'after' in record['marks']['F9']
    tail = out.split(f9_first_line())[1]
    assert 'rename-project --from' in tail and '--history' in tail


@pytest.mark.parametrize('phase', ['before', 'after'])
@pytest.mark.parametrize('step', ['F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9'])
def test_killed_at_each_step_rerun(step, phase, fake, monkeypatch, capsys):
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, step, phase)
    window_killed(fake)
    capsys.readouterr()
    (fake.stub / 'log.jsonl').unlink(missing_ok=True)

    code, out = run_window(fake, capsys)

    keys = logged_keys(fake)
    if step in ('F5', 'F6', 'F7'):  # RERUN: abort
        assert code == 1, out
        assert keys[:2] == ['rollback_in_run_check', 'rollback_in_run'], keys
        assert_original(fake, before)
        return
    new = fake.roots.new_checkout
    assert code == 0, out
    assert 'after' in record_of(fake)['marks']['F9'] and new.is_dir() and not fake.checkout.exists()
    assert git(new, 'rev-parse', 'HEAD', env=fake.env) == git(new, 'rev-parse', 'sinter-rename', env=fake.env)
    assert keys[0] == ('rollback_check' if step in ('F8', 'F9') else 'plan'), keys
    assert keys[-1] == 'restamp' and 'rollback_in_run' not in keys


@pytest.mark.parametrize('blocker', ['claude', 'cwd'])
def test_resume_before_f2_runs_the_quiet_check_again(blocker, fake, monkeypatch, capsys):
    at_f1_done(fake)
    if blocker == 'claude':
        monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: [_proc('claude.exe')])
    else:
        monkeypatch.chdir(fake.checkout)

    code, out = run_window(fake, capsys)

    assert code == 1 and 'Refused' in out, out
    assert fake.checkout.is_dir() and not fake.roots.new_checkout.exists()
    assert 'F2' not in record_of(fake)['marks'] and stub_log(fake) == []


BRIEF_COMMANDS = {
    'plan': 'sinter.py migrate --stamp S', 'apply': 'sinter.py migrate --stamp S --moved-from O --apply',
    'rollback_in_run': 'sinter.py migrate --rollback S --in-run',
    'rollback_in_run_check': 'sinter.py migrate --rollback S --in-run --check',
    'rollback_check': 'sinter.py migrate --rollback S --check', 'rollback': 'sinter.py migrate --rollback S',
    'rollback_accept': 'sinter.py migrate --rollback S --accept-loss',
    'restamp': 'sinter.py migrate --stamp S --restamp', 'verify': 'sinter.py migrate --verify',
    'install': 'sinter.py install --machine M --apply', 'install_ag': 'sinter.py install --harness antigravity --apply',
    'rename_project': 'skills/sessions/skill/sessions.py rename-project --from O --to N --apply'}
BRIEF_OLD_COMMANDS = {'old_plan': 'cide.py install --machine M', 'old_apply': 'cide.py install --machine M --apply',
                      'old_apply_remove': 'cide.py install --machine M --apply --remove-extension sinter.sinter'}


def test_commands_fill_rehearse_both_forms():
    values = {'stamp': 'S', 'old': 'O', 'new': 'N', 'machine': 'M'}
    for table, brief in ((sw.BRANCH_COMMANDS, BRIEF_COMMANDS), (sw.OLD_COMMANDS, BRIEF_OLD_COMMANDS)):
        assert set(table) == set(brief)
        for key, template in table.items():
            real = sw.fill(template, {**values, 'rehearse': None})
            rehearsal = sw.fill(template, {**values, 'rehearse': 'D'})
            assert real == brief[key].split(), key
            assert rehearsal == real + (['--rehearse', 'D'] if '{rehearse}' in template else []), key
    assert sw.fill(('{old}x', '{rehearse}', 'y'), {'old': '{new}', 'rehearse': 'D'}) == ['{new}x', '--rehearse', 'D',
                                                                                         'y']
    assert sw.RERUN == {'F2': 'forward', 'F3': 'forward', 'F4': 'forward', 'F5': 'abort', 'F6': 'abort',
                        'F7': 'abort', 'F8': 'forward', 'F9': 'forward'}
    assert sw.undo_steps('F3') == sw.undo_steps('F4') == ('reset', 'git_back', 'folder_back')
    assert sw.undo_steps('F5') == ('migrate_rollback', 'reset', 'git_back', 'folder_back')
    assert sw.undo_steps('F6') == sw.undo_steps('F7') == (*sw.undo_steps('F5'), 'old_install')
    assert sw.undo_steps('after') == ('guard', 'f8_back', 'migrate_rollback', 'folder_back', 'git_back', 'reset',
                                      'old_install')


def write_old_plan(fake, text: str) -> None:
    (fake.stub / 'old_plan.txt').write_text(text, encoding='utf-8')


def test_last_step_plan_then_apply(fake, capsys):
    write_old_plan(fake, '  install cide.cide\nReminder: restart the editor.\n')

    assert sw.old_install_last_step(fake.roots, MACHINE, fake.env) == 0

    assert stub_log(fake) == [['cide.py', 'install', '--machine', MACHINE],
                              ['cide.py', 'install', '--machine', MACHINE, '--apply']]


def test_last_step_other_item_stops_and_reports(fake, capsys):
    write_old_plan(fake, '  install cide.cide\n  add rules/extra.md\n')

    assert sw.old_install_last_step(fake.roots, MACHINE, fake.env) == 1

    assert 'add rules/extra.md' in capsys.readouterr().out
    assert stub_log(fake) == [['cide.py', 'install', '--machine', MACHINE]]


@pytest.mark.parametrize('listed', [True, False])
def test_last_step_flag_only_when_editor_lists_new_extension(listed, fake):
    (fake.stub / 'editor.txt').write_text('cide.cide\n' + ('sinter.sinter\n' if listed else ''), encoding='utf-8')
    write_old_plan(fake, '  extra sinter.sinter\n  extra someone.theirs\n')  # a person's own extra never blocks

    assert sw.old_install_last_step(fake.roots, MACHINE, fake.env) == 0

    flag = ['--remove-extension', 'sinter.sinter'] if listed else []
    assert stub_log(fake)[-1] == ['cide.py', 'install', '--machine', MACHINE, '--apply', *flag]


@pytest.mark.parametrize('ending', ['finished', 'aborted'])
def test_never_pushes_never_kills(ending, fake, monkeypatch, capsys):
    calls, real = [], sw.RUN
    monkeypatch.setattr(sw, 'RUN', lambda args, **kwargs: calls.append(list(args)) or real(args, **kwargs))
    monkeypatch.setattr(os, 'kill', lambda *args: pytest.fail('os.kill called'))
    at_f1_done(fake)
    if ending == 'aborted':
        fail_at(fake, 'verify 1')

    code, out = run_window(fake, capsys)

    assert code == (1 if ending == 'aborted' else 0), out
    assert calls and not [args for args in calls if 'push' in args]
    assert not [args for args in calls if Path(args[0]).stem.casefold() in {'taskkill', 'kill', 'pkill'}]
    source = SCRIPT.read_text(encoding='utf-8')
    assert not [word for word in ('os.kill', 'taskkill', 'Stop-Process', '.terminate(', "'push'") if word in source]


@pytest.mark.parametrize('remote', ['missing', 'empty'])
def test_origin_left_when_new_url_does_not_answer(remote, fake, capsys):
    folder = remotes(fake, 'CIDE.git')
    if remote == 'empty':
        git(folder, 'init', '-q', '--bare', 'Sinter.git', env=fake.env)
    old_url, new_url = str(folder / 'CIDE.git'), str(folder / 'Sinter.git')
    git(fake.checkout, 'remote', 'set-url', 'origin', old_url, env=fake.env)
    at_f1_done(fake)

    code, out = run_window(fake, capsys)

    new = fake.roots.new_checkout
    assert code == 0, out
    assert git(new, 'config', 'remote.origin.url', env=fake.env) == old_url
    assert record_of(fake)['data']['F3']['origin_left'] == new_url
    assert f'git remote set-url origin {new_url}' in out.split(f9_first_line())[1]


@pytest.mark.parametrize('data', [{'F3': {'origin': 5}}, {'F3': []}, {'undo': {'steps': ['nope']}},
                                  {'undo': {'from': 'F5', 'steps': 'reset'}}, {'F8': {'moves': [['a']]}},
                                  {'F9': {'void': [3]}}, {'abort_refused': 'x'}])
def test_window_data_with_a_wrong_type_is_refused(data, fake, capsys):
    at_f1_done(fake)
    path = fake.roots.stamp_folder(STAMP) / 'window.json'
    path.write_text(json.dumps({**record_of(fake), 'data': data}), encoding='utf-8')

    code, out = run_window(fake, capsys)

    assert code == 1 and 'window record unreadable' in out, out
    assert fake.checkout.is_dir() and stub_log(fake) == []
