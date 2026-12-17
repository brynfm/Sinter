"""scripts/sinter_window.py part 1: F0 copy + respawn, F1 preconditions, window record. Every test runs on a fake
checkout (tmp git repo, bare remote as origin) and a fake home; the module fixture confines every root and refuses the
apps the window must never start."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sinter_window_fakes import DEV, MACHINE, SHARED_URL, SINTER, STUB_ENV, build_template, git

try:  # installer package under either name: this file is kept out of the rename
    from sinterlib import extensions
except ImportError:
    from cidelib import extensions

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
    monkeypatch.setattr(sw, 'TTY', lambda: True, raising=False)  # a terminal to type on; the no-TTY tests set False
    monkeypatch.setattr(sw, 'SPAWN', lambda *args, **kwargs: pytest.fail('unexpected spawn'))
    monkeypatch.setattr(sw, 'NOW', lambda: FIXED_NOW)
    # the account's real home (OS, not env): a sibling of tmp_path, outside every rehearsal DIR here
    monkeypatch.setattr(sw, 'REAL_HOME', lambda: tmp_path.parent / f'{tmp_path.name}-real', raising=False)
    return home


def test_fake_init_ignores_ambient_template(tmp_path):
    template = tmp_path / 'outside template'
    template.mkdir()
    (template / 'outside-marker').touch()
    env = {**os.environ, 'GIT_TEMPLATE_DIR': str(template)}

    git(tmp_path, 'init', '-q', 'checkout', env=env)
    git(tmp_path, 'init', '-q', '--bare', 'remote.git', env=env)

    for repo in (tmp_path / 'checkout' / '.git', tmp_path / 'remote.git'):
        assert (repo / 'HEAD').is_file()
        assert not (repo / 'outside-marker').exists()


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


def _editor(stub: Path, seen: list | None = None):
    def run_editor(*args: str, env=None) -> subprocess.CompletedProcess:
        assert args == ('--list-extensions',), args
        if seen is not None:
            seen.append(env)
        return subprocess.CompletedProcess(args, 0, (stub / 'editor.txt').read_text(encoding='utf-8'), '')
    return run_editor


def faked(tmp_path, templates, monkeypatch, crlf: bool = False) -> SimpleNamespace:
    made = make_fake(tmp_path, templates, crlf)
    made.monkeypatch, made.copy_bytes = monkeypatch, SCRIPT.read_bytes()
    monkeypatch.setattr(sw, 'RUN_EDITOR', _editor(made.stub), raising=False)
    return made


@pytest.fixture
def fake(tmp_path, templates, confine, monkeypatch):
    return faked(tmp_path, templates, monkeypatch)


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


def test_check_skips_pi_guard_config_files(fake, capsys):
    """j342: runs/<run>.guard.json is the run's guard config, not a run record: never read as one."""
    runs = fake.roots.pi_state(fake.env) / 'runs'
    runs.mkdir(parents=True)
    (runs / 'j1-1.guard.json').write_text(json.dumps({'python': 'python', 'guard': 'g'}), encoding='utf-8')

    code, out = run_check(fake, capsys)

    assert code == 0, out
    assert 'Pi run' not in out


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


def sessions_db(checkout: Path, *names: str | None) -> Path:
    """The project's sessions database (sessions_store.py: `sessions` rows with a `name`), git-excluded as in a real
    project."""
    path = checkout / '.claude' / 'session-roles' / 'sessions.db'
    path.parent.mkdir(parents=True)
    info = checkout / '.git' / 'info'
    info.mkdir(exist_ok=True)
    with open(info / 'exclude', 'a', encoding='utf-8') as handle:
        handle.write('/.claude/session-roles/\n')
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)')
    db.executemany('INSERT INTO sessions (name) VALUES (?)', [(name,) for name in names])
    db.commit()
    db.close()
    return path


def test_session_titles_from_the_project_db(tmp_path, fake):
    assert sw.session_titles(tmp_path) is None  # no database: F9 falls back to SESSION_TITLES
    (tmp_path / '.claude' / 'session-roles').mkdir(parents=True)
    (tmp_path / '.claude' / 'session-roles' / 'sessions.db').write_text('not a database', encoding='utf-8')
    assert sw.session_titles(tmp_path) is None
    path = sessions_db(fake.checkout, 'cide dev', None, 'other x', 'cide security', 'cide coordinator', 'cide dev')
    before = path.read_bytes()
    assert sw.session_titles(fake.checkout) == ['coordinator', 'dev', 'security', 'tests', 'backup', 'pm', 'pi']
    assert path.read_bytes() == before
    # a db without security still prints it: a live session may be registered in another store
    db = sqlite3.connect(path)
    db.execute("DELETE FROM sessions WHERE name = 'cide security'")
    db.commit()
    db.close()
    assert 'security' in sw.session_titles(fake.checkout)
    window = sw.Window.at(fake.roots, STAMP)
    window.record['sessions'] = ['coordinator', 'security']
    text = sw.f9_text(sw.Run(window, fake.roots, fake.env))
    assert '/rename sinter security' in text and '/rename sinter dev' not in text


def test_f1_asks_one_question_after_checks(fake, monkeypatch, capsys):
    sessions_db(fake.checkout, 'cide dev', 'cide coordinator')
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
    assert record['sessions'] == ['coordinator', 'dev', *[t for t in sw.SESSION_TITLES if t not in ('coordinator', 'dev')]]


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


def test_names_a_folder_followed_by_a_comma():
    """migrate's boundary (`(?![\\w.-])`): a list `<folder>,x` names the folder."""
    assert sw._names('robocopy /xd C:/Dev/CIDE,C:/Other', Path('C:/Dev/CIDE'))


@pytest.mark.skipif(sys.platform != 'win32', reason='the MSYS `/c/...` form is a Windows spelling')
def test_names_a_folder_in_its_bash_form():
    """WF-m1: migrate_quiet._spellings: a Git Bash command line writes `C:/Dev/CIDE` as `/c/Dev/CIDE`."""
    assert sw._names('bash -c "cd /c/Dev/CIDE/y"', Path('C:/Dev/CIDE'))
    assert not sw._names('x /c/Dev/CIDE2', Path('C:/Dev/CIDE'))


def test_quiet_and_scope_see_a_linked_checkout_resolved(fake, tmp_path):
    """WF-m1: the checkout given through a link: a process naming or working in its resolved path is seen."""
    link = tmp_path / 'link'
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(fake.checkout.parent), str(link))
    else:
        link.symlink_to(fake.checkout.parent, target_is_directory=True)
    try:
        roots = sw.Roots.from_env(fake.env, link / 'CIDE')
        said = sw.quiet_blockers(roots, [_proc('git.exe', 'git status', pid=65, cwd=str(fake.checkout))], set())
        assert said == [f'pid 65 (git.exe) works in the checkout {roots.checkout}']
        assert sw._in_scope(_proc('python.exe', f'python {fake.checkout}/x.py'), link / 'CIDE')
    finally:
        os.unlink(link) if sys.platform != 'win32' else os.rmdir(link)


@pytest.mark.parametrize('name,command,kind', [
    ('bun.exe', 'bun C:\\Users\\u\\.vscode\\extensions\\anthropic.claude-code-2.1.0\\cli.js', 'Claude Code'),
    ('deno', 'deno run /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js', 'Claude Code'),
    ('Code Insiders', 'Code Insiders', 'VS Code'), ('codeinsiders.exe', 'codeinsiders', 'VS Code'),
    ('Code.exe', 'Code.exe --ext anthropic.claude-code', 'VS Code'), ('python.exe', 'python x.py', None)])
def test_app_kind_mirrors_migrate(name, command, kind):
    """WF-m2: migrate_quiet._kind: any command holding a Claude Code package marker; VS Code names compacted."""
    assert sw._app_kind(_proc(name, command)) == kind


def test_quiet_blocks_a_vscode_helper(fake):
    said = sw.quiet_blockers(fake.roots, [_proc('Code Helper (Renderer).exe', pid=60)], set())
    assert said == ['VS Code is running: pid 60 (Code Helper (Renderer).exe)']
    said = sw.quiet_blockers(fake.roots, [_proc('Code - Insiders Helper (GPU)', pid=61)], set())
    assert said == ['VS Code is running: pid 61 (Code - Insiders Helper (GPU))']


def test_quiet_blocks_an_antigravity_helper(fake):
    said = sw.quiet_blockers(fake.roots, [_proc('Antigravity Helper (Plugin).exe', pid=62)], set())
    assert said == ['Antigravity is running: pid 62 (Antigravity Helper (Plugin).exe)']


def test_quiet_blocks_a_process_naming_the_new_state_folder(fake):
    new_state = fake.claude / 'sinter'
    said = sw.quiet_blockers(fake.roots, [_proc('python.exe', f'python {new_state}/x.py', pid=63)], set())
    assert said == [f'pid 63 (python.exe) uses a state folder: {new_state}']


def test_quiet_blocks_a_state_folder_followed_by_a_comma(fake):
    state = fake.claude / 'cide'
    said = sw.quiet_blockers(fake.roots, [_proc('robocopy.exe', f'robocopy /xd {state},C:/elsewhere', pid=64)], set())
    assert said == [f'pid 64 (robocopy.exe) uses a state folder: {state}']


@pytest.mark.parametrize('key', ['rollback_check', 'end_check'])
@pytest.mark.parametrize('stdout', ['', 'REHEARSAL: every root under C:/rehearse\n'])
def test_listing_refusal_reason_comes_from_stderr(key, stdout):
    """migrate under `--check` writes its refusal to stderr (I-9); a rehearsal's stdout holds only REHEARSAL_LINE."""
    ran = subprocess.CompletedProcess([], 1, stdout=stdout, stderr='Claude Code runs: pid 77 claude.exe\n')
    run = SimpleNamespace(child=lambda name, echo=True: ran, argv=lambda name: [name])
    with pytest.raises(sw.Refused) as refused:
        sw._listing(run, key)
    assert str(refused.value) == 'migrate refused: Claude Code runs: pid 77 claude.exe'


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


