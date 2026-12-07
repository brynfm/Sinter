"""witness.py: before/after snapshot of the real machine's Claude setup (spec install-from-link §5 Witness, plan Task 12).
Every root is a tmp folder; registry, tasks and managed settings are injected callables: never the real tools."""
import builtins
import hashlib
import ntpath
import os
from pathlib import Path

import pytest

import witness
from sinterlib.process import Ran

FONTS = witness.REGISTRY_KEYS[0]
SECRET = 'not-a-real-value-0000'


def make_roots(tmp_path: Path) -> witness.RealRoots:
    home = tmp_path / 'home'
    local = home / 'AppData' / 'Local'
    roaming = home / 'AppData' / 'Roaming'
    env = {'USERPROFILE': str(home), 'LOCALAPPDATA': str(local), 'APPDATA': str(roaming)}
    roots = witness.real_roots(env, projects=[tmp_path / 'project'])
    for folder in (roots.claude / 'skills' / 'demo', roots.claude / 'projects' / 'demo-project', roots.startup,
                   roots.claude / 'sinter' / 'backup' / '2026-12-01_120000', local / 'sinter' / 'pi',
                   roots.vscode_extensions / 'some.extension-1.0.0', home / '.ssh',
                   roots.sessions_dbs[0].parent):
        folder.mkdir(parents=True, exist_ok=True)
    (roots.claude / 'settings.json').write_text('{"a": 1}', encoding='utf-8')
    (roots.claude / 'skills' / 'demo' / 'SKILL.md').write_text('demo', encoding='utf-8')
    (roots.claude / 'projects' / 'demo-project' / 'one.jsonl').write_text('line\n', encoding='utf-8')
    (roots.claude / 'sinter' / 'installed.json').write_text('{}', encoding='utf-8')
    (roots.startup / 'thing.lnk').write_bytes(b'lnk')
    (home / '.ssh' / 'id_example').write_text('never read', encoding='utf-8')
    roots.sessions_dbs[0].write_bytes(b'db' * 10)
    return roots


class Machine:
    """Injected registry, task list and managed-settings list."""

    def __init__(self, tmp_path: Path):
        self.registry = {FONTS: {'Some Font (TrueType)': 'font.ttf'}, witness.REGISTRY_KEYS[1]: {'Path': SECRET}}
        self.tasks = ['\\Example Task']
        self.managed_paths = [tmp_path / 'managed' / 'managed-settings.json']

    def read_key(self, key):
        return dict(self.registry.get(key, {}))

    def list_tasks(self):
        return list(self.tasks)

    def managed(self):
        return list(self.managed_paths)

    def snap(self, roots):
        return witness.snapshot(roots, self.read_key, self.list_tasks, self.managed)


