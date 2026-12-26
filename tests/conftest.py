"""Confinement for the rename and migrate test modules (plan Global Constraints).

Modules whose file name starts with CONFINED_PREFIXES run with every home root (ROOT_VARIABLES) under a temp folder,
Path.home there, the programs in REFUSED_PROGRAMS refused, and the HKCU font list put back exactly as it was (the
extension installer writes there every run; HKCU is no env root: R2-I2). TEMP, TMP and TMPDIR stay as they are.
Every other module runs as before. This file holds no product name token: the rename leaves it unchanged.
"""
from __future__ import annotations

import contextlib
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import helpers  # noqa: F401  (puts the repo root on sys.path)
import shared_console

CONFINED_PREFIXES = ('test_migrate', 'test_old_names', 'test_stub', 'test_rehearsal_seam',
                     'test_publish_scanner', 'test_publish_repo', 'test_publish_metadata',
                     'test_update', 'test_profile_tier')
ROOT_VARIABLES = ('CLAUDE_CONFIG_DIR', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
REFUSED_PROGRAMS = frozenset({'claude', 'code', 'code-insiders', 'agy', 'antigravity', 'schtasks'})
SHELLS = frozenset({'cmd', 'powershell', 'pwsh', 'sh', 'bash', 'zsh', 'dash'})  # their arguments are command text
LAUNCHERS = frozenset({'env', 'npx', 'nohup', 'sudo'})  # each runs a program an argument names (review T1-N2)
# os functions that start a program without Popen -> index of their program path (argv follows it); os.spawnl and
# os.execl* reach these through os's own globals
OS_LAUNCHES = {'spawnv': 1, 'spawnve': 1, 'spawnvp': 1, 'spawnvpe': 1, 'execv': 0, 'execve': 0, 'execvp': 0,
               'execvpe': 0, 'posix_spawn': 0, 'posix_spawnp': 0}
TOOL_WORDS = re.compile(r'(?<![\w.-])(?:' + '|'.join(sorted(map(re.escape, REFUSED_PROGRAMS), key=len, reverse=True))
                        + r')(?=\.(?:exe|cmd|bat|com|ps1)\b|[^\w./\\-]|$)')
# After a product env prefix (helpers.env_prefixes(), old and new): each names a state file or folder in the shipped
# code, so a developer shell's value would point confined code at the real place. XDG_* too, off Windows.
ROOT_MOVING_NAMES = ('ACCOUNTS', 'AG_STATE', 'BACKUP_MACHINE', 'DESIGN_SYSTEMS_SHIPPED', 'PI_GUARD_CONFIG', 'PI_STATE',
                     'TESTS_DIR')
FONT_KEY = r'Software\Microsoft\Windows NT\CurrentVersion\Fonts'


shared_console.share_console()


class RefusedProgram(RuntimeError):
    """A confined test started a program that would reach the real machine: fake its seam instead."""


class _WindowsFonts:
    """HKCU's per-user font list through winreg; types kept from the last read for a restore."""

    def __init__(self) -> None:
        import winreg
        self._winreg = winreg
        self._types: dict[str, int] = {}

    def values(self) -> dict[str, str]:
        winreg = self._winreg
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, FONT_KEY, 0, winreg.KEY_READ)
        except FileNotFoundError:
            return {}
        found: dict[str, str] = {}
        with key:
            index = 0
            while True:
                try:
                    name, data, kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                found[name] = data
                self._types[name] = kind
                index += 1
        return found

    def set(self, name: str, data: str) -> None:
        winreg = self._winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, FONT_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, self._types.get(name, winreg.REG_SZ), data)

    def delete(self, name: str) -> None:
        winreg = self._winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, FONT_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)


class _NoFonts:
    """Off Windows: no per-user font registry to keep."""

    def values(self) -> dict[str, str]:
        return {}

    def set(self, name: str, data: str) -> None:
        pass

    def delete(self, name: str) -> None:
        pass


FONT_REGISTRY = _WindowsFonts() if sys.platform == 'win32' else _NoFonts()  # seam: values(), set(), delete()


@contextlib.contextmanager
def font_registry_kept(registry) -> Iterator[dict[str, str]]:
    """Saves every value of `registry`; afterwards deletes added ones, resets changed or removed ones, and asserts the
    exact saved set is back."""
    saved = registry.values()
    try:
        yield dict(saved)
    finally:
        now = registry.values()
        for name in now.keys() - saved.keys():
            registry.delete(name)
        for name, data in saved.items():
            if now.get(name) != data:
                registry.set(name, data)
        assert registry.values() == saved, 'the font registry was not put back exactly'