def at_f1_done(fake, answer: str = 'y', rehearse: Path | None = None) -> None:
    """window.json as F1 leaves it: step tests start at F2 (F1's own tests are above; its checks cost git calls)."""
    when = FIXED_NOW.isoformat(timespec='seconds')
    record = {'stamp': STAMP, 'checkout': str(fake.checkout), 'new_checkout': str(fake.roots.new_checkout),
              'answer': answer, 'machine': MACHINE, 'rehearse': str(rehearse) if rehearse else None, 'data': {},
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
        ['sinter.py', 'migrate', '--stamp', STAMP, '--end', '--check'],
        ['sinter.py', 'migrate', '--stamp', STAMP, '--end', '--accept-loss']]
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
    assert tail.count('claude --resume') == len(sw.SESSION_TITLES) and '--rollback' in tail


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
        assert logged_keys(fake)[-3:] == ['rollback_accept', 'old_plan', 'old_apply_remove']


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
        assert keys[:2] == ['rollback_check', 'rollback_accept'], keys
        assert_original(fake, before)
        return
    new = fake.roots.new_checkout
    assert code == 0, out
    assert 'after' in record_of(fake)['marks']['F9'] and new.is_dir() and not fake.checkout.exists()
    assert git(new, 'rev-parse', 'HEAD', env=fake.env) == git(new, 'rev-parse', 'sinter-rename', env=fake.env)
    assert keys[0] == {'F8': 'rename_project', 'F9': 'end_check'}.get(step, 'plan'), keys
    assert keys[-1] == 'end' and 'rollback_accept' not in keys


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
    'rollback_check': 'sinter.py migrate --rollback S --check', 'rollback': 'sinter.py migrate --rollback S',
    'rollback_accept': 'sinter.py migrate --rollback S --accept-loss',
    'end_check': 'sinter.py migrate --stamp S --end --check', 'end': 'sinter.py migrate --stamp S --end --accept-loss',
    'verify': 'sinter.py migrate --verify',
    'install': 'sinter.py install --machine M --apply', 'install_ag': 'sinter.py install --harness antigravity --apply',
    'rename_project': 'skills/sessions/skill/sessions.py rename-project --from O --to N --apply'}
BRIEF_OLD_COMMANDS = {'old_plan': 'cide.py install --machine M', 'old_apply': 'cide.py install --machine M --apply',
                      'old_apply_remove': 'cide.py install --machine M --apply --remove-extension sinter.sinter',
                      'old_plan_ag': 'cide.py install --harness antigravity',
                      'old_apply_ag': 'cide.py install --harness antigravity --apply'}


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
    assert sw.undo_steps('F5') == ('listing', 'migrate_rollback', 'reset', 'git_back', 'folder_back')
    assert sw.undo_steps('F6') == sw.undo_steps('F7') == (*sw.undo_steps('F5'), 'old_install')
    assert sw.undo_steps('F8') == sw.undo_steps('F9') == ('listing', 'f8_back', *sw.undo_steps('F6')[1:])
    assert sw.undo_steps('after') == ('listing', 'f8_back', 'migrate_rollback', 'folder_back', 'git_back', 'reset',
                                      'old_install')


def write_old_plan(fake, text: str) -> None:
    (fake.stub / 'old_plan.txt').write_text(text, encoding='utf-8')


def old_plan_text(fake, missing=(), extras=(), retiring=(), files: str = '') -> str:
    """The old installer's plan as it prints it: file lines (`cidelib/plan.py` format_plan), then the extension lines
    from `cidelib/extensions.py` format_lines itself (I1: a hand-written format hid the editor label)."""
    editor = extensions.EDITORS[0]
    plan = extensions.EditorPlan(editor, {}, [extensions.Step(*step) for step in missing], list(extras),
                                 list(retiring), None)
    ctx = SimpleNamespace(values={'home': str(fake.home)}, machine={})
    lines = extensions.format_lines(ctx, extensions.Extensions(('a', 'b', 'c', 'd'), [plan]))
    return files + '\n'.join(lines) + '\nReminder: restart the editor.\n'


@pytest.mark.parametrize('action', [('install',), ('update', '0.1 here; CIDE has 0.2')])
def test_last_step_plan_then_apply(action, fake, capsys):
    write_old_plan(fake, old_plan_text(fake, missing=[('cide.cide', *action)]))

    assert sw.old_install_last_step(fake.roots, MACHINE, fake.env) == 0, capsys.readouterr().out

    assert stub_log(fake) == [['cide.py', 'install', '--machine', MACHINE],
                              ['cide.py', 'install', '--machine', MACHINE, '--apply']]


@pytest.mark.parametrize('other', ['file', 'retire'])
def test_last_step_other_item_stops_and_reports(other, fake, capsys):
    named = {'file': 'add rules/extra.md', 'retire': 'retire x.y'}[other]
    write_old_plan(fake, old_plan_text(fake, [('cide.cide', 'install')], retiring=['x.y'] * (other == 'retire'),
                                       files='  add      rules/extra.md\n' * (other == 'file')))

    assert sw.old_install_last_step(fake.roots, MACHINE, fake.env) == 1

    assert named in capsys.readouterr().out
    assert stub_log(fake) == [['cide.py', 'install', '--machine', MACHINE]]


@pytest.mark.parametrize('listed', [True, False])
def test_last_step_flag_only_when_editor_lists_new_extension(listed, fake):
    (fake.stub / 'editor.txt').write_text('cide.cide\n' + ('sinter.sinter\n' if listed else ''), encoding='utf-8')
    write_old_plan(fake, old_plan_text(fake, extras=['sinter.sinter', 'someone.theirs']))  # a person's own: no block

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
                                  {'F3': {'merged': 5}}, {'rerun_tree_edits': 'x'},
                                  {'undo': {'from': 'F5', 'steps': [], 'asked': 'x'}}])
def test_window_data_with_a_wrong_type_is_refused(data, fake, capsys):
    at_f1_done(fake)
    path = fake.roots.stamp_folder(STAMP) / 'window.json'
    path.write_text(json.dumps({**record_of(fake), 'data': data}), encoding='utf-8')

    code, out = run_window(fake, capsys)

    assert code == 1 and 'window record unreadable' in out, out
    assert fake.checkout.is_dir() and stub_log(fake) == []


# -- rerun, --rollback, undo kills -------------------------------------------------------------------------------------


FOREIGN = 'C:/elsewhere/newer.txt'  # a path migrate's checks list (the stub prints it)
OTHER_FOREIGN = 'C:/elsewhere/other.txt'


def killed(fake, *extra: str) -> None:
    as_stamp_copy(fake)
    with pytest.raises(Killed):
        sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout), *extra], fake.env)


def fresh_log(fake, capsys) -> None:
    (fake.stub / 'log.jsonl').unlink(missing_ok=True)
    capsys.readouterr()


def with_history(fake) -> None:
    """A history folder (F1 y) and the checkout's test-record folder: F8 moves both, a rollback moves them back."""
    for path in (sw.history_folder(fake.roots) / 'chat.jsonl',
                 fake.claude / 'cide' / 'tests' / sw.record_key(fake.checkout) / 'runs.jsonl'):
        path.parent.mkdir(parents=True)
        path.write_text('{}\n', encoding='utf-8')


def undo_marks(record: dict) -> list[str]:
    return [name for name in record['marks'] if name.startswith(sw.UNDO_MARK)]


def answers(monkeypatch, *given: str) -> list[str]:
    """ASK answers `given` in turn (one more question fails the test); returns the prompts it got."""
    prompts: list[str] = []
    left = list(given)

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        if not left:
            pytest.fail(f'unexpected question: {prompt}')
        return left.pop(0)

    monkeypatch.setattr(sw, 'ASK', ask)
    return prompts


def listing(fake, key: str, *paths: str) -> None:
    """The stub's `rollback_check` or `end_check` lists `paths` (M6 stdout protocol)."""
    (fake.stub / f'{key}.txt').write_text(''.join(path + '\n' for path in paths), encoding='utf-8')


@pytest.mark.parametrize('step', ['F6', 'F7'])
def test_rerun_abort_lists_and_asks_one_yes(step, fake, monkeypatch, capsys):
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, step, 'before')
    window_killed(fake)
    listing(fake, 'rollback_check', FOREIGN, OTHER_FOREIGN)
    fresh_log(fake, capsys)
    prompts = answers(monkeypatch, 'yes')

    code, out = run_window(fake, capsys)

    assert code == 1 and len(prompts) == 1 and '2 file' in prompts[0], out
    assert out.index(FOREIGN) < out.index(OTHER_FOREIGN)
    assert logged_keys(fake)[:2] == ['rollback_check', 'rollback_accept']
    assert_original(fake, before)


@pytest.mark.parametrize('extra', [(), ('--rollback',)])
def test_rerun_refused_while_process_open(extra, fake, monkeypatch, capsys):
    at_f1_done(fake)
    kill_at(monkeypatch, 'F5', 'after')
    window_killed(fake)
    before = (record_of(fake), state(fake))
    fresh_log(fake, capsys)
    monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: [_proc('Code.exe')])

    code, out = run_window(fake, capsys, *extra)

    assert code == 1 and 'Refused' in out, out
    assert stub_log(fake) == [] and (record_of(fake), state(fake)) == before


@pytest.mark.parametrize('row', ['F5', 'F6', 'after', 'accept'])
def test_undo_killed_at_each_step_rerun_completes(row, fake, monkeypatch, capsys):
    """Every undo step of the row killed in turn, before its act and again after it (one window per row: each kill
    point is resumed by the next run, which redoes the act); the last rerun ends at the original."""
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    extra: tuple[str, ...] = ()
    if row in ('F5', 'F6'):
        fail_at(fake, {'F5': 'apply 1', 'F6': 'install_ag 1'}[row])
        steps = sw.undo_steps(row)
    elif row == 'after':
        assert run_window(fake, capsys)[0] == 0
        steps, extra = sw.undo_steps('after'), ('--rollback',)
    else:
        kill_at(monkeypatch, 'F9', 'before')
        window_killed(fake)
        steps, extra = sw.undo_steps('F9'), ('--rollback', '--accept-loss')
    for number, (step, phase) in enumerate((step, phase) for step in steps for phase in sw.PHASES):
        kill_at(monkeypatch, sw.UNDO_MARK + step, phase)
        killed(fake, *(extra if number == 0 else ()))
    capsys.readouterr()

    code, out = run_window(fake, capsys)

    assert code == (1 if row in ('F5', 'F6') else 0), out
    assert 'Undone' in out and record_of(fake)['data']['undo']['finished']
    assert_original(fake, before)
    if row == 'accept':  # --accept-loss before F9 (R2-I4): no listing, migrate's rollback only
        keys = logged_keys(fake)
        assert 'rollback_accept' in keys and 'rollback_check' not in keys, keys


@pytest.mark.parametrize('step', ['F3', 'F4', 'F5', 'F6', 'F7'])
def test_rerun_with_foreign_tracked_edit_lists_and_stops(step, fake, monkeypatch, capsys):
    at_f1_done(fake)
    kill_at(monkeypatch, step, 'before')
    window_killed(fake)
    edited = fake.roots.new_checkout / 'README.md'
    edited.write_bytes(b'edited by hand\n')
    marks = record_of(fake)['marks']
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys)

    assert code == 1 and 'README.md' in out, out
    assert edited.read_bytes() == b'edited by hand\n' and stub_log(fake) == []
    assert record_of(fake)['marks'] == marks