def test_witness_change_found(tmp_path):
    roots = make_roots(tmp_path)
    machine = Machine(tmp_path)
    before = machine.snap(roots)
    assert witness.changes(before, machine.snap(roots)) == []

    (roots.claude / 'settings.json').write_text('{"a": 2}', encoding='utf-8')
    settings = witness.changes(before, machine.snap(roots))
    assert len(settings) == 1 and 'claude/settings.json' in settings[0]
    (roots.claude / 'settings.json').write_text('{"a": 1}', encoding='utf-8')

    (roots.claude / 'skills' / 'demo' / 'SKILL.md').write_text('demo, longer', encoding='utf-8')
    skills = witness.changes(before, machine.snap(roots))
    assert len(skills) == 1 and 'claude/skills/demo/SKILL.md' in skills[0]
    (roots.claude / 'skills' / 'demo' / 'SKILL.md').write_text('demo', encoding='utf-8')
    stat = (roots.claude / 'skills' / 'demo' / 'SKILL.md').stat()
    before = machine.snap(roots)
    os.utime(roots.claude / 'skills' / 'demo' / 'SKILL.md', ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    touched = witness.changes(before, machine.snap(roots))
    assert len(touched) == 1 and 'SKILL.md' in touched[0]
    before = machine.snap(roots)

    machine.registry[FONTS]['Some Font (TrueType)'] = 'other.ttf'
    fonts = witness.changes(before, machine.snap(roots))
    assert len(fonts) == 1 and 'Some Font (TrueType)' in fonts[0]
    machine.registry[FONTS]['Some Font (TrueType)'] = 'font.ttf'

    machine.tasks.append('\\Planted Task')
    tasks = witness.changes(before, machine.snap(roots))
    assert len(tasks) == 1 and 'Planted Task' in tasks[0]
    machine.tasks.pop()

    (roots.startup / 'planted.cmd').write_text('echo', encoding='utf-8')
    startup = witness.changes(before, machine.snap(roots))
    assert len(startup) == 1 and 'planted.cmd' in startup[0]


def test_grow_only_rule(tmp_path):
    roots = make_roots(tmp_path)
    machine = Machine(tmp_path)
    transcript = roots.claude / 'projects' / 'demo-project' / 'one.jsonl'
    before = machine.snap(roots)

    transcript.write_text('line\nmore\n', encoding='utf-8')
    roots.sessions_dbs[0].write_bytes(b'db' * 20)
    (roots.claude / 'projects' / 'demo-project' / 'two.jsonl').write_text('new', encoding='utf-8')
    assert witness.changes(before, machine.snap(roots)) == []

    grown = machine.snap(roots)
    transcript.write_text('x', encoding='utf-8')
    shrunk = witness.changes(grown, machine.snap(roots))
    assert len(shrunk) == 1 and 'one.jsonl' in shrunk[0]

    transcript.unlink()
    deleted = witness.changes(grown, machine.snap(roots))
    assert len(deleted) == 1 and 'one.jsonl' in deleted[0]

    roots.sessions_dbs[0].unlink()
    lost_db = witness.changes(grown, machine.snap(roots))
    assert any('sessions-db' in line for line in lost_db)


def _refuse(paths_refused, monkeypatch):
    """open, read_bytes, stat and listing of any refused name fail the test."""
    def refused(path) -> bool:
        return os.path.basename(os.fspath(path)) in paths_refused

    real_open, real_read, real_stat, real_scandir = builtins.open, Path.read_bytes, os.stat, os.scandir

    def guarded_open(file, *args, **kwargs):
        assert not (isinstance(file, (str, os.PathLike)) and refused(file)), f'opened {file}'
        return real_open(file, *args, **kwargs)

    def guarded_read(self):
        assert not refused(self), f'read {self}'
        return real_read(self)

    def guarded_stat(path, *args, **kwargs):
        assert not (isinstance(path, (str, os.PathLike)) and refused(path)), f'stat {path}'
        return real_stat(path, *args, **kwargs)

    def guarded_scandir(path='.'):
        assert not refused(path), f'listed {path}'
        return real_scandir(path)

    monkeypatch.setattr(builtins, 'open', guarded_open)
    monkeypatch.setattr(Path, 'read_bytes', guarded_read)
    monkeypatch.setattr(os, 'stat', guarded_stat)
    monkeypatch.setattr(os, 'scandir', guarded_scandir)


def test_snapshot_excludes_claude_json(tmp_path, monkeypatch):
    roots = make_roots(tmp_path)
    (roots.home / '.claude.json').write_text('{"live": true}', encoding='utf-8')
    _refuse({'.claude.json'}, monkeypatch)
    shot = Machine(tmp_path).snap(roots)
    assert not any('.claude.json' in key for key in shot)


def test_credentials_never_opened(tmp_path, monkeypatch):
    roots = make_roots(tmp_path)
    names = {'.credentials.json', 'private-names.local.txt', 'abc.key'}
    for folder in (roots.claude, roots.claude / 'skills', roots.claude / 'sinter', roots.appdata, roots.home / '.ssh',
                   roots.claude / 'projects' / 'demo-project'):
        folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            (folder / name).write_text(SECRET, encoding='utf-8')
    _refuse(names, monkeypatch)
    shot = Machine(tmp_path).snap(roots)
    assert not any(name in key for key in shot for name in names)
    assert not any(SECRET in value for value in shot.values())


def test_snapshot_values_hold_no_raw_content(tmp_path):
    roots = make_roots(tmp_path)
    shot = Machine(tmp_path).snap(roots)
    assert shot['hash:claude/settings.json'] == 'sha256:' + hashlib.sha256(b'{"a": 1}').hexdigest()
    assert not any(SECRET in value or 'font.ttf' in value or '"a"' in value for value in shot.values())
    assert shot['ssh:id_example'] == 'present'
    assert shot['record:claude/sinter/installed.json'].startswith('sha256:')
    assert shot['record:claude/sinter/newest-backup'] == '2026-12-01_120000'
    assert shot['local-sinter:pi'] == 'dir'
    assert shot['vscode-extension:some.extension-1.0.0'] == 'present'
    assert shot[f'managed:{(tmp_path / "managed" / "managed-settings.json").as_posix()}'] == 'absent'


def test_missing_paths_are_absent_not_errors(tmp_path):
    env = {'HOME': str(tmp_path / 'empty-home')}
    roots = witness.real_roots(env)
    machine = Machine(tmp_path)
    before = machine.snap(roots)
    assert before['hash:claude/settings.json'] == 'absent'
    assert before['tree:claude/skills'] == 'absent'
    assert before['ssh'] == 'absent'
    (roots.claude / 'skills').mkdir(parents=True)
    assert witness.changes(before, machine.snap(roots)) == ['changed tree:claude/skills: absent -> dir']


def test_real_roots_from_env(monkeypatch):
    monkeypatch.setattr(Path, 'home', lambda: pytest.fail('Path.home used'))
    monkeypatch.setenv('USERPROFILE', 'Q:/not-this-one')
    env = {'USERPROFILE': 'X:/Users/someone', 'HOME': 'Y:/other', 'LOCALAPPDATA': 'X:/Local',
           'APPDATA': 'X:/Roaming', 'CLAUDE_CONFIG_DIR': 'X:/ClaudeConfig'}
    roots = witness.real_roots(env, projects=[Path('X:/Dev/project')])
    assert roots.home == Path('X:/Users/someone')
    assert roots.claude == Path('X:/ClaudeConfig')
    assert roots.gemini == Path('X:/Users/someone') / '.gemini'
    assert roots.localappdata == Path('X:/Local')
    assert roots.appdata == Path('X:/Roaming')
    assert roots.vscode_extensions == Path('X:/Users/someone') / '.vscode' / 'extensions'
    assert roots.startup == Path('X:/Roaming') / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs' / 'Startup'
    assert roots.sessions_dbs == (Path('X:/Dev/project') / '.claude' / 'session-roles' / 'sessions.db',)
    bare = witness.real_roots({'HOME': 'X:/h'})
    assert bare.claude == Path('X:/h') / '.claude' and bare.sessions_dbs == ()
    with pytest.raises(witness.WitnessError):
        witness.real_roots({})


REG_OUT = ('\r\nHKEY_CURRENT_USER\\Environment\r\n'
           '    Path    REG_EXPAND_SZ    ' + SECRET + '\r\n'
           '    Empty    REG_SZ    \r\n'
           '\r\nHKEY_CURRENT_USER\\Environment\\Sub\r\n')


def test_default_registry_argv_and_digests(monkeypatch):
    calls = []

    def fake(args, *, timeout, **kwargs):
        calls.append(list(args))
        return Ran(0, REG_OUT, '')

    monkeypatch.setattr(witness, 'run_bounded', fake)
    values = witness.default_registry('HKCU\\Environment', platform='win32', env={'SystemRoot': 'X:\\Windows'})
    assert calls == [[ntpath.join('X:\\Windows', 'System32', 'reg.exe'), 'query', 'HKCU\\Environment']]
    assert set(values) == {'Path', 'Empty'}
    assert all(value.startswith('sha256:') and SECRET not in value for value in values.values())


def test_default_registry_failure_raises(monkeypatch):
    monkeypatch.setattr(witness, 'run_bounded', lambda args, *, timeout, **kwargs: None)
    with pytest.raises(witness.WitnessError):
        witness.default_registry('HKCU\\Environment', platform='win32', env={'SystemRoot': 'X:\\Windows'})


def test_default_tasks_argv_and_names(monkeypatch):
    calls = []
    out = '"\\Example Task","N/A","Ready"\r\n"\\Folder\\Other","N/A","Disabled"\r\n"\\Example Task","N/A","Ready"\r\n'

    def fake(args, *, timeout, **kwargs):
        calls.append(list(args))
        return Ran(0, out, '')

    monkeypatch.setattr(witness, 'run_bounded', fake)
    names = witness.default_tasks(platform='win32', env={'SystemRoot': 'X:\\Windows'})
    assert calls == [[ntpath.join('X:\\Windows', 'System32', 'schtasks.exe'), '/query', '/fo', 'csv', '/nh']]
    assert names == ['\\Example Task', '\\Folder\\Other']


def test_defaults_empty_off_windows(monkeypatch):
    monkeypatch.setattr(witness, 'run_bounded', lambda *args, **kwargs: pytest.fail('ran a tool off win32'))
    assert witness.default_registry('HKCU\\Environment', platform='linux') == {}
    assert witness.default_tasks(platform='linux') == []


def test_grow_only_categories():
    assert witness.GROW_ONLY == ('projects', 'sessions-db')
