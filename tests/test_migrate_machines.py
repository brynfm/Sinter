"""End-to-end migrate on real old installs (plan T14, spec R6, Acceptance M).

Each commit fixtures/migrate/README lists installs itself: a local clone in tmp, its own installer as a subprocess,
every root under tmp and the outside programs (`code`, `claude`, `agy`, `schtasks`) faked first on PATH, each logging
its argv; a child's registry writes (the old fonts) go to the same log, never the real registry. Then the clone is
pulled to this tree's commit (what a user's pull does to the checkout) and this tree's migrate, install and rollback
run on that home in process, their call-outs bound to the same fakes. The clone takes HEAD: a test refuses while files
are uncommitted outside tests/, docs/ and any nested `tests/` folder. Slow (a real old install per test): target
`migrate-machines`, full tier."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, installer_kwargs, load_installer
from old_home import BACKUP_STAMP, TOKENS_DB, OldHome, _sessions_db, build_old_home
from test_migrate_apply import FakeSessions
from test_migrate_plugins import FakeClaude
from sinterlib import antigravity, config, extensions, migrate_plan, migrate_plugins, migrate_quiet, migrate_rollback
from sinterlib import migrate_store
from sinterlib import status as statusing
from sinterlib.migrate_quiet import Proc
from sinterlib.proven import ORIGIN_GOOD
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_EXTENSION, NEW_INSTALLER, NEW_STATE, OLD_EXTENSION, OLD_FIRST_BACKUP_MARK,
    OLD_INSTALLER, OLD_MARKETPLACE, OLD_NOTICE_HOOK, OLD_PRODUCT, OLD_RETIRED_EXTENSIONS, OLD_STATE)

README = Path(__file__).resolve().parent / 'fixtures' / 'migrate' / 'README'
COMMIT_LINE = re.compile(r'^([0-9a-f]{40}) ([\w-]+):', re.MULTILINE)
NOW = datetime(2026, 12, 6, 12, 0, 0)
STAMP = '20261206-120000'
MACHINE = 'windows' if sys.platform == 'win32' else 'linux'  # a kind every listed commit ships
AG_MACHINE_FILE = 'harness/antigravity/machine-example.json'
REAL_FIND_INTERPRETER = antigravity.find_interpreter  # before the seams fixture fakes it
FAKED = ('code', 'claude', 'agy', 'schtasks')
# carry P5: names a child keeps from this process; TEMP stays real
CHILD_ENV_KEEP = ('PATHEXT', 'SystemRoot', 'SYSTEMROOT', 'COMSPEC', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL',
                  'PYTHON_BASIC_REPL', 'PYTHONIOENCODING')
OLD_INSTALL_SECONDS = 600
OLD_HARNESSES = (config.CLAUDE, config.ANTIGRAVITY)  # what an old (CIDE-era) home installed; never Codex
LINE = f'old install: run `{NEW_INSTALLER} migrate`'  # install's refusal on an old home (T13)
OWN_EXTENSIONS = (OLD_EXTENSION, NEW_EXTENSION, *OLD_RETIRED_EXTENSIONS)
OLD_PLAN_ITEM = re.compile(r'^  (add|replace|remove|edited|install|update|extra|retire)\s+(?:VS Code\s+|code-server\s+)?'
                           r'([^\s:(]+)')
ABSOLUTE_PATH = re.compile(r'(?<![\w/\\])[A-Za-z]:[\\/]|(?<![\w/\\:])[\\/]{2}(?=[^\s\\/])' if sys.platform == 'win32' else
                           r'(?<![^\s"\'=(\[,:])/(?=[^\s/])')
CLIMBS = re.compile(r'/\.\.(?=$|[/\s,;)\]])')  # a `..` segment: may leave the folder whatever the prefix

FAKE_TOOL = '''"""A faked outside program: logs its argv to calls.jsonl beside it; `code` keeps VS Code's own list of
installed extensions (<home>/.vscode/extensions/extensions.json) and each package's packed.json beside it, which
install's plan reads too."""
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

name, args = sys.argv[1], sys.argv[2:]
with open(Path(__file__).resolve().parent / 'calls.jsonl', 'a', encoding='utf-8') as log:
    print(json.dumps([name, *args]), file=log)
if name == 'agy':
    print('plugin valid')
if name != 'code':
    sys.exit(0)
listing = Path(os.environ.get('USERPROFILE') or os.environ['HOME']) / '.vscode' / 'extensions' / 'extensions.json'
entries = json.loads(listing.read_text(encoding='utf-8')) if listing.is_file() else []


def drop(wanted):
    for entry in entries:
        if entry['identifier']['id'].casefold() == wanted.casefold() and 'relativeLocation' in entry:
            shutil.rmtree(listing.parent / entry['relativeLocation'])
    entries[:] = [entry for entry in entries if entry['identifier']['id'].casefold() != wanted.casefold()]


if '--list-extensions' in args:
    for entry in entries:
        print(entry['identifier']['id'] + ('@' + entry['version'] if '--show-versions' in args else ''))