@pytest.mark.parametrize('crlf', [False, True])
def test_interrupted_merge_tree_not_listed(crlf, tmp_path, templates, monkeypatch, capsys):
    fake = faked(tmp_path, templates, monkeypatch, crlf)
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, 'F3', 'before')
    window_killed(fake)
    new, env = fake.roots.new_checkout, fake.env
    for name in ('README.md', 'sinter.py', 'sinterlib/__init__.py'):  # as a merge stopped part way leaves them
        blob = subprocess.run(['git', 'show', f'{sw.BRANCH}:{name}'], cwd=new, env=env, capture_output=True, check=True)
        (new / name).parent.mkdir(exist_ok=True)
        (new / name).write_bytes(blob.stdout)
    (new / 'cide.py').unlink()
    cache = new / 'skills' / 'sessions' / 'skill' / '__pycache__' / 'sessions.pyc'  # branch code ran (m7): ignored
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b'cache')
    assert sw.tree_edits(new, env) == []

    code, out = run_window(fake, capsys, '--rollback')

    assert code == 0, out
    assert git(fake.checkout, 'status', '--porcelain', '--untracked-files=all', env=env) == ''
    assert_original(fake, before)


def test_reset_over_edits_only_with_accept_loss_and_typed_word(fake, monkeypatch, capsys):
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, 'F3', 'before')
    window_killed(fake)
    edited = fake.roots.new_checkout / 'README.md'
    edited.write_bytes(b'edited by hand\n')

    code, out = run_window(fake, capsys, '--rollback')
    assert code == 1 and 'README.md' in out and '--accept-loss' in out, out
    monkeypatch.setattr(sw, 'ASK', lambda prompt: 'no')
    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')
    assert code == 1 and edited.read_bytes() == b'edited by hand\n', out
    monkeypatch.setattr(sw, 'ASK', lambda prompt: sw.LOSS_WORD)

    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')

    assert code == 0 and 'README.md' in out, out
    assert_original(fake, before)


def test_f3_killed_after_switch_rerun_then_abort_restores_first_values(fake, monkeypatch, capsys):
    folder = remotes(fake, 'CIDE.git', 'Sinter.git')
    old_url = str(folder / 'CIDE.git')
    git(fake.checkout, 'remote', 'set-url', 'origin', old_url, env=fake.env)
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, 'F3', 'after')
    window_killed(fake)
    assert git(fake.roots.new_checkout, 'config', 'remote.origin.url', env=fake.env) == str(folder / 'Sinter.git')
    fail_at(fake, 'plan 1')

    code, out = run_window(fake, capsys)

    assert code == 1 and 'Stopped at F4' in out, out
    assert record_of(fake)['data']['F3']['origin'] == old_url
    assert_original(fake, before)


def test_rerun_with_open_undo_runs_m1_then_resumes(fake, monkeypatch, capsys):
    at_f1_done(fake)
    before = state(fake)
    fail_at(fake, 'install_ag 1')
    kill_at(monkeypatch, 'U:migrate_rollback', 'before')
    killed(fake)
    marks = record_of(fake)['marks']
    fresh_log(fake, capsys)
    monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: [_proc('claude.exe')])

    code, out = run_window(fake, capsys)

    assert code == 1 and 'Refused' in out and stub_log(fake) == [] and record_of(fake)['marks'] == marks, out
    monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: [])

    code, out = run_window(fake, capsys)

    assert code == 1 and 'Undone' in out, out
    assert logged_keys(fake)[:2] == ['rollback_accept', 'old_plan']
    assert_original(fake, before)


@pytest.mark.parametrize('case', ['f8', 'f6'])
def test_rerun_forward_after_f5_with_tracked_edit_lists_and_goes_on(case, fake, monkeypatch, capsys):
    at_f1_done(fake)
    kill_at(monkeypatch, 'F6' if case == 'f6' else 'F8', 'before')
    window_killed(fake)
    edited = fake.roots.new_checkout / 'README.md'
    edited.write_bytes(b'edited by hand\n')
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys)

    record = record_of(fake)
    assert 'README.md' in out and edited.read_bytes() == b'edited by hand\n', out
    if case != 'f8':
        assert code == 1 and stub_log(fake) == [] and 'rerun_tree_edits' not in record['data'], out
        return
    assert code == 0 and record['data']['rerun_tree_edits'] == ['README.md'] and 'after' in record['marks']['F9']
    new = fake.roots.new_checkout
    assert git(new, 'rev-parse', 'HEAD', env=fake.env) == git(new, 'rev-parse', sw.BRANCH, env=fake.env)


def test_nothing_to_undo_counts_done(fake, capsys):
    at_f1_done(fake)
    before = state(fake)
    fail_at(fake, 'apply 1', 'rollback_accept 0 nothing to undo')

    code, out = run_window(fake, capsys)

    assert code == 1 and 'nothing to undo' in out and 'Undone' in out, out
    assert_original(fake, before)
    assert git(fake.checkout, 'rev-parse', 'HEAD', env=fake.env) == git(fake.checkout, 'rev-parse', sw.TAG,
                                                                        env=fake.env)


@pytest.mark.parametrize('listed', [True, False])
def test_rollback_after_f9_lists_then_one_yes(listed, fake, monkeypatch, capsys):
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    assert run_window(fake, capsys)[0] == 0
    moves = record_of(fake)['data']['F8']['moves']
    if listed:
        listing(fake, 'rollback_check', FOREIGN)
    prompts: list[str] = []

    def ask(prompt: str) -> str:  # nothing reversed yet: F8's moves and the folder as F9 left them
        assert not prompts and fake.roots.new_checkout.is_dir(), prompt
        assert all(Path(new).is_dir() and not Path(old).exists() for old, new in moves), prompt
        prompts.append(prompt)
        return 'yes'

    monkeypatch.setattr(sw, 'ASK', ask)
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, '--rollback')

    assert code == 0 and len(prompts) == int(listed), out
    assert logged_keys(fake)[:2] == ['rollback_check', 'rollback_accept']
    assert (FOREIGN in out) == listed
    assert_original(fake, before)


def test_rollback_after_f9_restores_original_with_f8(fake, capsys):
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    assert run_window(fake, capsys)[0] == 0
    moves = record_of(fake)['data']['F8']['moves']
    assert len(moves) == 2 and all(Path(new).is_dir() and not Path(old).exists() for old, new in moves)
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, '--rollback')

    assert code == 0, out
    assert logged_keys(fake) == ['rollback_check', 'rollback_accept', 'old_plan', 'old_apply_remove']
    assert_original(fake, before)


def test_rollback_after_f9_interrupted_resumes(fake, monkeypatch, capsys):
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    assert run_window(fake, capsys)[0] == 0
    kill_at(monkeypatch, 'U:git_back', 'before')
    killed(fake, '--rollback')
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, '--rollback')

    assert code == 0, out
    assert logged_keys(fake) == ['old_plan', 'old_apply_remove']  # listing, F8's moves and migrate: done, not again
    assert_original(fake, before)


# -- review W2 fixes ---------------------------------------------------------------------------------------------------


def test_refused_resume_of_a_begun_migrate_rollback_keeps_the_undo(fake, monkeypatch, capsys):
    """I2 (W4-a): migrate's rollback began (killed after its act); a refusal on the resume keeps the undo open and
    prints no forward commands (never forward over a half-undone migrate)."""
    at_f1_done(fake)
    before = state(fake)
    fail_at(fake, 'install_ag 1')
    kill_at(monkeypatch, 'U:migrate_rollback', 'after')
    killed(fake)
    fail_at(fake, f'rollback_accept 1 {FOREIGN}')
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys)

    record = record_of(fake)
    assert code == 1 and FOREIGN in out and 'undo stays open' in out and 'by hand' not in out, out
    assert 'undo' in record['data'] and logged_keys(fake) == ['rollback_accept']
    fail_at(fake)
    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')
    assert code == 0 and 'Undone' in out, out
    assert_original(fake, before)


@pytest.mark.parametrize('when', ['after_f9', 'at_f6'])
def test_declined_accept_loss_rollback_reverses_nothing(when, fake, monkeypatch, capsys):
    """I3, I-10: `rollback_accept` refused after F8's moves went back: they go forward again, the undo goes; the
    by-hand forward lines for the steps not done (none after F9: complete), then the rollback line."""
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    if when == 'after_f9':
        assert run_window(fake, capsys)[0] == 0
    else:
        kill_at(monkeypatch, 'F6', 'after')
        window_killed(fake)
    fail_at(fake, 'rollback_accept 1')
    capsys.readouterr()

    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')

    record = record_of(fake)
    assert code == 1 and 'Refused' in out, out
    assert 'undo' not in record['data'] and undo_marks(record) == []
    lines = out.splitlines()
    last = lines.index(next(line for line in lines if line.startswith('Or roll back later: ')))
    assert '--rollback' in lines[last] and '--accept-loss' not in lines[last]
    fail_at(fake)
    if when == 'after_f9':
        assert lines[last - 1] == 'Nothing undone. The window is complete.'
        assert all(Path(new).is_dir() and not Path(old).exists() for old, new in record['data']['F8']['moves'])
        code, out = run_window(fake, capsys, '--rollback', '--accept-loss')
        assert code == 0, out
        assert_original(fake, before)
    else:  # install_ag: no Antigravity record here; `end` without --accept-loss (W4-b)
        commands = [line.split('python ', 1)[1].split()[:2] for line in lines[:last] if line.startswith('  python ')]
        assert commands == [['sinter.py', 'install'], ['sinter.py', 'migrate'],
                            ['skills/sessions/skill/sessions.py', 'rename-project'], ['sinter.py', 'migrate']], out
        assert by_hand_line('sinter.py', 'migrate', '--stamp', STAMP, '--end') in lines[:last]
        assert 'install --harness' not in out


def test_folder_back_with_both_folders_stops(fake, monkeypatch, capsys):
    """m1: the old folder exists again beside the moved one: the undo stops, never claims the checkout is back."""
    at_f1_done(fake)
    kill_at(monkeypatch, 'F3', 'before')
    window_killed(fake)
    fake.checkout.mkdir()

    code, out = run_window(fake, capsys, '--rollback')

    assert code == 1 and 'both exist' in out and 'Undone' not in out, out
    assert not record_of(fake)['data']['undo']['finished'] and fake.roots.new_checkout.is_dir()


def test_os_error_in_f8_never_aborts(fake, monkeypatch, capsys):
    """m2: F8 is never an abort: an OSError there stops with F2-F7 kept."""
    at_f1_done(fake)

    def broken(*args):
        raise PermissionError(13, 'held', 'projects')

    monkeypatch.setattr(sw, 'f8_moves', broken)

    code, out = run_window(fake, capsys)

    record = record_of(fake)
    assert code == 1 and 'Stopped at F8' in out and 'F2-F7 stay done' in out, out
    assert 'undo' not in record['data'] and 'after' in record['marks']['F7'] and fake.roots.new_checkout.is_dir()
    assert not [key for key in logged_keys(fake) if key.startswith('rollback')]