def _split(command: str) -> list[str]:
    try:
        parts = shlex.split(command, posix=os.name != 'nt')
    except ValueError:
        parts = command.split()
    return [part.strip('"\'') for part in parts]


def _stem(program: str) -> str:
    name = program.replace('\\', '/').rstrip('/').rsplit('/', 1)[-1]
    return os.path.splitext(name)[0].casefold()


def command_words(text: str) -> list[str]:
    """Listed programs named as a word in command text, case-folded: `code`, `Code.exe`, `C:/x/claude.exe`; never a
    folder (`.claude/`, `/code/`) or a longer word (`claude-notes`)."""
    return TOOL_WORDS.findall(text.casefold())


def refused_programs(args, executable=None) -> list[str]:
    """The listed programs a Popen call would reach: the executable's and first argument's stems; every word of a
    command string (shell=True, a Windows command line); a shell's arguments (bash -lc, cmd /c start, -Command)."""
    if isinstance(args, (str, bytes, os.PathLike)):
        text = os.fsdecode(args)
        parts, commands = _split(text), [text]
    else:
        parts = [os.fsdecode(part) for part in args]
        commands = [' '.join(parts[1:])] if parts and _stem(parts[0]) in SHELLS else []
    stems = ([_stem(os.fsdecode(executable))] if executable else []) + ([_stem(parts[0])] if parts else [])
    if parts and _stem(parts[0]) in LAUNCHERS:  # `env X=1 claude`, `npx code`: every argument's stem
        stems += [_stem(part) for part in parts[1:]]
    return [stem for stem in stems if stem in REFUSED_PROGRAMS] + [word for text in commands
                                                                    for word in command_words(text)]


def _refuse(refused: list[str], what) -> None:
    if refused:
        raise RefusedProgram(f'confined test: {refused[0]} refused (fake its seam): {what!r}')


def _guarded(original):
    def execute_child(self, args, executable, *rest, **named):
        _refuse(refused_programs(args, executable), args)
        return original(self, args, executable, *rest, **named)
    return execute_child


def _guarded_launch(original, path_index: int):
    def launch(*args, **named):
        path, argv = args[path_index], args[path_index + 1] if len(args) > path_index + 1 else ()
        _refuse(refused_programs([os.fsdecode(part) for part in argv], path), (path, argv))
        return original(*args, **named)
    return launch


def _guarded_system(original):
    def system(command):
        _refuse(command_words(os.fsdecode(command)), command)
        return original(command)
    return system


def _guarded_startfile(original):
    def startfile(*args, **named):
        text = ' '.join(os.fsdecode(value) for value in (*args, *named.values())
                        if isinstance(value, (str, bytes, os.PathLike)))
        _refuse(command_words(text), text)
        return original(*args, **named)
    return startfile


@dataclass
class ConfinedRoots:
    base: Path  # the temp folder every root sits under
    home: Path
    env: dict[str, str] = field(default_factory=dict)  # each ROOT_VARIABLES name -> its temp path
    cleared: tuple[str, ...] = ()  # root-moving variables removed (or made sure absent)


@contextlib.contextmanager
def confined(monkeypatch, base: Path, registry, env_prefixes: tuple[str, ...],
             platform: str = sys.platform) -> Iterator[ConfinedRoots]:
    """Every root under `base`, root-moving variables cleared, the programs guard on, `registry` kept exactly."""
    home = base / 'home'
    paths = {'CLAUDE_CONFIG_DIR': home / '.claude', 'USERPROFILE': home, 'HOME': home,
             'LOCALAPPDATA': base / 'local', 'APPDATA': base / 'appdata'}
    for name, path in paths.items():
        path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(path))
    cleared = [prefix + name for prefix in env_prefixes for name in ROOT_MOVING_NAMES]
    if platform != 'win32':
        cleared += [name for name in os.environ if name.startswith('XDG_')]
    for name in cleared:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    monkeypatch.setattr(subprocess.Popen, '_execute_child', _guarded(subprocess.Popen._execute_child))
    monkeypatch.setattr(os, 'system', _guarded_system(os.system))
    for name, path_index in OS_LAUNCHES.items():
        if hasattr(os, name):
            monkeypatch.setattr(os, name, _guarded_launch(getattr(os, name), path_index))
    if hasattr(os, 'startfile'):
        monkeypatch.setattr(os, 'startfile', _guarded_startfile(os.startfile))
    with font_registry_kept(registry):
        yield ConfinedRoots(base, home, {name: str(path) for name, path in paths.items()}, tuple(cleared))