elif '--install-extension' in args:
    target = args[args.index('--install-extension') + 1]
    packed = None
    if target.endswith('.vsix'):
        with zipfile.ZipFile(target) as archive:
            package = json.loads(archive.read('extension/package.json'))
            if 'extension/packed.json' in archive.namelist():
                packed = archive.read('extension/packed.json')
        wanted, version = package['publisher'] + '.' + package['name'], package['version']
    else:
        wanted, _, version = target.partition('@')
    drop(wanted)
    entry = {'identifier': {'id': wanted}, 'version': version or '1.0.0'}
    if packed is not None:
        entry['relativeLocation'] = wanted + '-' + version
        folder = listing.parent / entry['relativeLocation']
        folder.mkdir(parents=True)
        (folder / 'packed.json').write_bytes(packed)
    entries.append(entry)
elif '--uninstall-extension' in args:
    drop(args[args.index('--uninstall-extension') + 1])
elif '--version' in args:
    print('1.99.0')
listing.parent.mkdir(parents=True, exist_ok=True)
listing.write_text(json.dumps(entries, indent=2), encoding='utf-8')
'''

# I1: the old extension installer (install.py, run by the old installer as `python install.py`, site on) registers its
# fonts in the real HKCU. Every child Python loads this from PYTHONPATH: a registry write opens a fake key and becomes a
# `winreg` line in the fakes' log; reads stay real.
REGISTRY_FAKE = '''"""Registry writes of this test's child processes: logged to LOG, never made."""
import json
import sys

LOG = {log!r}
WRITE_ACCESS = 0x0002 | 0x0004 | 0x0020 | 0x00010000 | 0x00040000 | 0x00080000  # set, create, link, delete, dac, owner


def _log(*args):
    with open(LOG, 'a', encoding='utf-8') as log:
        print(json.dumps(['winreg', *[str(arg) for arg in args]]), file=log)


if sys.platform == 'win32':
    import winreg

    class FakeKey:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def Close(self):
            pass

    def _path(key, sub_key):
        return (key.path if isinstance(key, FakeKey) else str(key)) + '\\\\' + (sub_key or '')

    def _create(key, sub_key, *args, **kwargs):
        _log('CreateKey', _path(key, sub_key))
        return FakeKey(_path(key, sub_key))

    real_open, real_open_ex = winreg.OpenKey, winreg.OpenKeyEx

    def _opener(real):
        def open_key(key, sub_key, reserved=0, access=winreg.KEY_READ):
            if isinstance(key, FakeKey) or access & WRITE_ACCESS:
                return FakeKey(_path(key, sub_key))
            return real(key, sub_key, reserved, access)
        return open_key

    def _set_value_ex(key, name, reserved, kind, value):
        _log('SetValueEx', key.path if isinstance(key, FakeKey) else key, name, value)

    def _set_value(key, sub_key, kind, value):
        _log('SetValue', _path(key, sub_key), value)

    def _delete(what):
        return lambda key, *args: _log(what, key.path if isinstance(key, FakeKey) else key, *args)

    real_close = winreg.CloseKey
    winreg.CloseKey = lambda key: None if isinstance(key, FakeKey) else real_close(key)
    winreg.CreateKey = winreg.CreateKeyEx = _create
    winreg.OpenKey, winreg.OpenKeyEx = _opener(real_open), _opener(real_open_ex)
    winreg.SetValueEx, winreg.SetValue = _set_value_ex, _set_value
    winreg.DeleteValue, winreg.DeleteKey, winreg.DeleteKeyEx = (
        _delete('DeleteValue'), _delete('DeleteKey'), _delete('DeleteKeyEx'))