def test_rerun_of_a_done_window_prints_the_closing_text_again(fake, capsys):
    """m3: the closing text (rename lines, push order, by-hand list) is never lost with the terminal."""
    at_f1_done(fake)
    assert run_window(fake, capsys)[0] == 0
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys)

    assert code == 0 and stub_log(fake) == [] and 'F9 done' in out, out
    assert '/rename sinter coordinator' in out and 'Memory' in out.split(f9_first_line())[1]


def test_f8_moves_take_the_tests_dir_env(fake, tmp_path):
    """m5: the test-record base as testing.py record_base reads it: its env var first."""
    base = tmp_path / 'records'

    moves = sw.f8_moves(fake.roots, 'n', {**fake.env, sw.TESTS_DIR_ENV: str(base)})

    assert moves == [[str(base / sw.record_key(fake.checkout)), str(base / sw.record_key(fake.roots.new_checkout))]]
    assert sw.f8_moves(fake.roots, 'n', fake.env)[0][0].startswith(str(fake.claude / 'sinter' / 'tests'))


def _held_forward(fake, monkeypatch, failure: BaseException, after: bool) -> None:
    """MOVE of F8's last recorded move forward (old -> new, `_drop_undo` only) raises `failure`: before the move, or
    once it is made (`after`)."""
    old, new = record_of(fake)['data']['F8']['moves'][-1]
    real = sw.MOVE

    def move(source, target):
        if [str(source), str(target)] == [old, new]:
            monkeypatch.setattr(sw, 'MOVE', real)
            if after:
                real(source, target)
            raise failure
        return real(source, target)

    monkeypatch.setattr(sw, 'MOVE', move)


@pytest.mark.parametrize('failure', ['killed', 'held'])
def test_refused_undo_saves_f8_marks_before_moving_forward(failure, fake, monkeypatch, capsys):
    """W2-r1: a kill once F8's moves went forward again leaves no f8_back mark over them; W2-r2: a held folder (the
    OSError branch of `_refuse`) keeps the undo open, its f8_back and migrate steps to redo. Both then finish."""
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    assert run_window(fake, capsys)[0] == 0
    fail_at(fake, 'rollback_accept 1')  # the one refusal after f8_back: the typed yes comes before it
    if failure == 'killed':
        _held_forward(fake, monkeypatch, Killed('after the last forward move'), after=True)
        killed(fake, '--rollback', '--accept-loss')
    else:
        _held_forward(fake, monkeypatch, PermissionError(13, 'in use by another process'), after=False)
        code, out = run_window(fake, capsys, '--rollback', '--accept-loss')
        assert code == 1 and "F8's moves cannot go forward again" in out and 'Free them' in out, out

    record = record_of(fake)
    assert 'undo' in record['data'], record
    assert not {'U:f8_back', 'U:migrate_rollback'} & set(record['marks']), record['marks']
    fail_at(fake)
    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')
    assert code == 0 and 'Undone' in out, out
    assert_original(fake, before)


# -- W3: --check and --rehearse DIR ------------------------------------------------------------------------------------

ABSENT = object()


def rehearsal(fake, tmp_path: Path, **fields) -> Path:
    """DIR = tmp_path (every fake root lies under it); the old record names root and projects folder under DIR
    (`ABSENT` drops a field); git's global file pins autocrlf (a rehearsal's children read HOME's file and the
    system one: GIT_CONFIG_* dropped)."""
    projects = str(tmp_path / 'projects')
    record = {'machine': MACHINE, 'root': projects, 'projects_folder': projects, **fields}
    (fake.claude / 'cide' / 'installed.json').write_text(
        json.dumps({key: value for key, value in record.items() if value is not ABSENT}), encoding='utf-8')
    (fake.home / '.gitconfig').write_text('[core]\n\tautocrlf = false\n', encoding='utf-8')
    return tmp_path


def check_sections(out: str) -> dict[str, list[str]]:
    """`--check` output: the listed lines under each heading (`To fix:`, `Running ...:`)."""
    sections: dict[str, list[str]] = {}
    heading = ''
    for line in out.splitlines():
        if line.startswith('  - '):
            sections.setdefault(heading, []).append(line[4:])
        else:
            heading = line.split(' ')[0].rstrip(':')
    return sections


def run_check(fake, capsys, *extra: str, env: dict | None = None) -> tuple[int, str]:
    code = sw.main(['--check', '--checkout', str(fake.checkout), *extra], env or fake.env)
    return code, capsys.readouterr().out


def no_window(fake) -> bool:
    return not (fake.claude / 'sinter-migration').exists() and stub_log(fake) == []


def test_check_lists_f1_blockers_writes_nothing(fake, monkeypatch, capsys):
    _break_held(fake, monkeypatch)
    _break_dirty(fake, monkeypatch)
    before = _listing(fake.checkout.parent, fake.home, fake.remote)

    code, out = run_check(fake, capsys)

    assert code == 1, out
    assert check_sections(out) == {'To': [blocker.text for blocker in sw.preconditions(fake.roots, fake.env)]}
    assert len(check_sections(out)['To']) == 2 and 'Nothing changed' in out
    assert _listing(fake.checkout.parent, fake.home, fake.remote) == before and no_window(fake)


def test_check_prints_process_blockers_apart(fake, monkeypatch, capsys):
    _break_procs('claude.exe')(fake, monkeypatch)
    _break_dirty(fake, monkeypatch)

    code, out = run_check(fake, capsys)

    sections = check_sections(out)
    assert code == 1, out
    assert [text.split(':')[0] for text in sections['To']] == ['the tree is not clean']
    assert sections['Running'] == [f'Claude Code is running: pid {OTHER_PID} (claude.exe)']
    assert out.index('To fix:') < out.index('Running')


@pytest.mark.parametrize('running', [True, False])
def test_check_exit_zero_with_process_blockers_only(running, fake, monkeypatch, capsys):
    if running:
        _break_procs('Code.exe')(fake, monkeypatch)

    code, out = run_check(fake, capsys)

    assert code == 0, out
    assert check_sections(out) == ({'Running': [f'VS Code is running: pid {OTHER_PID} (Code.exe)']} if running else {})
    assert no_window(fake)


@pytest.mark.parametrize('entry', ['first_run', 'stamp_run', 'check'])
def test_rehearse_refuses_root_outside_dir(entry, fake, tmp_path, monkeypatch, capsys):
    rehearsal(fake, tmp_path)
    folder = tmp_path / 'Dev'  # holds the checkout, not the home, config dir or local folder
    flags = ['--rehearse', str(folder)]
    if entry == 'first_run':
        code = sw.main(['--checkout', str(fake.checkout), *flags], fake.env)
        out = capsys.readouterr().out
    elif entry == 'stamp_run':
        code, out = run_window(fake, capsys, *flags)
        shutil.rmtree(fake.claude / 'sinter-migration')  # the test's own copy: the window wrote nothing there
    else:
        code, out = run_check(fake, capsys, *flags)

    assert code == 1 and 'Refused' in out, out
    assert f'the home {fake.home} is outside' in out and f'the config dir {fake.claude} is outside' in out
    assert 'the checkout' not in out and no_window(fake)


@pytest.mark.parametrize('key', ['projects_folder', 'root'])
def test_rehearse_refuses_record_root_outside_dir(key, fake, tmp_path, capsys):
    elsewhere = tmp_path.parent / f'{tmp_path.name}-projects'
    folder = rehearsal(fake, tmp_path, **{key: str(elsewhere)})

    code, out = run_window(fake, capsys, '--rehearse', str(folder))

    listed = [line for line in out.splitlines() if line.startswith('  - ')]
    assert code == 1 and listed == [f'  - rehearsal: {fake.claude / "cide" / "installed.json"} {key} {elsewhere} is '
                                    f'outside {folder}'], out
    assert stub_log(fake) == [] and 'F2' not in record_of(fake)['marks']


def test_rehearse_refuses_without_old_record(fake, tmp_path, capsys):
    folder = rehearsal(fake, tmp_path)
    (fake.claude / 'cide' / 'installed.json').unlink()

    code, out = run_window(fake, capsys, '--rehearse', str(folder))

    assert code == 1 and 'rehearsal: no readable old install record' in out, out
    assert stub_log(fake) == [] and 'F2' not in record_of(fake)['marks']


@pytest.mark.parametrize('key', ['projects_folder', 'root'])
@pytest.mark.parametrize('value', [ABSENT, ''])
def test_rehearse_refuses_record_without_projects_folder(value, key, fake, tmp_path, capsys):
    """R3 M-1: no fall back to the default projects folder: refused at F1; a missing `root` likewise (W3 fix m3)."""
    folder = rehearsal(fake, tmp_path, **{key: value})

    code, out = run_window(fake, capsys, '--rehearse', str(folder))

    listed = [line for line in out.splitlines() if line.startswith('  - ')]
    assert code == 1 and listed == [f'  - rehearsal: {fake.claude / "cide" / "installed.json"} names no '
                                    f'{key}'], out
    assert stub_log(fake) == [] and 'F2' not in record_of(fake)['marks']


@pytest.mark.parametrize('entry', ['first_run', 'check'])
def test_rehearse_refuses_dir_drive_root(entry, fake, tmp_path, capsys):
    rehearsal(fake, tmp_path)
    flags = ['--checkout', str(fake.checkout), '--rehearse', tmp_path.anchor]

    code = sw.main([*(['--check'] if entry == 'check' else []), *flags], fake.env)

    out = capsys.readouterr().out
    assert code == 1 and 'is a drive or filesystem root' in out and 'problem' not in out, out
    assert no_window(fake)


@pytest.mark.parametrize('real', ['home', 'config dir', 'projects root cide', 'projects root sinter'])
def test_rehearse_refuses_dir_ancestor_of_real_roots(real, fake, tmp_path, monkeypatch, capsys):
    """R3 M-2: DIR never holds (nor is) the account's real home, config dir or projects root."""
    real_home = tmp_path / 'account'
    monkeypatch.setattr(sw, 'REAL_HOME', lambda: real_home)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: real_home))
    folder = {'home': tmp_path, 'config dir': real_home / '.claude'}.get(real, tmp_path / 'scratch')
    if real.startswith('projects root'):
        state = real.split()[-1]
        record = real_home / '.claude' / state / 'installed.json'
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({'projects_folder': str(folder / 'projects')}), encoding='utf-8')

    code = sw.main(['--checkout', str(fake.checkout), '--rehearse', str(folder)], fake.env)

    out = capsys.readouterr().out
    assert code == 1 and f'holds the real {real.removesuffix(" cide").removesuffix(" sinter")}' in out, out
    assert no_window(fake)