@pytest.fixture
def font_registry():
    """The registry confine_roots keeps: HKCU's font list (a test module may override this fixture with a fake)."""
    return FONT_REGISTRY


@pytest.fixture(autouse=True)
def confine_roots(request, monkeypatch, tmp_path_factory, font_registry):
    """Confined modules only (CONFINED_PREFIXES); every other test sees None and runs as before."""
    if not request.path.name.startswith(CONFINED_PREFIXES):
        yield None
        return
    from helpers import env_prefixes  # here: only confined modules read the product's prefixes
    with confined(monkeypatch, tmp_path_factory.mktemp('confined'), font_registry, env_prefixes()) as roots:
        yield roots


# A test file that names git's housekeeping or a variable git reads (not who commits, nor where configuration lies).
READS_GIT_SETTINGS = re.compile(
    r'maintenance|gc\.auto|auto-gc|\bGIT_(?!CONFIG_GLOBAL|CONFIG_NOSYSTEM|AUTHOR_|COMMITTER_|CEILING_)[A-Z]')


@pytest.fixture(scope='module', autouse=True)
def no_git_housekeeping(request):
    """git starts itself once more after each commit, fetch and merge to look for housekeeping: none in a small
    repository. A test file that names those settings or git's variables has git as it is."""
    with pytest.MonkeyPatch.context() as patch:
        if not READS_GIT_SETTINGS.search(request.path.read_text(encoding='utf-8-sig')):
            given = int(os.environ.get('GIT_CONFIG_COUNT') or 0)  # a worker's own settings stay
            entry = {'COUNT': str(given + 1), f'KEY_{given}': 'maintenance.auto', f'VALUE_{given}': 'false'}
            for name, value in entry.items():
                patch.setenv(f'GIT_CONFIG_{name}', value)
        yield


@pytest.fixture(autouse=True)
def no_harness_session_ids(monkeypatch):
    """The chat running the tests: its harness id never reaches any test (a test that needs one sets it)."""
    for key in ('CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'PI_SESSION_ID',
                'ANTIGRAVITY_CONVERSATION_ID'):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def test_turn_folder(monkeypatch, tmp_path_factory):
    """A runner started by a test never takes, or inherits, the machine's test turn."""
    monkeypatch.setenv('SINTER_TEST_QUEUE_DIR', str(tmp_path_factory.getbasetemp() / 'test-queue'))
    monkeypatch.delenv('SINTER_TEST_TURN', raising=False)
    monkeypatch.setenv('SINTER_TEST_SLOTS', '1')  # one heavy run at a time, whatever this machine's slots
    for name in ('SINTER_TEST_WORKERS', 'SINTER_TEST_RESERVE_THREADS'):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def confinement():
    """`confined` itself, for a test that drives it with planted variables or a fake registry."""
    return confined


@pytest.fixture(autouse=True)
def fictional_high_water_profile(monkeypatch, tmp_path_factory):
    """OS-backed high-water roots bypass HOME and USERPROFILE. Keep installer tests off the real profile."""
    from sinterlib import placeholders
    def profile():
        return tmp_path_factory.getbasetemp() / 'fictional-profile'
    monkeypatch.setattr(placeholders, 'PROFILE_DIR', profile)
    monkeypatch.setattr(placeholders, 'PASSWD_HOME', profile)


@pytest.fixture(autouse=True)
def no_defender_probe(monkeypatch):
    """j548: an install plan never starts PowerShell in a test; a test passes its own runner (devmachine seams)."""
    from sinterlib import devmachine
    monkeypatch.setattr(devmachine, 'run_powershell', lambda args: None)


@pytest.fixture(autouse=True)
def no_real_codex(monkeypatch):
    """No test finds or starts this machine's codex: an install's apply would. A test sets its own two."""
    from sinterlib import codex_mcp

    def refused(argv, **options):
        raise RefusedProgram(f'codex: {argv}')
    monkeypatch.setattr(codex_mcp, 'program', lambda: None)
    monkeypatch.setattr(codex_mcp, 'run_codex', refused)


@pytest.fixture(autouse=True)
def no_real_project_store(monkeypatch, tmp_path_factory):
    """j727: rollback and restore-stores look for the current folder's session store; in a test that folder is a temp
    one, never the checkout's or a real project's."""
    from sinterlib import store_scan
    monkeypatch.setattr(store_scan, 'CWD', lambda: tmp_path_factory.getbasetemp() / 'no-project')