'''
REGISTRY_FAKED = ('import sys, winreg; names = ("CreateKey", "CreateKeyEx", "OpenKey", "OpenKeyEx", "SetValue", '
                  '"SetValueEx", "DeleteValue", "DeleteKey", "DeleteKeyEx"); '
                  'real = [name for name in names if getattr(winreg, name).__module__ != "sitecustomize"]; '
                  'print("real winreg writers:", real); sys.exit(1 if real else 0)')
FONT_KEY = r'Software\Microsoft\Windows NT\CurrentVersion\Fonts'
OLD_FONTS = ('JetBrains Mono Regular (TrueType)', 'JetBrains Mono Bold (TrueType)')  # old install.py FONTS


def listed_commits() -> list[tuple[str, str]]:
    return [(label, commit) for commit, label in COMMIT_LINE.findall(README.read_text(encoding='utf-8'))]


COMMITS = listed_commits()


def _git(*args: str) -> str:
    done = subprocess.run(['git', *args], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, (args, done.stdout, done.stderr)
    return done.stdout.strip()


def target_inputs(root: Path) -> list[str]:
    """j419: the migrate-machines target's inputs in the test map: what the runner's record covers."""
    tests_map = json.loads((root / '.claude' / 'tests.json').read_text(encoding='utf-8'))
    inputs = next((target['inputs'] for target in tests_map['targets'] if target['name'] == 'migrate-machines'), None)
    assert inputs is not None, 'no migrate-machines target in .claude/tests.json'
    return inputs


def uncommitted_inputs(root: Path, inputs: list[str]) -> list[str]:
    """M6: input files whose working copy differs from HEAD, or new and not ignored. The clone checks out HEAD, so these
    would never reach it while the runner's record covers them. Only the target's inputs count (j419: the root
    CLAUDE.md, edited uncommitted by the user, is none). Not counted: tests (run from this tree), docs/ (never
    shipped; other sessions edit it), end-of-line-only changes."""
    globs = [f':(glob){pattern}' for pattern in inputs if not pattern.startswith('tests/')]
    outside_tests = ['--', *globs, ':(exclude)tests', ':(exclude)docs', ':(exclude,glob)**/tests/**']
    changed = [line.split('\t', 2)[2] for line in _git('-C', str(root), 'diff', '--numstat', 'HEAD', *outside_tests)
               .splitlines() if line and not line.startswith('0\t0\t')]
    new = _git('-C', str(root), 'ls-files', '--others', '--exclude-standard', *outside_tests).splitlines()
    return sorted(changed + new)


def _has_commit(commit: str) -> bool:
    return subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e', f'{commit}^{{commit}}'],
                          capture_output=True).returncode == 0


def _fake_path(folder: Path) -> str:
    """m9: the fakes first, then Python's folder, git's, and Windows' System32; nothing else of this machine's PATH."""
    parts = [folder, Path(sys.executable).parent, Path(shutil.which('git')).parent]
    if sys.platform == 'win32':
        parts.append(Path(os.environ['SystemRoot']) / 'System32')
    return os.pathsep.join(str(part) for part in parts)


def _write_fakes(folder: Path) -> None:
    folder.mkdir(parents=True)
    tool = folder / 'fake_tool.py'
    tool.write_text(FAKE_TOOL, encoding='utf-8')
    for name in FAKED:
        if sys.platform == 'win32':
            (folder / f'{name}.cmd').write_text(f'@"{sys.executable}" "{tool}" {name} %*', encoding='utf-8')
        else:
            shim = folder / name
            shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tool}" {name} "$@"\n', encoding='utf-8')
            shim.chmod(0o755)


@dataclass
class Machine:
    home: OldHome  # checkout = the clone: the old record's checkout, pulled later
    commit: str
    bin: Path
    child_env: dict[str, str]
    registry_before: dict[str, str] | None = None  # the real HKCU font list before the old installs (read only)

    @property
    def source(self) -> Path:
        return self.home.checkout

    def run(self, argv: list[str], cwd: Path | None = None, stdin: str = '') -> tuple[int, str]:
        done = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              env=self.child_env, cwd=cwd or self.source, input=stdin, timeout=OLD_INSTALL_SECONDS)
        return done.returncode, done.stdout + done.stderr

    def old(self, *argv: str) -> tuple[int, str]:
        """The installer in the clone, as it is checked out now."""
        return self.run([sys.executable, str(self.source / OLD_INSTALLER), *argv])

    def fake(self, name: str, *args: str) -> tuple[int, str]:
        return self.run([sys.executable, str(self.bin / 'fake_tool.py'), name, *args])

    def extensions(self) -> list[str]:
        code, out = self.fake('code', '--list-extensions')
        assert code == 0, out
        return sorted(out.split())

    def calls(self, name: str) -> list[list[str]]:
        log = self.bin / 'calls.jsonl'
        lines = log.read_text(encoding='utf-8').splitlines() if log.is_file() else []
        return [call[1:] for call in map(json.loads, lines) if call[0] == name]

    def prove(self, commit: str) -> None:
        """The canary installed `commit` cleanly: origin/good in the clone, so install's gate (D4) lets it through."""
        _git('-C', str(self.source), 'update-ref', ORIGIN_GOOD, commit)

    def pull(self) -> None:
        """A user's pull: the checkout the old record names now holds this tree's commit, proven."""
        head = _git('-C', str(ROOT), 'rev-parse', 'HEAD')
        _git('-C', str(self.source), 'checkout', '-q', '--detach', head)
        self.prove(head)


def _claude_code_registers(home: OldHome) -> None:
    """Claude Code's part of an old install (the old installer only writes settings): it registers the marketplace the
    settings name and installs each enabled plugin, through the same fake `claude plugin` migrate later meets."""
    claude = FakeClaude()
    env = dict(home.env)
    code, out = claude(['plugin', 'marketplace', 'add', (home.checkout / 'mods').as_posix()], env, None)
    assert code == 0, out
    settings = json.loads((home.claude / 'settings.json').read_text(encoding='utf-8'))
    for plugin_id, enabled in settings.get('enabledPlugins', {}).items():
        if plugin_id.endswith('@' + OLD_MARKETPLACE):
            assert claude(['plugin', 'install', plugin_id], env, None)[0] == 0
            if not enabled:
                assert claude(['plugin', 'disable', plugin_id], env, None)[0] == 0
            home.plugins[plugin_id.rsplit('@', 1)[0]] = bool(enabled)


def build_machine(base: Path, commit: str) -> Machine:
    """The old home `commit`'s own installer makes under `base`: both harnesses, VS Code present, the plugins Claude
    Code would register, one project whose sessions.db names a session the old way."""
    if not _has_commit(commit):
        pytest.skip(f'CANNOT RUN: commit {commit} is not in this clone (the shared repo has no old history)')
    source = base / 'src'
    common = _git('-C', str(ROOT), 'rev-parse', '--path-format=absolute', '--git-common-dir')
    # I4: never a write to the real .git; M1: --shared borrows its objects (alternates), nothing hard-linked
    _git('clone', '-q', '--shared', '--no-checkout', common, str(source))
    _git('-C', str(source), 'checkout', '-q', '--detach', commit)
    home_dir = base / 'home'
    home = OldHome(root=base, home=home_dir, claude=home_dir / '.claude', gemini=home_dir / '.gemini',
                   local=base / 'local', appdata=base / 'appdata', projects=base / 'projects', env={},
                   checkout=source, plugins={})
    home.env = {'USERPROFILE': str(home.home), 'HOME': str(home.home), 'CLAUDE_CONFIG_DIR': str(home.claude),
                'LOCALAPPDATA': str(home.local), 'APPDATA': str(home.appdata)}
    for folder in (home.claude, home.gemini, home.local, home.appdata, home.projects):
        folder.mkdir(parents=True, exist_ok=True)
    listing = home.home / '.vscode' / 'extensions' / 'extensions.json'
    listing.parent.mkdir(parents=True)
    listing.write_text('[]', encoding='utf-8')  # VS Code here, nothing installed yet
    _write_fakes(base / 'bin')
    site = base / 'site'
    site.mkdir()
    (site / 'sitecustomize.py').write_text(REGISTRY_FAKE.format(log=str(base / 'bin' / 'calls.jsonl')),
                                           encoding='utf-8')
    child_env: dict[str, str] = {}
    for name in CHILD_ENV_KEEP:
        if name in os.environ and name.casefold() not in {kept.casefold() for kept in child_env}:
            child_env[name] = os.environ[name]
    child_env.update(home.env, PATH=_fake_path(base / 'bin'), GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1',
                     PYTHONPATH=str(site))
    machine = Machine(home, commit, base / 'bin', child_env)
    if sys.platform == 'win32':  # before any old install: a child's registry writes go to the log
        code, out = machine.run([sys.executable, '-c', REGISTRY_FAKED])
        assert code == 0, out
    machine.prove(commit)
    # the kind's rules overflow Antigravity's limit: the list made for it, naming this machine's Python as a user would
    listed = json.loads((source / AG_MACHINE_FILE).read_text(encoding='utf-8'))
    antigravity_list = base / 'antigravity-machine.json'
    antigravity_list.write_text(json.dumps({**listed, 'python': 'python'}, indent=2), encoding='utf-8')
    # Antigravity first: its install says to run Claude's after it (Claude's copies the command prefix)
    for argv in (['--harness', config.ANTIGRAVITY, '--machine-file', str(antigravity_list)],
                 ['--harness', config.CLAUDE, '--machine', MACHINE]):
        code, out = machine.old('install', *argv, '--root', str(home.projects), '--apply')
        assert code == 0 and out.splitlines()[-1] == statusing.CHECK_PASS, out
    _claude_code_registers(home)
    _sessions_db(home.project)
    return machine


@pytest.fixture(autouse=True)
def seams(monkeypatch):
    """No outside program by default; old_machine binds each call-out to its fakes."""
    def never(*args, **kwargs):
        raise AssertionError(f'an outside call was made: {args}')

    monkeypatch.setattr(extensions, 'run_command', never)
    monkeypatch.setattr(extensions, 'code_command', never)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: 'python')
    monkeypatch.setattr(config, 'managed_folders', lambda: [])
    for module, name in ((migrate_plan, 'RUN_SESSIONS'), (migrate_plugins, 'RUN_CLAUDE'),
                         (migrate_quiet, 'LIST_PROCESSES'), (migrate_rollback, 'RUN_EDITOR')):
        monkeypatch.setattr(module, name, never)


def _load_extension_installer():
    """This tree's, never a machine's: its helper modules stay imported after that machine is deleted."""
    spec = importlib.util.spec_from_file_location('extension_installer', ROOT / extensions.INSTALLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _removed(base: Path) -> None:
    """M1: the machine's folder goes whole (a leftover = something under it a plain delete cannot remove)."""
    shutil.rmtree(base, ignore_errors=True)
    assert not base.exists(), f'left behind: {base}'


@pytest.fixture(params=[commit for _, commit in COMMITS], ids=[label for label, _ in COMMITS])
def old_machine(request, tmp_path, monkeypatch, font_registry) -> Machine:
    dirty = uncommitted_inputs(ROOT, target_inputs(ROOT))
    if dirty:  # M6: the run would test HEAD while its record names this tree
        pytest.fail(f'uncommitted outside tests/ (the clone checks out HEAD, never these): {dirty[:10]}; commit first',
                    pytrace=False)
    # under TEMP, never the runner's basetemp: its project slug holds the old name, which migrate --verify reports
    base = Path(tempfile.mkdtemp(prefix='old-machine-'))
    request.addfinalizer(lambda: _removed(base))
    registry_before = font_registry.values()
    # I1: no child wrote the real font list (checked before confine_roots' restore, which would hide a write)
    request.addfinalizer(lambda: _same(font_registry.values(), registry_before))
    machine = build_machine(base / 'machine', request.param)
    machine.registry_before = registry_before
    source = machine.source

    def run_command(command, timeout=None) -> int:
        words = [str(word) for word in command]
        if Path(words[0]).stem.casefold() == 'code':
            return machine.fake('code', *words[1:])[0]
        if any(Path(word).as_posix().endswith(extensions.INSTALLER) for word in words):  # builds, then hands it on
            vsix = base / 'sinter.vsix'
            _load_extension_installer().build_vsix((source / extensions.INSTALLER).parent, vsix)
            return machine.fake('code', '--install-extension', str(vsix))[0]
        raise AssertionError(f'an outside call was made: {words}')

    def run_editor(args, env) -> tuple[int, str]:
        return machine.fake(*args) if args[0] == 'code' else (127, f'{args[0]}: not found')

    monkeypatch.setenv('PATH', machine.child_env['PATH'])  # anything unfaked finds the fakes, never this machine's
    # I2: the old installs' children resolved `python` on this PATH; this tree's installs resolve it the same way, so
    # both sides write one interpreter into the hook command prefix
    monkeypatch.setattr(antigravity, 'find_interpreter', REAL_FIND_INTERPRETER)
    monkeypatch.setattr(extensions, 'run_command', run_command)
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: str(machine.bin / 'code'))
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])
    monkeypatch.setattr(migrate_plan, 'RUN_SESSIONS', FakeSessions())
    monkeypatch.setattr(migrate_plugins, 'RUN_CLAUDE', FakeClaude())
    monkeypatch.setattr(migrate_quiet, 'LIST_PROCESSES', lambda: [Proc(os.getpid(), 0, 'python.exe', 'python', None)])
    monkeypatch.setattr(migrate_rollback, 'RUN_EDITOR', run_editor)
    monkeypatch.setattr(migrate_plan, 'REAL_HOME', lambda: tmp_path / 'real' / 'home')
    monkeypatch.setattr(migrate_plan, 'FREE_DISK', lambda path: ('one volume', 1 << 50))
    monkeypatch.setattr(migrate_plan, 'FIND_CLAUDE', lambda env: machine.bin / 'claude')
    return machine


def _new(machine: Machine, *argv: str) -> tuple[int, str]:
    """This tree's installer, in process, on the machine's checkout."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = load_installer().main(list(argv), env=machine.home.env, now=NOW, python_ok=lambda command: True,
                                     **installer_kwargs(machine.source))
    return code, out.getvalue()


def _step_lines(out: str) -> dict[str, list[str]]:
    """The migrate plan's lines per step (`<step>: ...`)."""
    return {step: [line for line in out.splitlines() if line.startswith(f'{step}: ')] for step in migrate_plan.STEPS}


def _stamp_dir(machine: Machine) -> Path:
    return machine.home.claude / MIGRATION_DIR / STAMP


INSTALL_PENDING = re.compile(r'^  python "[^"]+" install(?: --harness (?P<harness>\S+))? --apply$')


def _migrate_install(machine: Machine, only=config.HARNESSES) -> None:
    """Pull, migrate --apply (the journal moved something), then this tree's install per harness in `only`, in the
    order migrate prints them: Check: pass."""
    machine.pull()
    code, out = _new(machine, 'migrate', '--apply', '--stamp', STAMP)
    assert code == 0, out
    assert migrate_store.CreatedList(_stamp_dir(machine)).paths(), out
    assert (machine.home.claude / NEW_STATE / MIGRATED_MARK).is_file(), out
    harnesses = [found['harness'] or config.CLAUDE for found in map(INSTALL_PENDING.match, out.splitlines()) if found]
    assert sorted(harnesses) == sorted(OLD_HARNESSES), out
    for harness in (harness for harness in harnesses if harness in only):
        argv = ['--machine', MACHINE] if harness == config.CLAUDE else ['--harness', harness]
        code, out = _new(machine, 'install', *argv, '--apply')
        assert code == 0 and out.splitlines()[-1] == statusing.CHECK_PASS, out


def _rollback(machine: Machine) -> str:
    code, out = _new(machine, 'migrate', '--rollback', STAMP, '--accept-loss')
    assert code == 0, out
    return out


LAST_CHECKOUT = re.compile(r'^  git -C "(?P<checkout>[^"]+)" checkout (?P<commit>\S+)$')
LAST_INSTALL = re.compile(r'^  python "(?P<installer>[^"]+)" install (?P<flags>.*?)(?P<note>   \(.*\))?$')


def _last_step(out: str) -> tuple[tuple[str, str], list[tuple[list[str], bool]]]:
    """Rollback's last step: (checkout, commit) and each install line as (flags, is a plan line)."""
    lines = out[out.index('last step:'):].splitlines()[1:]
    checkout = LAST_CHECKOUT.match(lines[0])
    assert checkout, lines
    installs = []
    for line in lines[1:]:
        found = LAST_INSTALL.match(line)
        assert found, line
        assert Path(found['installer']) == Path(checkout['checkout']) / OLD_INSTALLER, line
        installs.append((found['flags'].split(), '--apply' not in found['flags'].split()))
    return (checkout['checkout'], checkout['commit']), installs


def _plan_items(out: str) -> list[str]:
    """An old install plan's items; `extra` lines ignored."""
    found = [OLD_PLAN_ITEM.match(line) for line in out.splitlines()]
    return [f'{item[1]} {item[2]}' for item in found if item and item[1] != 'extra']


def _run_last_step(machine: Machine, out: str, checked_out=lambda: None) -> list[str]:
    """Runs the last step as printed: checkout (then `checked_out()`), then each install (plan lines checked: an
    Antigravity plan lists no item; Claude's lists only its extension moves). The applies' outputs, in order."""
    (checkout, commit), installs = _last_step(out)
    assert Path(checkout) == machine.source and commit == machine.commit
    code, said = machine.run(['git', '-C', checkout, 'checkout', '-q', '--detach', commit])
    assert code == 0, said
    checked_out()
    applied = []
    for flags, plan_only in installs:
        code, said = machine.old('install', *flags)
        assert code == 0, said
        if not plan_only:
            assert said.splitlines()[-1] == statusing.CHECK_PASS, said
            applied.append(said)
        elif config.ANTIGRAVITY in flags:
            assert 'Nothing to write.' in said and _plan_items(said) == [], said
        else:
            assert '--remove-extension' not in flags, flags  # the old installer refuses it without --apply
            assert set(_plan_items(said)) <= {f'install {OLD_EXTENSION}', f'update {OLD_EXTENSION}'}, said
    return applied


def _snapshot(home: OldHome) -> dict[str, tuple[str, float]]:
    """Every file under the machine's roots: sha256 of its bytes, its mtime."""
    found = {}
    for root in (home.home, home.local, home.appdata, home.projects):
        for path in root.rglob('*'):
            if path.is_file():
                found[str(path)] = (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime)
    return found


def _same(now, before) -> None:
    assert now == before


def _own_extensions(machine: Machine) -> list[str]:
    return [name for name in machine.extensions() if name.casefold() in {own.casefold() for own in OWN_EXTENSIONS}]


def _folded(path) -> str:
    """Compare form: forward slashes, no long-path prefix, case folded."""
    text = re.sub(r'^[\\/]{2}[?.][\\/](UNC[\\/])?', lambda found: '//' if found[1] else '', str(path), flags=re.I)
    return os.path.normpath(text).replace('\\', '/').casefold().rstrip('/')


def _outside(text: str, folder: Path) -> list[str]:
    """Absolute paths in the text outside the folder, or climbing out through `..`; a space under it splits none."""
    inside = [re.escape(_folded(place)) + r'(?=$|[/"\'\s,;)\]])' for place in (folder, folder.resolve())]
    found = []
    for match in ABSOLUTE_PATH.finditer(text):
        rest = text[match.start():]
        folded = re.match(r'[^"\'\n]*', rest.replace('\\', '/').casefold()).group()
        if CLIMBS.search(folded) or not any(re.match(prefix, folded) for prefix in inside):
            found.append(re.match(r'[^\s"\']+', rest).group())
    return found


# --- the builder against the real thing (C1) ---

def _usage_made(home: OldHome) -> list[str]:
    """What old_home builds that only use makes, never an install: a session's state, Pi and llama, the plugins' own
    data and options, Antigravity's plugin data, the editor's theme; `<claude>/<old>/machine.json` only with
    --machine-file."""
    state = home.claude / OLD_STATE
    plugins = home.claude / 'plugins'
    return [str(path) for path in (
        state / 'machine.json', state / 'handoffs', state / TOKENS_DB, state / 'tests', state / 'backup' / BACKUP_STAMP,
        home.local / OLD_STATE, plugins / 'store', plugins / 'data', home.gemini / 'antigravity' / 'plugin_data',
        home.appdata / 'Code')]


def test_old_home_builder_matches_real_install(old_machine, tmp_path):
    """C1: old_home's builder puts each thing an install makes where the real old installer does, with the same record
    keys; every top-level name the real install makes in a state folder, the builder makes too."""
    real = old_machine.home
    built = build_old_home(tmp_path / 'built')
    built.assert_old()
    usage = _usage_made(real)
    gaps = [gap for gap in real.missing()
            if not gap.startswith(tuple(usage)) and not gap.startswith(('machine.json: ', 'VS Code settings.json'))
            and ': pluginConfigs ' not in gap]
    assert gaps == []
    for parent in ('claude', 'gemini'):
        real_state, built_state = getattr(real, parent) / OLD_STATE, getattr(built, parent) / OLD_STATE
        assert (sorted(json.loads((real_state / 'installed.json').read_text(encoding='utf-8')))
                == sorted(json.loads((built_state / 'installed.json').read_text(encoding='utf-8')))), parent
        assert {child.name for child in real_state.iterdir()} <= {child.name for child in built_state.iterdir()}, parent
        assert list((real_state / 'backup').glob(f'*/{OLD_FIRST_BACKUP_MARK}')), parent
    # M5: Antigravity's install from its own list (--machine-file) records that list's machine name
    real_record, built_record = (json.loads((home.gemini / OLD_STATE / 'installed.json').read_text(encoding='utf-8'))
                                 for home in (real, built))
    assert built_record['machine'] == real_record['machine'], real_record['machine']


@pytest.mark.skipif(sys.platform != 'win32', reason='fonts are registered in the registry on Windows only')
def test_old_installs_write_no_real_registry(old_machine, font_registry):
    """I1: the old installs' font registrations (old install.py, a child of the old installer) reach the fakes' log,
    paths under the machine's local folder; the real HKCU font list is as it was (read only)."""
    written = {call[2]: call[3] for call in old_machine.calls('winreg')
               if call[0] == 'SetValueEx' and call[1].endswith('\\' + FONT_KEY)}
    assert sorted(written) == sorted(OLD_FONTS), old_machine.calls('winreg')
    assert all(Path(path).is_relative_to(old_machine.home.local) for path in written.values()), written
    assert font_registry.values() == old_machine.registry_before


def test_clone_holds_no_object_copies(old_machine):
    """M1: the clone borrows the real repository's objects (alternates): no file there is a hard link to a read-only
    object of the real .git, so the machine's folder is removed whole after the test."""
    objects = old_machine.source / '.git' / 'objects'
    files = sorted(path.relative_to(objects).as_posix() for path in objects.rglob('*') if path.is_file())
    assert files == ['info/alternates'], files[:5]


def test_uncommitted_inputs_listed(tmp_path):
    """M6: the clone holds committed files only: a changed or new file among the target's inputs is listed
    (old_machine then refuses); tests (run from this tree), docs/, files no input names (the root CLAUDE.md: j419)
    and an end-of-line-only change are not."""
    repo = tmp_path / 'repo'
    inputs = ['skills/**', 'tests/helpers.py', '.claude/tests.json']
    for path, text in (('skills/a.py', 'a\n'), ('skills/eol.py', 'e\n'), ('tests/t.py', 't\n'), ('docs/d.md', 'd\n'),
                       ('skills/s/tests/t.py', 's\n'), ('CLAUDE.md', 'c\n'), ('.claude/tests.json', '{}\n')):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_bytes(text.encode())
    identity = ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', '-c', 'core.autocrlf=true']
    _git('-C', str(repo), 'init', '-q')
    _git('-C', str(repo), *identity, 'add', '-A')
    _git('-C', str(repo), *identity, 'commit', '-q', '-m', 'one')
    _git('-C', str(repo), 'config', 'core.autocrlf', 'true')  # this tmp repo only: a checkout's CRLF copies
    assert uncommitted_inputs(repo, inputs) == []
    (repo / 'skills' / 'eol.py').write_bytes(b'e\r\n')
    (repo / 'skills' / 'a.py').write_text('changed\n', encoding='utf-8')
    (repo / 'skills' / 'new.py').write_text('new\n', encoding='utf-8')
    (repo / 'tests' / 't.py').write_text('changed\n', encoding='utf-8')
    (repo / 'docs' / 'd.md').write_text('changed\n', encoding='utf-8')
    (repo / 'skills' / 's' / 'tests' / 't.py').write_text('changed\n', encoding='utf-8')
    (repo / 'CLAUDE.md').write_text('changed\n', encoding='utf-8')
    (repo / 'notes.txt').write_text('new\n', encoding='utf-8')
    (repo / '.claude' / 'tests.json').write_text('{"targets": []}\n', encoding='utf-8')
    assert uncommitted_inputs(repo, inputs) == ['.claude/tests.json', 'skills/a.py', 'skills/new.py']


def test_migrate_inputs_come_from_the_test_map():
    """j419: the dirty check reads the migrate-machines target's inputs, so it covers what the run's record covers."""
    inputs = target_inputs(ROOT)
    assert 'sinterlib/**' in inputs and 'skills/**' in inputs and 'CLAUDE.md' not in inputs


# --- per commit: migrate on the real old home ---

def test_plan_shows_every_step(old_machine):
    old_machine.pull()
    code, out = _new(old_machine, 'migrate')
    assert code == 0, out
    for step, lines in _step_lines(out).items():
        assert lines, f'{step}: no line\n{out}'
        assert not any(word in line for line in lines for word in ('skipped', 'nothing to rename', 'no session name')), \
            out


def test_plan_names_every_write_path_absolute(old_machine):
    """R2-C1 d: every write line names its paths absolute, under the machine's folder, each
    after a space, quote or `=` (carry 2: glued after a colon, the scrape would skip it)."""
    old_machine.pull()
    code, out = _new(old_machine, 'migrate')
    assert code == 0, out
    assert _outside(out, old_machine.home.root) == []
    writes = [line for line in out.splitlines() if line.startswith(('saved: ', *(f'{step}: ' for step in
                                                                                  migrate_plan.STEPS)))]
    assert writes
    for line in writes:
        starts = [found.start() for found in ABSOLUTE_PATH.finditer(line)]
        assert starts, line
        assert all(line[start - 1] in ' "\'=' for start in starts), line


def test_apply_then_install_passes(old_machine):
    """I2: the two installs in the order migrate prints them, then `migrate --verify` (window step F7) passes: one
    interpreter on both sides, so neither install leaves the other's command prefix stale."""
    _migrate_install(old_machine)
    code, out = _new(old_machine, 'migrate', '--verify')
    assert code == 0 and out.splitlines()[-1] == 'verify: pass', out
    matches = statusing.format_status({name: [] for name in statusing.LISTS})[0]
    for argv in ([], ['--harness', config.ANTIGRAVITY]):  # M4: both harnesses, nothing to do
        code, out = _new(old_machine, 'status', *argv)
        *_, said, main_tool = out.splitlines()
        assert code == 0 and said == matches, (argv, out)
        assert main_tool.startswith('Main tool: Claude Code. Also here: Antigravity. '), (argv, out)


def test_apply_install_rollback_original(old_machine):
    """Acceptance M on a real install, both harnesses (rev 4.2 I-4): after apply, both installs and rollback the saved
    set is back (bytes, mtimes; SQLite by CONTENT_HASH), created paths and new state folders gone, the old rollback
    plan as before; the last step's Antigravity plan is empty and the editor ends with the old extension only."""
    machine = old_machine
    before = _snapshot(machine.home)
    extensions_before = machine.extensions()
    rollback_plan = machine.old('rollback')
    _migrate_install(machine)
    stamp_dir = _stamp_dir(machine)
    saved = migrate_store.read_saved(stamp_dir)
    created = migrate_store.CreatedList(stamp_dir).paths()
    new_dirs = migrate_store.NewDirs(stamp_dir).paths()
    assert saved.files and created and new_dirs
    out = _rollback(machine)
    for path, entry in saved.files.items():
        if not entry.present:
            assert not Path(path).exists(), path
        elif entry.sqlite:
            assert migrate_store.CONTENT_HASH(Path(path)) == entry.sha256, path
        else:
            now = Path(path)
            assert (hashlib.sha256(now.read_bytes()).hexdigest(), now.stat().st_mtime) == before[path], path
    assert [path for path in created if path.exists()] == []
    assert [path for path in new_dirs if path.exists()] == []
    _run_last_step(machine, out, lambda: _same(machine.old('rollback'), rollback_plan))
    assert _own_extensions(machine) == [OLD_EXTENSION]
    assert machine.extensions() == extensions_before


def test_last_step_without_flag_when_new_extension_absent(old_machine):
    """Moved from T10: the editor does not list the new extension (removed by hand): the last step has no
    --remove-extension, and it passes."""
    machine = old_machine
    _migrate_install(machine, [config.CLAUDE])
    assert machine.fake('code', '--uninstall-extension', NEW_EXTENSION)[0] == 0
    out = _rollback(machine)
    assert '--remove-extension' not in out[out.index('last step:'):], out
    _run_last_step(machine, out)
    assert _own_extensions(machine) == [OLD_EXTENSION]


def test_last_step_with_flag_when_new_extension_listed(old_machine):
    machine = old_machine
    _migrate_install(machine, [config.CLAUDE])
    assert NEW_EXTENSION in machine.extensions() and OLD_EXTENSION not in machine.extensions()
    out = _rollback(machine)
    (_, _), installs = _last_step(out)
    claude = [flags for flags, plan_only in installs if config.ANTIGRAVITY not in flags and not plan_only]
    assert claude and all('--remove-extension' in flags and flags[flags.index('--remove-extension') + 1] == NEW_EXTENSION
                          for flags in claude), out
    _run_last_step(machine, out)
    assert _own_extensions(machine) == [OLD_EXTENSION]


def _resolved(machine: Machine, folder: Path, module: str) -> Path:
    """`module.state_dir(<claude>)` as the pulled tree's own script computes it, in a child process."""
    code = (f'import sys; from pathlib import Path; sys.path.insert(0, {str(folder)!r}); import {module}; '
            f'print({module}.state_dir(Path({str(machine.home.claude)!r})))')
    status, out = machine.run([sys.executable, '-c', code])
    assert status == 0, out
    return Path(out.strip())


def _old_notice(machine: Machine) -> str:
    """The installed notice copy's line (old status.brief: `<product>: <counts>. Run: <installer> status`), run as
    the old hook runs it (-I, the record's checkout) but with no time limit; stderr must stay empty."""
    notices = list((machine.home.claude / OLD_STATE / 'notice').glob('*/notice.py'))
    assert len(notices) == 1, notices
    done = subprocess.run([sys.executable, '-I', str(notices[0]), str(machine.source)], capture_output=True, text=True,
                          encoding='utf-8', errors='replace', env=machine.child_env, cwd=machine.home.home,
                          timeout=OLD_INSTALL_SECONDS)
    assert done.returncode == 0 and done.stderr == '', done
    assert done.stdout.strip().endswith(f'Run: {OLD_INSTALLER} status'), done
    return done.stdout.strip()


def test_pulled_unmigrated_machine_plans_migrate(old_machine):
    """Plan check 5: pulled, not migrated. The installed notice hook keeps working; the pulled tree's testing.py and
    sessions.py read the old folder; install refuses naming migrate; migrate plans every step; nothing made
    `<claude>/<new>/` beyond tests/, nor a new folder under ~/.gemini or the local data folder."""
    machine = old_machine
    home = machine.home
    machine.pull()
    code, out = machine.run([sys.executable, str(home.claude / 'hooks' / OLD_NOTICE_HOOK)], cwd=home.home, stdin='{}')
    assert code == 0, out
    # I2: the hook hides every failure and drops a slow answer; its notice copy, run as the hook runs it but with no
    # time limit, names the pulled checkout's difference from the record
    assert _old_notice(machine).startswith(f'{OLD_PRODUCT}: ')
    skills = machine.source / 'skills'
    assert _resolved(machine, skills / 'testing' / 'skill', 'testing') == home.claude / OLD_STATE
    assert _resolved(machine, skills / 'sessions' / 'skill', 'sessions_state') == home.claude / OLD_STATE
    for argv in (['--machine', MACHINE], ['--harness', config.ANTIGRAVITY]):
        code, out = _new(machine, 'install', *argv, '--apply')
        assert code == 1 and LINE in out, out
    code, out = _new(machine, 'migrate')
    assert code == 0 and all(_step_lines(out).values()), out
    new = home.claude / NEW_STATE
    assert not new.exists() or [child.name for child in new.iterdir()] == ['tests']
    assert not (home.gemini / NEW_STATE).exists() and not (home.local / NEW_STATE).exists()
    assert not (home.claude / MIGRATION_DIR).exists()