@pytest.mark.parametrize('form', ['case', 'dotdot'])
def test_rehearse_dir_ancestor_refused_in_another_spelling(form, tmp_path, monkeypatch):
    """W3 fix m6: DIR in another case, or through `..`, naming the real home's ancestor: refused all the same."""
    real_home = tmp_path / 'account'
    (tmp_path / 'scratch').mkdir()
    monkeypatch.setattr(sw, 'REAL_HOME', lambda: real_home)
    if form == 'case' and sys.platform != 'win32':
        pytest.skip('case-insensitive paths: Windows only')
    folder = Path(str(tmp_path).swapcase()) if form == 'case' else tmp_path / 'scratch' / '..'

    refused = sw.dir_refusals(folder)

    assert [text.split(' holds the real ')[1].split(' ')[0] for text in refused] == ['home', 'config'], refused


def rehearsed_argvs(fake, folder: Path) -> list[tuple[str, bool]]:
    """Each logged argv as (key, carries `--rehearse DIR`); the key from the real-run form."""
    found = []
    for argv in stub_log(fake):
        carried = argv[-2:] == ['--rehearse', str(folder)]
        found.append((argv[:-2] if carried else argv, carried))
    values = {'stamp': STAMP, 'old': str(fake.checkout), 'new': str(fake.roots.new_checkout), 'machine': MACHINE,
              'rehearse': None}
    table = {tuple(sw.fill(template, values)): key
             for key, template in {**sw.BRANCH_COMMANDS, **sw.OLD_COMMANDS}.items()}
    table[(*sw.fill(sw.BRANCH_COMMANDS['rename_project'], values), '--history')] = 'rename_project'
    return [(table.get(tuple(argv), f'unknown {argv}'), carried) for argv, carried in found]


@pytest.mark.parametrize('ending', ['rollback_after_f9', 'abort_at_f6'])
def test_rehearse_fills_every_migrate_command(ending, fake, tmp_path, monkeypatch, capsys):
    folder = rehearsal(fake, tmp_path)
    with_history(fake)
    before = state(fake)
    if ending == 'rollback_after_f9':  # F1 in a rehearsal too
        monkeypatch.setattr(sw, 'ASK', lambda prompt: 'y')
        assert run_window(fake, capsys, '--rehearse', str(folder))[0] == 0
        code, out = run_window(fake, capsys, '--rehearse', str(folder), '--rollback')
        assert code == 0, out
    else:
        at_f1_done(fake, rehearse=folder)
        fail_at(fake, 'install_ag 1')
        code, out = run_window(fake, capsys, '--rehearse', str(folder))
        assert code == 1 and 'Undone' in out, out

    logged = rehearsed_argvs(fake, folder)
    migrate = {key for key, template in sw.BRANCH_COMMANDS.items() if template[1] == 'migrate'}
    assert not [key for key, _ in logged if key.startswith('unknown')], logged
    assert all(carried == (key in migrate) for key, carried in logged), logged
    expected = {'rollback_after_f9': {'plan', 'apply', 'verify', 'end_check', 'end', 'rollback_check',
                                      'rollback_accept'},
                'abort_at_f6': {'plan', 'apply', 'rollback_accept'}}[ending]
    assert {key for key, _ in logged if key in migrate} == expected
    assert {'install', 'old_plan'} <= {key for key, _ in logged}
    assert_original(fake, before)


def test_rehearse_recorded_and_printed_lines_carry_it(fake, tmp_path, monkeypatch, capsys):
    folder = rehearsal(fake, tmp_path)
    spawned = []
    monkeypatch.setattr(sw, 'SPAWN', lambda args, cwd, env: spawned.append((args, env)) or 0)

    assert sw.main(['--checkout', str(fake.checkout), '--rehearse', str(folder)], fake.env) == 0

    out = capsys.readouterr().out
    (args, env), = spawned
    assert args[-2:] == ['--rehearse', str(folder)] and env['CLAUDE_CONFIG_DIR'] == str(fake.claude)
    assert record_of(fake)['rehearse'] == str(folder)
    assert f'--rehearse "{folder}" [--rollback]' in out, out
    _break_dirty(fake, monkeypatch)  # the copy's F1 refuses: its rerun line carries DIR
    code, out = run_window(fake, capsys, '--rehearse', str(folder))
    assert code == 1 and out.rstrip().endswith(f'--rehearse "{folder}"'), out
    code, out = run_window(fake, capsys)  # the same window without --rehearse: refused, the line names it
    assert code == 1 and f'with --rehearse {folder}' in out and out.rstrip().endswith(f'--rehearse "{folder}"'), out
    assert 'F2' not in record_of(fake)['marks'] and stub_log(fake) == []


def test_rehearse_stops_when_plan_names_path_outside_dir(fake, tmp_path, capsys):
    folder = rehearsal(fake, tmp_path)
    at_f1_done(fake, rehearse=folder)
    before = state(fake)
    outside = Path(tmp_path.anchor) / 'elsewhere' / '.claude' / 'settings.json'
    inside = folder / 'home' / 'with space' / 'x.json'
    plan = f'  write {inside}\n  write "{outside}"\n  stamp {folder}\n'
    (fake.stub / 'plan.txt').write_text(plan, encoding='utf-8')

    code, out = run_window(fake, capsys, '--rehearse', str(folder))

    assert sw.plan_outside(plan, folder) == [str(outside)]
    assert code == 1 and f'Stopped at F4: the migrate plan names paths outside {folder}: {outside}' in out, out
    assert [key for key, _ in rehearsed_argvs(fake, folder)] == ['plan']
    assert 'after' not in record_of(fake)['marks']['F4']
    assert_original(fake, before)


def test_rehearse_quiet_check_scoped_to_dir(fake, tmp_path, monkeypatch, capsys):
    folder = rehearsal(fake, tmp_path)
    inside = _proc('claude.exe', 'claude', pid=OTHER_PID, cwd=str(folder / 'Dev'))
    elsewhere = _proc('claude.exe', 'claude --resume', pid=OTHER_PID + 1, cwd=str(tmp_path.parent))
    monkeypatch.setattr(sw, 'LIST_PROCESSES', lambda: [inside, elsewhere])

    rehearsed = check_sections(run_check(fake, capsys, '--rehearse', str(folder))[1])
    real = check_sections(run_check(fake, capsys)[1])

    assert rehearsed['Running'] == [f'Claude Code is running: pid {OTHER_PID} (claude.exe)']
    assert len(real['Running']) == 2


def logged_envs(fake) -> list[dict[str, str]]:
    path = fake.stub / 'env.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


ROOT_NAMES = ('CLAUDE_CONFIG_DIR', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA')


def test_rehearse_children_env_under_dir(fake, tmp_path, capsys):
    folder = rehearsal(fake, tmp_path)
    at_f1_done(fake, rehearse=folder)
    (fake.stub / 'log_env').write_text('', encoding='utf-8')

    code, out = run_window(fake, capsys, '--rehearse', str(folder))

    envs = logged_envs(fake)
    assert code == 0 and len(envs) == len(stub_log(fake)) == 8, out  # F4-F9: plan .. end_check, end
    for env in envs:
        upper = {name.upper(): value for name, value in env.items()}
        assert all(sw._within(upper[name], folder) for name in ROOT_NAMES), env
        assert upper['CLAUDE_CONFIG_DIR'] == str(fake.claude) and upper['USERPROFILE'] == str(fake.home)


def test_rehearse_children_env_drops_inherited_cide_and_claude_vars(fake, tmp_path, monkeypatch, capsys):
    """R3 M-3: only REHEARSE_CHILD_ENV_KEEP names and the five roots reach a child."""
    folder = rehearsal(fake, tmp_path)
    at_f1_done(fake, rehearse=folder)
    (fake.stub / 'log_env').write_text('', encoding='utf-8')
    fail_at(fake, 'plan 1')  # one child is enough: F4 stops, the undo runs git only
    inherited = {'CIDE_ACCOUNTS': 'a,b', 'CIDE_TESTS_DIR': str(folder / 'records'), 'CLAUDE_CODE_SESSION_ID': 's1',
                 'CLAUDE_PID': '4242'}
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path.parent / f'{tmp_path.name}-real' / '.claude'))
    fake.env = {**fake.env, **inherited}

    code, out = run_window(fake, capsys, '--rehearse', str(folder))

    (env,) = logged_envs(fake)
    upper = {name.upper(): value for name, value in env.items()}
    assert code == 1 and 'Stopped at F4' in out, out
    assert not set(upper) & set(inherited) and upper['CLAUDE_CONFIG_DIR'] == str(fake.claude)
    assert set(upper) <= {name.upper() for name in (*sw.REHEARSE_CHILD_ENV_KEEP, *ROOT_NAMES)}, sorted(upper)
    assert 'PATH' in upper and STUB_ENV not in upper


def test_rehearse_editor_list_gets_the_child_env(fake, tmp_path, monkeypatch, capsys):
    """W3 fix I1: `code --list-extensions` (the undo's old installer step) runs with the rehearsal env, never the
    parent's: no inherited CIDE_*/CLAUDE_* name reaches it."""
    folder = rehearsal(fake, tmp_path)
    at_f1_done(fake, rehearse=folder)
    fail_at(fake, 'install_ag 1')
    seen: list = []
    monkeypatch.setattr(sw, 'RUN_EDITOR', _editor(fake.stub, seen))
    fake.env = {**fake.env, 'CIDE_ACCOUNTS': 'a,b', 'CLAUDE_PID': '4242'}

    code, out = run_window(fake, capsys, '--rehearse', str(folder))

    assert code == 1 and 'Undone' in out, out
    (env,) = seen
    upper = {name.upper(): value for name, value in (env or {}).items()}
    assert upper and set(upper) <= {name.upper() for name in (*sw.REHEARSE_CHILD_ENV_KEEP, *ROOT_NAMES)}, upper
    assert upper['CLAUDE_CONFIG_DIR'] == str(fake.claude)


def test_run_editor_finds_code_on_the_given_path_only(tmp_path, monkeypatch):
    """W3 fix I1: `code` looked up on the given env's PATH and run with that env."""
    ran = []
    monkeypatch.setattr(sw, 'RUN', lambda args, env=None: ran.append((args, env)) or
                        subprocess.CompletedProcess(args, 0, '', ''))
    (tmp_path / 'empty').mkdir()
    assert sw._run_editor('--list-extensions', env={'PATH': str(tmp_path / 'empty')}).returncode == 127
    assert ran == []
    (tmp_path / 'tools').mkdir()
    exe = tmp_path / 'tools' / ('code.exe' if sys.platform == 'win32' else 'code')
    exe.write_text('', encoding='utf-8')
    exe.chmod(0o755)
    env = {'PATH': str(tmp_path / 'tools')}

    sw._run_editor('--list-extensions', env=env)

    (args, given), = ran
    assert Path(args[0]) == exe and args[1:] == ['--list-extensions'] and given is env


