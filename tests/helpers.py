"""A fake Sinter folder and a fake home with its Claude config dir, for every sinter test."""
import contextlib
import importlib.util
import io
import functools
import json
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
INSTALLER_FILE = 'sinter.py'  # the installer at the checkout root; the rename makes it sinter.py
INSTALLER_MODULE = 'installer_by_path'  # its module name here: never the file's stem (R2-I9)


def load_installer(root: Path = ROOT) -> types.ModuleType:
    """The installer loaded from its file, never `import`ed: files in the rename map's `import_only` globs reach it
    only through here, so they hold no installer module name (R2-I9)."""
    spec = importlib.util.spec_from_file_location(INSTALLER_MODULE, root / INSTALLER_FILE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[INSTALLER_MODULE] = module  # dataclasses and pickling look a module up by name
    spec.loader.exec_module(module)
    return module


@functools.cache
def installer() -> types.ModuleType:
    """The installer loaded once by path and shared, as one `import` would be (m5: tests never import it by name;
    a monkeypatch on it reaches World.run)."""
    return load_installer()


def installer_kwargs(checkout: Path) -> dict[str, Path]:
    """The installer main()'s checkout keyword, for `import_only` files (R2-I9; the rename renames the key)."""
    return {'sinter_dir': checkout}


def confined_exists(root: Path):
    """A location `exists` probe: the real disk below `root` only; anything above it (real parents, home) is False."""
    base = os.path.normcase(os.path.abspath(root)).rstrip(os.sep)
    real_lexists = os.path.lexists  # taken now: a test may guard os.path.lexists later

    def exists(text: str) -> bool:
        here = os.path.normcase(os.path.abspath(text))
        return (here == base or here.startswith(base + os.sep)) and real_lexists(text)
    return exists


def env_prefixes() -> tuple[str, str]:
    """The product's env-variable prefixes, old then new: test confinement clears root-moving variables under both."""
    from sinterlib.old_names import NEW_ENV_PREFIX, OLD_ENV_PREFIX  # here: only confined test modules need them
    return OLD_ENV_PREFIX, NEW_ENV_PREFIX


def working_python3(folder: Path) -> None:
    """A `python3` that runs, in `folder` (a PATH of only it; j172 D1 checks it). Windows: a copy of the base
    interpreter (a venv's python.exe is a launcher) with its folder's DLLs; POSIX: a link. Probed once: a copy that
    does not print 1 (Store Python, no PythonCore registry entry: uv, pyenv-win) skips the test (review M4)."""
    import os
    import shutil
    import subprocess
    import pytest
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        base = Path(getattr(sys, '_base_executable', '') or sys.executable)
        target = folder / 'python3.exe'
        shutil.copy2(base, target)
        for dll in base.parent.glob('*.dll'):
            shutil.copy2(dll, folder / dll.name)
    else:
        target = folder / 'python3'
        os.symlink(sys.executable, target)
    env = {'PATH': str(folder), **({'SYSTEMROOT': os.environ['SYSTEMROOT']} if 'SYSTEMROOT' in os.environ else {})}
    try:
        done = subprocess.run([str(target), '-c', 'print(1)'], env=env, capture_output=True, timeout=30)
        runs = done.stdout.strip() == b'1'
    except (OSError, subprocess.SubprocessError):
        runs = False
    if not runs:
        pytest.skip(f'a copy of this Python does not run from a bare folder ({base if os.name == "nt" else target})')


class World:
    def __init__(self, tmp: Path, home_name: str = 'home', sinter_name: str = 'Sinter'):
        self.sinter = tmp / sinter_name
        self.home = tmp / home_name
        self.claude = self.home / '.claude'
        self.env = {'USERPROFILE': str(self.home), 'HOME': str(self.home)}
        self.claude.mkdir(parents=True)
        self.machine({'system': 'windows', 'root': '{home}/dev', 'python': 'python', 'skills': [],
                      'third_party': [], 'rules': ['one'], 'settings': {}})
        self.shared({})
        self.sinter_file('rules/one.md', '# One\n\nText.\n')

    def _write(self, path: Path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
        return path

    def sinter_file(self, rel, data):
        return self._write(self.sinter / rel, data)

    def live_file(self, rel, data):
        return self._write(self.claude / rel, data)

    def live_bytes(self, rel):
        path = self.claude / rel
        return path.read_bytes() if path.is_file() else None

    def machine(self, data, name='home'):
        self.sinter_file(f'machines/{name}.json', json.dumps(data))

    def shared(self, data):
        self.sinter_file('settings/shared.json', json.dumps(data))

    def settings(self, data=None):
        path = self.claude / 'settings.json'
        if data is None:
            return json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else None
        self._write(path, json.dumps(data, indent=2))

    def run(self, *argv, python_ok=True, now=None):
        sinter = installer()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sinter.main(list(argv), env=self.env, sinter_dir=self.sinter, now=now,
                             python_ok=lambda command: python_ok)
        return code, out.getvalue()
