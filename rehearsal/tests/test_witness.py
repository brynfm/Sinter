"""witness.py: before/after snapshot of the real machine's Claude setup (spec install-from-link §5 Witness, plan Task 12).
Every root is a tmp folder; registry, tasks and managed settings are injected callables: never the real tools."""
import builtins
import hashlib
import ntpath
import os
import sys
from pathlib import Path

import pytest

import witness
from sinterlib.process import Ran

FONTS = witness.REGISTRY_KEYS[0]
RUN = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run'
SECRET = 'not-a-real-value-0000'


def make_link(link: Path, target: Path) -> None:
    """A folder link with no privilege needed: a junction on Windows, a symlink elsewhere."""
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def remove_link(link: Path) -> None:
    os.rmdir(link) if sys.platform == 'win32' else os.unlink(link)


def make_roots(tmp_path: Path) -> witness.RealRoots:
    home = tmp_path / 'home'
    local = home / 'AppData' / 'Local'
    roaming = home / 'AppData' / 'Roaming'
    env = {'USERPROFILE': str(home), 'LOCALAPPDATA': str(local), 'APPDATA': str(roaming)}
    roots = witness.real_roots(env, projects=[tmp_path / 'project'])
    for folder in (roots.claude / 'skills' / 'demo', roots.claude / 'projects' / 'demo-project', roots.startup,
                   roots.claude / 'commands',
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
        self.registry = {FONTS: {'Some Font (TrueType)': 'font.ttf'}, witness.REGISTRY_KEYS[1]: {'Path': SECRET},
                         RUN: {'Existing': 'tool.exe'}}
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


class _GuardedEntry:
    """A scandir entry whose every look past its name fails on a refused name."""

    def __init__(self, entry, refused):
        self._entry, self._refused = entry, refused
        self.name, self.path = entry.name, entry.path

    def __getattr__(self, attribute):
        assert not self._refused(self.name), f'{attribute} on {self.path}'
        return getattr(self._entry, attribute)

    def __fspath__(self):
        return self.path


class _GuardedScan:
    def __init__(self, scan, refused):
        self._scan, self._refused = scan, refused

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._scan.close()
        return False

    def __iter__(self):
        return (_GuardedEntry(entry, self._refused) for entry in self._scan)

    def close(self):
        self._scan.close()


def _refuse(paths_refused, monkeypatch):
    """open, read_bytes, stat, lstat, readlink, a listing, and a scandir entry's stat/type of any refused name fail."""
    def refused(path) -> bool:
        return isinstance(path, (str, os.PathLike)) and os.path.basename(os.fspath(path)) in paths_refused

    real_open, real_read, real_stat, real_lstat = builtins.open, Path.read_bytes, os.stat, os.lstat
    real_scandir, real_readlink = os.scandir, os.readlink

    def guard(real, verb):
        def guarded(path, *args, **kwargs):
            assert not refused(path), f'{verb} {path}'
            return real(path, *args, **kwargs)
        return guarded

    def guarded_scandir(path='.'):
        assert not refused(path), f'listed {path}'
        return _GuardedScan(real_scandir(path), refused)

    monkeypatch.setattr(builtins, 'open', guard(real_open, 'opened'))
    monkeypatch.setattr(Path, 'read_bytes', guard(real_read, 'read'))
    monkeypatch.setattr(os, 'stat', guard(real_stat, 'stat'))
    monkeypatch.setattr(os, 'lstat', guard(real_lstat, 'lstat'))
    monkeypatch.setattr(os, 'readlink', guard(real_readlink, 'readlink'))
    monkeypatch.setattr(os, 'scandir', guarded_scandir)


def test_snapshot_excludes_claude_json(tmp_path, monkeypatch):
    roots = make_roots(tmp_path)
    names = {'.claude.json', '.claude.json.backup', '.Claude.JSON.backup.1'}
    for folder in (roots.home, roots.claude):  # the CLAUDE_CONFIG_DIR case puts it under the config root
        for name in names:
            (folder / name).write_text('{"live": true}', encoding='utf-8')
    _refuse(names, monkeypatch)
    shot = Machine(tmp_path).snap(roots)
    assert not any('.claude.json' in key.casefold() for key in shot)


def test_credentials_never_opened(tmp_path, monkeypatch):
    roots = make_roots(tmp_path)
    names = {'.credentials.json', 'private-names.local.txt', 'abc.key', '.Credentials.json', 'other.KEY'}
    for folder in (roots.claude, roots.claude / 'skills', roots.claude / 'sinter', roots.appdata, roots.home / '.ssh',
                   roots.claude / 'projects' / 'demo-project', roots.home, roots.localappdata / 'sinter'):
        folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            (folder / name).write_text(SECRET, encoding='utf-8')
    _refuse(names, monkeypatch)
    shot = Machine(tmp_path).snap(roots)
    assert not any(name.casefold() in key.casefold() for key in shot for name in names)
    assert not any(SECRET in value for value in shot.values())


def test_wider_witness_change_found(tmp_path):
    roots = make_roots(tmp_path)
    machine = Machine(tmp_path)
    before = machine.snap(roots)
    assert RUN in witness.REGISTRY_KEYS
    assert {'commands', 'output-styles'} <= set(witness.TREES)

    def one_change(make, undo, word):
        make()
        found = witness.changes(before, machine.snap(roots))
        undo()
        assert len(found) == 1 and word in found[0], found

    for name in ('keybindings.json',):  # settings.local.json: hashed too (M8), test_settings_local_hashed
        one_change(lambda: (roots.claude / name).write_text('{}', encoding='utf-8'),
                   lambda: (roots.claude / name).unlink(), name)
    one_change(lambda: (roots.claude / 'commands' / 'x.md').write_text('x', encoding='utf-8'),
               lambda: (roots.claude / 'commands' / 'x.md').unlink(), 'commands/x.md')
    one_change(lambda: (roots.home / 'sinter').mkdir(), lambda: (roots.home / 'sinter').rmdir(), 'home:sinter')
    one_change(lambda: machine.registry[RUN].update(Planted='planted.exe'),
               lambda: machine.registry[RUN].pop('Planted'), 'Planted')
    assert witness.changes(before, machine.snap(roots)) == []


def test_unreadable_folder_recorded(tmp_path, monkeypatch):
    roots = make_roots(tmp_path)
    real_scandir = os.scandir
    blocked = {os.fspath(roots.claude / 'skills' / 'demo'), os.fspath(roots.home / '.ssh')}

    def failing(path='.'):
        if os.fspath(path) in blocked:
            raise PermissionError(13, 'denied')
        return real_scandir(path)

    monkeypatch.setattr(os, 'scandir', failing)
    shot = Machine(tmp_path).snap(roots)
    assert shot['tree:claude/skills/demo'] == 'unreadable:PermissionError'
    assert shot['ssh'] == 'unreadable:PermissionError'


def test_links_recorded_by_target_never_followed(tmp_path, monkeypatch):
    roots = make_roots(tmp_path)
    machine = Machine(tmp_path)
    first, second = tmp_path / 'target-one', tmp_path / 'target-two'
    for target in (first, second):
        target.mkdir()
        (target / 'inside.txt').write_text('inside', encoding='utf-8')
    make_link(roots.claude / 'skills' / 'linked', first)
    make_link(roots.claude / 'hooks', first)
    make_link(roots.claude / 'CLAUDE.md', first)
    _refuse({'inside.txt'}, monkeypatch)
    before = machine.snap(roots)
    for key in ('tree:claude/skills/linked', 'tree:claude/hooks', 'hash:claude/CLAUDE.md'):
        assert before[key].startswith('link:sha256:'), key
    assert not any('inside.txt' in key for key in before)
    for link in (roots.claude / 'skills' / 'linked', roots.claude / 'hooks'):
        remove_link(link)
        make_link(link, second)
    found = witness.changes(before, machine.snap(roots))
    assert len(found) == 2 and all('link:sha256:' in line for line in found)


def test_absent_registry_key_is_a_stable_value(tmp_path):
    roots = make_roots(tmp_path)
    machine = Machine(tmp_path)
    machine.registry[RUN] = {witness.REGISTRY_KEY_ABSENT: witness.ABSENT}
    before = machine.snap(roots)
    assert before[f'registry:{RUN}\\{witness.REGISTRY_KEY_ABSENT}'] == witness.ABSENT
    machine.registry[RUN] = {'Planted': 'planted.exe'}
    assert len(witness.changes(before, machine.snap(roots))) == 2


def test_record_files_from_sinterlib_sources(tmp_path):
    from sinterlib import config, packs, plan
    claude = tmp_path / 'claude'
    assert witness.record_files(claude) == (plan.record_path(claude).name, config.local_list(claude).name,
                                            config.OWN_RULES_FILE, packs.stamp_path(claude).name)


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
    assert 'changed tree:claude/skills: absent -> dir' in witness.changes(before, machine.snap(roots))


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


class _FakeKey:
    def __init__(self, values):
        self.values = values

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeWinreg:
    """Stands in for the stdlib winreg module: never the real registry."""
    HKEY_CURRENT_USER = 'current-user-handle'

    def __init__(self, keys, error=None):
        self.keys, self.error, self.opened = keys, error, []

    def OpenKey(self, root, sub_key, *args):
        self.opened.append((root, sub_key))
        if self.error is not None:
            raise self.error
        if sub_key not in self.keys:
            raise FileNotFoundError(2, 'missing')
        return _FakeKey(self.keys[sub_key])

    def QueryInfoKey(self, key):
        return 0, len(key.values), 0

    def EnumValue(self, key, index):
        return key.values[index]


def test_default_registry_reads_winreg_digests(monkeypatch):
    fake = FakeWinreg({'Environment': [('Path', SECRET, 2), ('Empty', '', 1), ('Number', 7, 4)]})
    monkeypatch.setitem(sys.modules, 'winreg', fake)
    values = witness.default_registry(r'HKCU\Environment', platform='win32')
    assert fake.opened == [('current-user-handle', 'Environment')]
    assert set(values) == {'Path', 'Empty', 'Number'}
    assert all(value.startswith('sha256:') and SECRET not in value for value in values.values())
    assert len(set(values.values())) == 3


def test_default_registry_missing_key_is_absent(monkeypatch):
    monkeypatch.setitem(sys.modules, 'winreg', FakeWinreg({}))
    assert witness.default_registry(r'HKCU\Software\Nowhere', platform='win32') == \
        {witness.REGISTRY_KEY_ABSENT: witness.ABSENT}


def test_default_registry_failure_raises(monkeypatch):
    monkeypatch.setitem(sys.modules, 'winreg', FakeWinreg({}, error=PermissionError(5, 'denied')))
    with pytest.raises(witness.WitnessError):
        witness.default_registry(r'HKCU\Environment', platform='win32')
    with pytest.raises(witness.WitnessError):
        witness.default_registry(r'HKLM\Software', platform='win32')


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


def test_settings_local_hashed(tmp_path):
    """M8: ~/.claude/settings.local.json is hashed like settings.json: a same-size edit is a change."""
    roots = make_roots(tmp_path)
    machine = Machine(tmp_path)
    (roots.claude / 'settings.local.json').write_text('{"a": 1}', encoding='utf-8')
    before = machine.snap(roots)
    (roots.claude / 'settings.local.json').write_text('{"a": 2}', encoding='utf-8')
    found = witness.changes(before, machine.snap(roots))
    assert len(found) == 1 and 'claude/settings.local.json' in found[0]