def test_run_editor_env_without_path_finds_nothing(tmp_path, monkeypatch):
    """W3-r1: a given env lacking PATH never falls back to this process's PATH (which holds a `code` here)."""
    (tmp_path / 'tools').mkdir()
    exe = tmp_path / 'tools' / ('code.exe' if sys.platform == 'win32' else 'code')
    exe.write_text('', encoding='utf-8')
    exe.chmod(0o755)
    monkeypatch.setenv('PATH', str(tmp_path / 'tools'))
    monkeypatch.setattr(sw, 'RUN', lambda args, env=None: pytest.fail(f'ran {args}'))

    assert sw._run_editor('--list-extensions', env={'SystemRoot': 'x'}).returncode == 127


def test_parse_listed_ignores_rehearsal_and_other_lines(tmp_path):
    """I-9: the LISTED line and its n path lines; REHEARSAL_LINE, stray and trailing lines ignored."""
    first, second = str(tmp_path / 'a.txt'), str(tmp_path / 'b b.txt')
    text = f'REHEARSAL: every root under {tmp_path}\nstub: a stray line\nLISTED 2\n  - {first}\n  - {second}\nmore\n'

    assert sw.parse_listed(text) == [first, second]
    assert sw.parse_listed('LISTED 0\n') == []
    for broken in ('no listing here\n', f'LISTED 2\n  - {first}\n', f'LISTED 1\nstray\n  - {first}\n'):
        with pytest.raises(sw.StepFailed):
            sw.parse_listed(broken)


def test_copy_estimate_skips_bulk_and_notice(fake):
    """S F1, M4.2: the state folders' copy minus bulk (tests, Pi work, model files) and notice/, plus plugins."""
    claude, local = fake.claude, fake.roots.local
    kept = {claude / 'cide' / 'kept.json': 100, fake.home / '.gemini' / 'cide' / 'record.json': 30,
            local / 'cide' / 'pi' / 'runs.json': 5, claude / 'plugins' / 'installed_plugins.json': 7}
    skipped = {claude / 'cide' / 'notice' / 'cidelib.py': 2000, local / 'cide' / 'pi' / 'work' / 'clone.bin': 4000,
               local / 'cide' / 'llama' / 'model.gguf': 8000, claude / 'cide' / 'tests' / 'slug' / 'big.jsonl': 1000}
    for path, size in {**kept, **skipped}.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'x' * size)

    found = sw.copy_estimate(fake.roots, fake.env)

    assert found == sum(kept.values()) + (claude / 'cide' / 'installed.json').stat().st_size


def test_rehearse_refuses_checkout_equal_to_dir(tmp_path):
    """W3 fix m1: the new checkout (a sibling of the checkout) is a root too: DIR = checkout leaves it outside."""
    folder = tmp_path / 'scratch'
    home = folder / 'home'
    env = {'USERPROFILE': str(home), 'HOME': str(home), 'LOCALAPPDATA': str(folder / 'local')}
    roots = sw.Roots.from_env(env, folder)

    assert sw.roots_outside(roots, folder) == [f'the new checkout {roots.new_checkout} is outside {folder}']


PATH_CASES = {'win32': ([r'C:\x\y', r'"C:\a b"', r'\\srv\share\f', r'stamp:C:\x'],
                        [r'C:\x\y', r'C:\a', r'\\srv\share\f', r'C:\x']),
              'posix': (['/home/x', '"/a b"', 'key:/home/x'], ['/home/x', '/a', '/home/x'])}


@pytest.mark.parametrize('system', ['win32', 'posix'])
def test_plan_path_patterns_both_systems(system, tmp_path):
    """W3 fix m2: each system's pattern catches its absolute paths, colon-glued ones too (fail closed); never a
    fraction, a relative folder or a URL."""
    pattern = sw.re.compile(sw.ABSOLUTE_PATHS[system])
    caught, tokens = PATH_CASES[system]

    assert [sw.plan_outside(f'  write {text}\n', tmp_path, pattern) for text in caught] == [[token] for token in tokens]
    assert sw.plan_outside('  ratio 3/4 under tests/ from https://example.org/a\n', tmp_path, pattern) == []


def test_plan_path_with_parent_segment_is_outside(tmp_path):
    """W3 fix m2: a path under DIR holding a `..` segment may climb out of it: listed."""
    climbing, plain = tmp_path / 'x' / '..' / '..' / 'y', tmp_path / 'a..b' / 'x'

    assert sw.plan_outside(f'  write {climbing}\n  write {plain}\n', tmp_path) == [str(climbing)]


def test_folded_strips_the_long_path_prefix():
    """W3 fix m4: `\\\\?\\C:\\...` and `\\\\?\\UNC\\server\\share` compare as the plain forms."""
    assert sw._folded('\\\\?\\C:\\Dev\\X') == sw._folded('//?/c:/dev/x') == sw._folded('c:/dev/x')
    assert sw._under(r'\\?\UNC\srv\share\a', r'\\srv\share') and not sw._under(r'\\?\UNC\srv\share', r'C:\srv')


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows known-folder call')
def test_real_home_frees_the_folder_text_on_failure(monkeypatch):
    """W3 fix m5: SHGetKnownFolderPath's text is freed whether or not the call succeeds."""
    import ctypes
    freed = []
    shell = SimpleNamespace(SHGetKnownFolderPath=lambda *args: 1)
    monkeypatch.setattr(ctypes, 'windll', SimpleNamespace(shell32=shell, ole32=SimpleNamespace(
        CoTaskMemFree=freed.append)))

    assert sw._real_home() == Path.home() and len(freed) == 1


# -- W4c: copy-not-move tests (brief W4 Step 1) ------------------------------------------------------------------------

FIX_FORWARD_LINE = ('After that: fix forward. The old cide folders stay as a by-hand backup until `sinter.py migrate '
                    '--clean` removes them.')


def antigravity_record(fake) -> None:
    """The old installer record lists Antigravity (I-4): its record file under the old state folder."""
    path = fake.home / '.gemini' / 'cide' / 'installed.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{}', encoding='utf-8')


def refs(checkout: Path, env) -> tuple[str, str]:
    """Every ref and where HEAD points: what a reset would move."""
    return (git(checkout, 'for-each-ref', '--format=%(refname) %(objectname)', env=env),
            git(checkout, 'symbolic-ref', '-q', 'HEAD', env=env))


def by_hand_line(*argv: str) -> str:
    return '  python ' + subprocess.list2cmdline(argv)


def test_commands_hold_no_in_run_or_restamp():
    commands = {**sw.BRANCH_COMMANDS, **sw.OLD_COMMANDS}

    assert not [key for key, template in commands.items() if {'--in-run', '--restamp'} & set(template)]
    assert not {'rollback_in_run', 'rollback_in_run_check', 'restamp'} & set(commands)
    assert sw.BRANCH_COMMANDS['end'] == ('sinter.py', 'migrate', '--stamp', '{stamp}', '--end', '--accept-loss',
                                         '{rehearse}')
    assert sw.BRANCH_COMMANDS['end_check'] == ('sinter.py', 'migrate', '--stamp', '{stamp}', '--end', '--check',
                                               '{rehearse}')


def test_f9_runs_end_and_prints_fix_forward_line(fake, capsys):
    at_f1_done(fake)

    code, out = run_window(fake, capsys)

    assert code == 0, out
    migrate = [argv for argv in stub_log(fake) if argv[1] == 'migrate']
    assert migrate[-2:] == [['sinter.py', 'migrate', '--stamp', STAMP, '--end', '--check'],
                            ['sinter.py', 'migrate', '--stamp', STAMP, '--end', '--accept-loss']]
    lines = out.splitlines()
    first = lines.index(f9_first_line())
    assert lines[first].startswith('Rollback ends at the first Claude Code, VS Code or Antigravity window opened')
    assert lines[first + 1] == ('Roll back (before opening any of them): '
                                + sw._rerun_line(fake.roots, STAMP, '--rollback'))
    assert lines[first + 2] == FIX_FORWARD_LINE


def test_f3_after_mark_records_merged_head(fake, monkeypatch):
    at_f1_done(fake)
    kill_at(monkeypatch, 'F4', 'before')
    window_killed(fake)

    merged = record_of(fake)['data']['F3']['merged']

    new = fake.roots.new_checkout  # the old folder is gone: F2 moved it
    assert merged == git(new, 'rev-parse', sw.BRANCH, env=fake.env) == git(new, 'rev-parse', 'main', env=fake.env)


@pytest.mark.parametrize('step', ['F5', 'F6', 'F7'])
def test_first_run_abort_passes_accept_loss(step, fake, capsys):
    """S: a first run's own abort runs `--accept-loss`: no listing (it would list this run's own writes), no yes."""
    at_f1_done(fake)
    before = state(fake)
    fail_at(fake, {'F5': 'apply 1', 'F6': 'install 1', 'F7': 'verify 1'}[step])
    listing(fake, 'rollback_check', FOREIGN)  # a listing step would ask (confine: ASK fails the test)

    code, out = run_window(fake, capsys)

    keys = logged_keys(fake)
    assert code == 1 and f'Stopped at {step}' in out and 'Undone' in out, out
    assert 'rollback_accept' in keys and 'rollback_check' not in keys, keys
    assert_original(fake, before)


def test_rerun_abort_declined_reverses_nothing(fake, monkeypatch, capsys):
    at_f1_done(fake)
    kill_at(monkeypatch, 'F6', 'before')
    window_killed(fake)
    listing(fake, 'rollback_check', FOREIGN, OTHER_FOREIGN)
    killed_state = state(fake)
    fresh_log(fake, capsys)
    prompts = answers(monkeypatch, 'no')

    code, out = run_window(fake, capsys)

    record = record_of(fake)
    assert code == 1 and len(prompts) == 1 and 'Refused' in out and 'Nothing undone' in out, out
    assert logged_keys(fake) == ['rollback_check']
    assert 'undo' not in record['data'] and undo_marks(record) == []
    assert fake.roots.new_checkout.name == 'Sinter' and fake.roots.new_checkout.is_dir()
    assert state(fake) == killed_state
    prompts = answers(monkeypatch, 'no')

    code, out = run_window(fake, capsys)

    assert code == 1 and len(prompts) == 1 and 'Nothing undone' in out, out
    assert state(fake) == killed_state


def test_listing_refused_without_tty(fake, monkeypatch, capsys):
    """m3: a non-empty listing with no terminal: refused naming `--accept-loss`, nothing reversed; with it: goes on."""
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, 'F6', 'before')
    window_killed(fake)
    listing(fake, 'rollback_check', FOREIGN)
    killed_state = state(fake)
    fresh_log(fake, capsys)
    monkeypatch.setattr(sw, 'TTY', lambda: False)

    code, out = run_window(fake, capsys)

    assert code == 1 and 'no terminal' in out and FOREIGN in out, out
    assert sw._rerun_line(fake.roots, STAMP, '--rollback', '--accept-loss') in out
    assert logged_keys(fake) == ['rollback_check'] and 'undo' not in record_of(fake)['data']
    assert state(fake) == killed_state

    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')

    assert code == 0 and 'Undone' in out, out
    assert 'rollback_check' not in logged_keys(fake)[1:]
    assert_original(fake, before)


