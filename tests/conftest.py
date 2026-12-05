"""Confinement for the rename and migrate test modules (plan Global Constraints).

Modules whose file name starts with CONFINED_PREFIXES run with every home root (ROOT_VARIABLES) under a temp folder,
Path.home there, the programs in REFUSED_PROGRAMS refused, and the HKCU font list put back exactly as it was (the
extension installer writes there every run; HKCU is no env root: R2-I2). TEMP, TMP and TMPDIR stay as they are.
Every other module runs as before. This file holds no product name token: the rename leaves it unchanged.
"""
from __future__ import annotations

import contextlib
import os
import shlex
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

CONFINED_PREFIXES = ('test_migrate', 'test_rename_map', 'test_old_names', 'test_stub', 'test_window_')
ROOT_VARIABLES = ('CLAUDE_CONFIG_DIR', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
REFUSED_PROGRAMS = frozenset({'claude', 'code', 'code-insiders', 'agy', 'antigravity', 'schtasks'})
SHELLS = frozenset({'cmd', 'powershell', 'pwsh', 'sh', 'bash'})  # their command argument is checked too
SHELL_COMMAND_FLAGS = frozenset({'/c', '/k', '-c', '-command'})
FONT_KEY = r'Software\Microsoft\Windows NT\CurrentVersion\Fonts'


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


def program_stems(args, executable=None) -> list[str]:
    """The program a Popen call starts, case-folded stems: the executable, the first argument, and for a shell the
    command after its /c, -c or -Command flag."""
    if isinstance(args, (str, bytes, os.PathLike)):
        parts = _split(os.fsdecode(args))
    else:
        parts = [os.fsdecode(part) for part in args]
    stems = [_stem(os.fsdecode(executable))] if executable else []
    if parts:
        stems.append(_stem(parts[0]))
        if _stem(parts[0]) in SHELLS:
            for position, part in enumerate(parts[1:-1], start=1):
                if part.casefold() in SHELL_COMMAND_FLAGS:
                    inner = _split(' '.join(parts[position + 1:]))
                    if inner:
                        stems.append(_stem(inner[0]))
                    break
    return stems


def _guarded(original):
    def execute_child(self, args, executable, *rest, **named):
        refused = [stem for stem in program_stems(args, executable) if stem in REFUSED_PROGRAMS]
        if refused:
            raise RefusedProgram(f'confined test: {refused[0]} refused (fake its seam): {args!r}')
        return original(self, args, executable, *rest, **named)
    return execute_child


@dataclass
class ConfinedRoots:
    base: Path  # the temp folder every root sits under
    home: Path
    env: dict[str, str] = field(default_factory=dict)  # each ROOT_VARIABLES name -> its temp path


@pytest.fixture(autouse=True)
def confine_roots(request, monkeypatch, tmp_path_factory):
    """Confined modules only (CONFINED_PREFIXES); every other test sees None and runs as before."""
    if not request.path.name.startswith(CONFINED_PREFIXES):
        yield None
        return
    base = tmp_path_factory.mktemp('confined')
    home = base / 'home'
    paths = {'CLAUDE_CONFIG_DIR': home / '.claude', 'USERPROFILE': home, 'HOME': home,
             'LOCALAPPDATA': base / 'local', 'APPDATA': base / 'appdata'}
    for name, path in paths.items():
        path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(path))
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    monkeypatch.setattr(subprocess.Popen, '_execute_child', _guarded(subprocess.Popen._execute_child))
    with font_registry_kept(FONT_REGISTRY):
        yield ConfinedRoots(base, home, {name: str(path) for name, path in paths.items()})


@pytest.fixture
def fonts_kept():
    """The confinement's font guard, for a test that hands it a fake registry."""
    return font_registry_kept