def test_first_run_abort_loss_word_refused_without_tty(fake, monkeypatch, capsys):
    """W4-c: a first run's own abort meets a tracked edit: the typed `lose` word; no terminal -> not reset. W4 m5: the
    word is asked before the first undo step: refused, nothing reversed; the printed `--accept-loss` line then goes on."""
    at_f1_done(fake)
    before = state(fake)
    edited = fake.roots.new_checkout / 'README.md'

    def edit_then_fail(run):
        run.window.mark('F6', 'before')
        edited.write_bytes(b'edited during the run\n')
        raise sw.StepFailed('injected F6 failure')

    monkeypatch.setitem(sw.FORWARD_ACTS, 'F6', edit_then_fail)
    monkeypatch.setattr(sw, 'TTY', lambda: False)

    code, out = run_window(fake, capsys)

    assert code == 1 and 'No terminal to answer on: not reset.' in out and 'Nothing changed' in out, out
    assert sw._rerun_line(fake.roots, STAMP, '--rollback', '--accept-loss') in out
    assert edited.read_bytes() == b'edited during the run\n' and 'undo' not in record_of(fake)['data']
    assert not [key for key in logged_keys(fake) if key.startswith('rollback')]
    monkeypatch.setattr(sw, 'TTY', lambda: True)
    prompts = answers(monkeypatch, sw.LOSS_WORD)

    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')

    assert code == 0 and len(prompts) == 1 and 'Undone' in out, out
    assert_original(fake, before)


def test_rollback_after_f9_refused_when_main_moved(fake, capsys):
    at_f1_done(fake)
    assert run_window(fake, capsys)[0] == 0
    new = fake.roots.new_checkout
    (new / 'later.txt').write_text('a session wrote this\n', encoding='utf-8')
    git(new, 'add', 'later.txt', env=fake.env)
    git(new, 'commit', '-q', '-m', 'later', env=fake.env, identity=DEV)
    fresh_log(fake, capsys)
    as_stamp_copy(fake)
    before = _listing(fake.checkout.parent, fake.home)

    code = sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout), '--rollback'], fake.env)

    out = capsys.readouterr().out
    assert code == 1 and 'main moved past the merged sinter-rename head' in out and 'fix forward' in out, out
    assert stub_log(fake) == [] and _listing(fake.checkout.parent, fake.home) == before


def test_rollback_after_f9_accept_loss_skips_yes(fake, capsys):
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    assert run_window(fake, capsys)[0] == 0
    listing(fake, 'rollback_check', FOREIGN)  # a listing step would ask (confine: ASK fails the test)
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')

    assert code == 0 and 'Undone' in out, out
    assert logged_keys(fake) == ['rollback_accept', 'old_plan', 'old_apply_remove']
    assert_original(fake, before)


def test_rollback_after_f9_resume_skips_main_check(fake, monkeypatch, capsys):
    """Killed after the 'after' row's reset: `main` is at pre-sinter now, past the merged head's check; the open undo
    resumes without it and completes."""
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    assert run_window(fake, capsys)[0] == 0
    merged = record_of(fake)['data']['F3']['merged']
    kill_at(monkeypatch, 'U:reset', 'after')
    killed(fake, '--rollback')
    assert git(fake.checkout, 'rev-parse', 'main', env=fake.env) != merged
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, '--rollback')

    assert code == 0 and 'Undone' in out, out
    assert logged_keys(fake) == ['old_plan', 'old_apply_remove']
    assert_original(fake, before)


def test_cli_rejects_forward(fake, capsys):
    with pytest.raises(SystemExit) as raised:
        sw.main(['--stamp', STAMP, '--checkout', str(fake.checkout), '--forward'], fake.env)

    assert raised.value.code == 2 and '--forward' in capsys.readouterr().err
    assert not hasattr(sw, 'go_forward')


@pytest.mark.parametrize('listed', [True, False])
def test_rollback_check_with_rehearse_reads_listing(listed, fake, tmp_path, monkeypatch, capsys):
    """Landing 5 pass 1 form (I-9): the listing behind REHEARSAL_LINE and a stray line is read; empty -> no yes."""
    folder = rehearsal(fake, tmp_path)
    with_history(fake)
    before = state(fake)
    monkeypatch.setattr(sw, 'ASK', lambda prompt: 'y')  # F1's question
    assert run_window(fake, capsys, '--rehearse', str(folder))[0] == 0
    if listed:
        listing(fake, 'rollback_check', FOREIGN)
    prompts = answers(monkeypatch, *(['yes'] if listed else []))
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, '--rehearse', str(folder), '--rollback')

    assert code == 0 and len(prompts) == int(listed), out
    assert (FOREIGN in out) == listed and all('1 file' in prompt for prompt in prompts)
    assert rehearsed_argvs(fake, folder)[:2] == [('rollback_check', True), ('rollback_accept', True)]
    assert_original(fake, before)


@pytest.mark.parametrize('when', ['at_f6', 'after_f9'])
def test_declined_yes_prints_forward_commands_in_order(when, fake, monkeypatch, capsys):
    """I-10: a declined yes reverses nothing; the steps not done, filled, in order (`end` without --accept-loss), or
    "complete" after F9; then the rollback line, which asks again; exit 1."""
    antigravity_record(fake)
    at_f1_done(fake)
    if when == 'at_f6':
        kill_at(monkeypatch, 'F6', 'before')
        window_killed(fake)
    else:
        assert run_window(fake, capsys)[0] == 0
    listing(fake, 'rollback_check', FOREIGN)
    capsys.readouterr()
    answers(monkeypatch, 'no')

    code, out = run_window(fake, capsys, *(('--rollback',) if when == 'after_f9' else ()))

    lines = out.splitlines()
    at = next(number for number, line in enumerate(lines) if line.startswith('Refused: '))
    old, new = str(fake.checkout), str(fake.roots.new_checkout)
    rollback_line = f'Or roll back later: {sw._rerun_line(fake.roots, STAMP, "--rollback")} (asks again)'
    if when == 'after_f9':
        expected = ['Nothing undone. The window is complete.', rollback_line]
    else:  # W4 m6: the by-hand lines end with F9's closing text (push order, /rename lines)
        closing = sw.f9_text(sw.Run(sw.Window.at(fake.roots, STAMP), fake.roots, fake.env)).splitlines()
        expected = [f'Nothing undone. To go forward by hand, from {new}:',
                    by_hand_line('sinter.py', 'install', '--machine', MACHINE, '--apply'),
                    by_hand_line('sinter.py', 'install', '--harness', 'antigravity', '--apply'),
                    by_hand_line('sinter.py', 'migrate', '--verify'),
                    by_hand_line('skills/sessions/skill/sessions.py', 'rename-project', '--from', old, '--to', new,
                                 '--apply', '--history'),
                    by_hand_line('sinter.py', 'migrate', '--stamp', STAMP, '--end'),
                    *closing, rollback_line]
    assert code == 1 and lines[at + 1:at + 1 + len(expected)] == expected, out


@pytest.mark.parametrize('case', ['clean', 'killed', 'third'])
def test_f9_end_check_absorbs_f8_own_writes_only(case, fake, monkeypatch, capsys):
    """I-3: F8's own `tokens.db` and `tokens.db.bak-<stamp>` (sidecars never listed) are exempt only when F8 finished
    in this process: a clean run asks nothing; after a kill before F9 they are listed; a third path is asked."""
    (fake.stub / 'tokens').write_text('', encoding='utf-8')
    at_f1_done(fake)
    store = fake.claude / 'sinter'  # sessions_tokens.db_path: the state folder F8 writes
    if case == 'killed':
        kill_at(monkeypatch, 'F9', 'before')
        window_killed(fake)
    if case == 'third':
        listing(fake, 'end_check', FOREIGN)
    prompts = answers(monkeypatch, *([] if case == 'clean' else ['yes']))

    code, out = run_window(fake, capsys)

    assert code == 0 and logged_keys(fake)[-1] == 'end', out
    assert {path.name for path in store.iterdir()} >= {'tokens.db', f'tokens.db.bak-{STAMP}', 'tokens.db-wal'}
    asked = {'clean': [], 'killed': ['2 file'], 'third': ['1 file']}[case]
    assert len(prompts) == len(asked) and all(part in prompt for part, prompt in zip(asked, prompts)), prompts
    assert ('tokens.db.bak-' in out) == (case == 'killed') and (FOREIGN in out) == (case == 'third')


@pytest.mark.parametrize('plan', ['item', 'empty'])
def test_last_step_antigravity_plan_must_be_empty(plan, fake, capsys):
    """I-4: the record lists Antigravity: after Claude's apply, its plan must be empty, else stop and report."""
    antigravity_record(fake)
    if plan == 'item':
        (fake.stub / 'old_plan_ag.txt').write_text('  add      plugins/cide\n', encoding='utf-8')

    code = sw.old_install_last_step(fake.roots, MACHINE, fake.env)

    out = capsys.readouterr().out
    if plan == 'item':
        assert code == 1 and 'last step for Antigravity' in out and 'add plugins/cide' in out, out
        assert logged_keys(fake) == ['old_plan', 'old_apply', 'old_plan_ag']
    else:
        assert code == 0, out
        assert logged_keys(fake) == ['old_plan', 'old_apply', 'old_plan_ag', 'old_apply_ag']


def test_f9_declined_end_leaves_f9_open(fake, monkeypatch, capsys):
    at_f1_done(fake)
    listing(fake, 'end_check', FOREIGN)
    prompts = answers(monkeypatch, 'no')

    code, out = run_window(fake, capsys)

    record = record_of(fake)
    assert code == 1 and len(prompts) == 1 and 'Refused' in out and FOREIGN in out, out
    assert 'before' in record['marks']['F9'] and 'after' not in record['marks']['F9']
    assert 'end' not in logged_keys(fake) and 'undo' not in record['data']
    assert by_hand_line('sinter.py', 'migrate', '--stamp', STAMP, '--end') in out.splitlines()
    prompts = answers(monkeypatch, 'yes')

    code, out = run_window(fake, capsys)

    assert code == 0 and len(prompts) == 1 and 'after' in record_of(fake)['marks']['F9'], out
    assert logged_keys(fake)[-1] == 'end'


def test_f9_end_check_refusal_prints_a_rerun_line(fake, capsys):
    """W4-n2: migrate refuses F9's `--end --check` (exit 1, an app open): its reason, the by-hand `end`, and a rerun
    line; the rerun once the cause is gone ends the window."""
    at_f1_done(fake)
    fail_at(fake, 'end_check 1 Claude Code runs: pid 77')

    code, out = run_window(fake, capsys)

    lines = out.splitlines()
    assert code == 1 and 'Refused: migrate refused: Claude Code runs: pid 77.' in lines, out
    assert by_hand_line('sinter.py', 'migrate', '--stamp', STAMP, '--end') in lines, out
    assert f'Or fix the cause, then rerun: {sw._rerun_line(fake.roots, STAMP)}' in lines, out
    (fake.stub / 'fail_at.txt').unlink()

    code, out = run_window(fake, capsys)

    assert code == 0 and logged_keys(fake)[-1] == 'end', out


@pytest.mark.parametrize('broken', ['head', 'origin'])
@pytest.mark.parametrize('when', ['abort', 'after_f9'])
def test_reset_refused_when_head_not_main_or_origin_moved(when, broken, fake, monkeypatch, capsys):
    """M-3: before a reset, HEAD is `main` and origin/main is still pre-sinter, else stop naming which; nothing
    reset."""
    at_f1_done(fake)
    if when == 'abort':
        kill_at(monkeypatch, 'F6', 'before')
        window_killed(fake)
    else:
        assert run_window(fake, capsys)[0] == 0
    new = fake.roots.new_checkout
    if broken == 'head':
        git(new, 'checkout', '-q', sw.BRANCH, env=fake.env)
    else:
        git(new, 'update-ref', 'refs/remotes/origin/main', sw.BRANCH, env=fake.env)
    kept = refs(new, fake.env)
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, *(('--rollback',) if when == 'after_f9' else ()))

    named = f'not {sw.MAIN}' if broken == 'head' else f'origin/{sw.MAIN} is at'
    assert code == 1 and named in out and 'Nothing changed' in out and 'Undone' not in out, out
    assert refs(new, fake.env) == kept and stub_log(fake) == []  # refused before the first undo step (W4-I1)


# -- review W4 fixes ---------------------------------------------------------------------------------------------------


def session_commit(fake) -> str:
    """A session commits on `main` in the new checkout after F3's merge."""
    new = fake.roots.new_checkout
    (new / 'later.txt').write_text('a session wrote this\n', encoding='utf-8')
    git(new, 'add', 'later.txt', env=fake.env)
    git(new, 'commit', '-q', '-m', 'later', env=fake.env, identity=DEV)
    return git(new, 'rev-parse', 'HEAD', env=fake.env)


@pytest.mark.parametrize('when', ['rerun_abort', 'rollback_at_f9', 'first_run_abort'])
def test_fresh_undo_refused_when_main_moved_past_the_merge(when, fake, monkeypatch, capsys):
    """W4-I1: `main` past F3's merged head (sessions ran): a fresh undo row refuses before its first step; nothing
    reversed, the commit stays on `main`."""
    at_f1_done(fake)
    made: list[str] = []
    if when == 'rerun_abort':
        kill_at(monkeypatch, 'F6', 'before')
        window_killed(fake)
    elif when == 'rollback_at_f9':  # F9's yes declined (I-10), forward by hand, then a session ran
        listing(fake, 'end_check', FOREIGN)
        answers(monkeypatch, 'no')
        assert run_window(fake, capsys)[0] == 1
    else:
        def commit_then_fail(run):
            run.window.mark('F6', 'before')
            made.append(session_commit(fake))
            raise sw.StepFailed('injected F6 failure')

        monkeypatch.setitem(sw.FORWARD_ACTS, 'F6', commit_then_fail)
    if when != 'first_run_abort':
        made.append(session_commit(fake))
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, *(('--rollback',) if when == 'rollback_at_f9' else ()))

    new = fake.roots.new_checkout
    assert code == 1 and 'main moved past the merged sinter-rename head' in out and 'Nothing changed' in out, out
    lines = out.splitlines()  # W4-n1: the way forward by hand, then F9's closing text
    assert f'To go forward by hand, from {new}:' in lines and f9_first_line() in lines, out
    assert by_hand_line('sinter.py', 'migrate', '--stamp', STAMP, '--end') in lines, out
    assert 'Undone' not in out and git(new, 'rev-parse', 'main', env=fake.env) == made[0]
    assert not [key for key in logged_keys(fake) if key.startswith('rollback')], logged_keys(fake)
    assert 'undo' not in record_of(fake)['data']


@pytest.mark.parametrize('printed', ['nothing to undo', 'stub: no listing here'])
def test_rollback_check_without_listed_line(printed, fake, monkeypatch, capsys):
    """W4-I2: killed at F5 before apply wrote anything: `--check` prints "nothing to undo" (exit 0, no LISTED) = an
    empty listing, the abort completes; other output without LISTED stops naming `--accept-loss`."""
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, 'F5', 'before')
    window_killed(fake)
    (fake.stub / 'rollback_check.raw').write_text(printed + '\n', encoding='utf-8')
    capsys.readouterr()

    code, out = run_window(fake, capsys)

    if printed == 'nothing to undo':
        assert code == 1 and 'Undone' in out, out
        assert_original(fake, before)
        return
    assert code == 1 and 'Stopped undoing at listing' in out, out
    assert sw._rerun_line(fake.roots, STAMP, '--rollback', '--accept-loss') in out
    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')
    assert code == 0 and 'Undone' in out, out
    assert_original(fake, before)


def test_migrate_exit_1_after_its_rollback_began_keeps_the_undo(fake, capsys):
    """W4-I3: `rollback_accept` exits 1 once migrate's own `rollback.json` exists: its rollback began, so the undo
    stays open (F8's moves stay back), no "Nothing undone"; the rerun resumes and completes."""
    with_history(fake)
    at_f1_done(fake)
    before = state(fake)
    assert run_window(fake, capsys)[0] == 0
    (fake.roots.stamp_folder(STAMP) / 'rollback.json').write_text('{}', encoding='utf-8')  # written at its start
    fail_at(fake, 'rollback_accept 1 stopped part way')

    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')

    record = record_of(fake)
    assert code == 1 and 'Stopped undoing at migrate_rollback' in out and 'Nothing undone' not in out, out
    assert 'undo' in record['data'] and 'after' not in record['marks']['U:migrate_rollback']
    assert all(Path(old).is_dir() and not Path(new).exists() for old, new in record['data']['F8']['moves'])
    fail_at(fake)
    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')
    assert code == 0 and 'Undone' in out, out
    assert_original(fake, before)


def test_listing_exit_1_is_refused_nothing_reversed(fake, monkeypatch, capsys):
    """W4 m1: migrate refuses its `--check` (exit 1): Refused with its reason, the undo dropped, nothing reversed."""
    at_f1_done(fake)
    kill_at(monkeypatch, 'F6', 'before')
    window_killed(fake)
    fail_at(fake, 'rollback_check 1 a session holds the store')
    killed_state = state(fake)
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys)

    record = record_of(fake)
    assert code == 1 and 'Refused: migrate refused: a session holds the store.' in out and 'Nothing undone' in out, out
    assert logged_keys(fake) == ['rollback_check'] and 'undo' not in record['data'] and undo_marks(record) == []
    assert state(fake) == killed_state


def test_f8_redone_after_a_kill_exempts_nothing(fake, monkeypatch, capsys):
    """W4 m2: killed after F8's act, before its after mark: the rerun redoes F8, yet the first writes came from the
    killed process: F9 lists `tokens.db` and its copy, one typed yes."""
    (fake.stub / 'tokens').write_text('', encoding='utf-8')
    at_f1_done(fake)
    kill_at(monkeypatch, 'F8', 'after')
    window_killed(fake)
    prompts = answers(monkeypatch, 'yes')

    code, out = run_window(fake, capsys)

    assert code == 0 and len(prompts) == 1 and '2 file' in prompts[0], out
    assert 'tokens.db.bak-' in out


def test_f9_exempts_tokens_only_in_the_store_folder(fake, monkeypatch, capsys):
    """W4 m3: a `tokens.db` outside the state folder F8 writes (sessions_tokens.db_path) is listed and asked."""
    (fake.stub / 'tokens').write_text('', encoding='utf-8')
    at_f1_done(fake)
    elsewhere = str(fake.home / 'elsewhere' / 'tokens.db')
    listing(fake, 'end_check', elsewhere)
    prompts = answers(monkeypatch, 'yes')

    code, out = run_window(fake, capsys)

    assert code == 0 and len(prompts) == 1 and '1 file' in prompts[0], out
    assert elsewhere in out and 'tokens.db.bak-' not in out


def test_f5_abort_refused_names_apply_by_hand(fake, capsys):
    """W4 m4: a first run's F5 abort whose migrate rollback is refused: apply never finished, so the by-hand lines
    start with it."""
    at_f1_done(fake)
    fail_at(fake, 'apply 1', 'rollback_accept 1 a session holds the store')

    code, out = run_window(fake, capsys)

    lines = out.splitlines()
    apply = by_hand_line('sinter.py', 'migrate', '--stamp', STAMP, '--moved-from', str(fake.checkout), '--apply')
    assert code == 1 and 'Nothing undone' in out and apply in lines, out
    assert lines.index(apply) < lines.index(by_hand_line('sinter.py', 'install', '--machine', MACHINE, '--apply'))


def test_rollback_with_tracked_edit_stops_before_anything_reversed(fake, monkeypatch, capsys):
    """W4 m5: tracked-tree edits are checked before a fresh row's first step: refused, nothing reversed; under
    `--accept-loss` the typed word is asked once, before any step."""
    at_f1_done(fake)
    before = state(fake)
    kill_at(monkeypatch, 'F6', 'before')
    window_killed(fake)
    (fake.roots.new_checkout / 'README.md').write_bytes(b'edited by hand\n')
    fresh_log(fake, capsys)

    code, out = run_window(fake, capsys, '--rollback')

    assert code == 1 and 'README.md' in out and 'Nothing changed' in out, out
    assert stub_log(fake) == [] and 'undo' not in record_of(fake)['data']
    asked: list = []
    monkeypatch.setattr(sw, 'ASK', lambda prompt: asked.append(stub_log(fake)) or sw.LOSS_WORD)

    code, out = run_window(fake, capsys, '--rollback', '--accept-loss')

    assert code == 0 and asked == [[]] and 'Undone' in out, out
    assert_original(fake, before)


def test_session_titles_open_a_share_by_the_empty_authority_uri(monkeypatch):
    """j661: SQLite refuses file://server/...; a share needs file:////server/...."""
    opened = []

    def connect(target, **_):
        opened.append(target)
        raise sqlite3.OperationalError('refused')

    monkeypatch.setattr(sw.sqlite3, 'connect', connect)
    assert sw.session_titles(Path('//server/share/repo')) is None
    assert opened == ['file:////server/share/repo/.claude/session-roles/sessions.db?mode=ro']
