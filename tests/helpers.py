"""A fake Sinter folder and a fake home with its Claude config dir, for every sinter test."""
import contextlib
import importlib.util
import io
import functools
import json
import os
import re
import subprocess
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


@contextlib.contextmanager
def held(monkeypatch, path: Path):
    """`path` as another program holds it: it is there, and every read of it is refused."""
    with monkeypatch.context() as patch:
        for name in ('read_bytes', 'read_text'):
            def refused(self, *args, _real=getattr(Path, name), **named):
                if self == Path(path):
                    raise PermissionError(13, 'Permission denied', str(self))
                return _real(self, *args, **named)
            patch.setattr(Path, name, refused)
        yield


def refs_held(git_folder: Path) -> dict[str, str]:
    """What `git ls-remote` lists of a repository (each ref, HEAD when its branch is there), read from its files: a
    test asks before and after, and git takes four programs to say it."""
    assert not (git_folder / 'reftable').exists(), 'refs kept another way: ask git'
    found: dict[str, str] = {}
    packed = git_folder / 'packed-refs'
    for line in packed.read_text(encoding='utf-8').splitlines() if packed.exists() else ():
        if not line.startswith(('#', '^')):
            commit, _, ref = line.partition(' ')
            found[ref] = commit
    for path in filter(Path.is_file, (git_folder / 'refs').rglob('*')):  # a loose ref wins over its packed line
        found[path.relative_to(git_folder).as_posix()] = path.read_text(encoding='utf-8').strip()
    head = (git_folder / 'HEAD').read_text(encoding='utf-8').strip().removeprefix('ref: ')
    held = found.get(head, '' if head.startswith('refs/') else head)
    return {'HEAD': held, **found} if held else found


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
        for level in ('economy', 'standard', 'extended'):  # else a list naming one is refused
            self.sinter_file(f'settings/levels/{level}.json', '{}')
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


# --- the Claude start hook (hooks/sinter-notice.py) and its rule-budget child: shared by test_notice_budget and
# test_notice_order, so neither test module imports the other ---

NOTICE_HOOK = ROOT / 'hooks' / 'sinter-notice.py'
# Loaded machine: notice and fable get more room (they start Python); the time rule's constants stay as shipped.
NOTICE_LOADER = ('import importlib.util, sys\n'
                 'spec = importlib.util.spec_from_file_location("sinter_notice_hook", sys.argv[1])\n'
                 'hook = importlib.util.module_from_spec(spec)\n'
                 'spec.loader.exec_module(hook)\n'
                 'hook.BUDGET_SECONDS = hook.FABLE_SECONDS = 3\n'
                 'import time\n'
                 'began = time.monotonic()\n'
                 'code = hook.main()\n'
                 'sys.stderr.write(f"IN_HOOK_SECONDS {time.monotonic() - began}\\n")\n'
                 'sys.exit(code)\n')
RECORD_CALL = ('import json, os, sys, time, pathlib\n'
               'calls = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"]) / "budget-calls.jsonl"\n'
               'with open(calls, "a", encoding="utf-8") as handle:\n'
               '    print(json.dumps({"argv": sys.argv[1:], "isolated": sys.flags.isolated,\n'
               '                      "no_bytecode": sys.flags.dont_write_bytecode}), file=handle)\n')
SLOW = ('beat = calls.with_name("budget-beat")\n'
        'for tick in range(300):\n'
        '    beat.write_text(str(tick))\n'
        '    time.sleep(0.1)\n')
NOTICE_LINE = 'Sinter: 1 newer in Sinter. Run: sinter.py status --harness claude'
BUDGET_LINE = "Sinter: this project's rule files are over budget, 1 items; worst: x."
SESSIONS = ('import json, sys, time\n'
            'if sys.argv[1:2] == ["privacy"]:\n'
            '    time.sleep(30)\n'
            'if sys.argv[1:2] == ["fable"]:\n'
            '    print(json.dumps({"verdict": "opus", "reason": "week at 90%"}))\n')


def answer(line):
    return f'print(json.dumps({{"line": {line!r}, "key": "k"}}))\n'


def make_world(tmp_path, knowledge=None, others=False):
    """Temp claude and home. knowledge: the stand-in's body after it records the call (None: no knowledge.py).
    others: a notice copy printing NOTICE_LINE and a sessions.py whose guard refresh is slow and whose Fable verdict
    is opus, so notice, guard and fable each print a line."""
    claude, home = tmp_path / 'claude', tmp_path / 'home'
    claude.mkdir()
    home.mkdir()
    if knowledge is not None:
        script = claude / 'skills' / 'knowledge' / 'knowledge.py'
        script.parent.mkdir(parents=True)
        script.write_bytes((RECORD_CALL + knowledge).encode('utf-8'))
    if others:
        notice = claude / 'sinter' / 'notice' / 'sinterlib' / 'notice.py'
        notice.parent.mkdir(parents=True)
        notice.write_bytes(f'print({NOTICE_LINE!r})\n'.encode('utf-8'))
        (claude / 'sinter' / 'installed.json').write_bytes(json.dumps({'sinter': str(tmp_path)}).encode('utf-8'))
        sessions = claude / 'skills' / 'sessions' / 'sessions.py'
        sessions.parent.mkdir(parents=True)
        sessions.write_bytes(SESSIONS.encode('utf-8'))
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(claude), 'USERPROFILE': str(home),
           'HOME': str(home)}
    for name in ('SINTER_USAGE_PROBE', 'SINTER_NOTICE_SECONDS'):
        env.pop(name, None)
    return types.SimpleNamespace(claude=claude, home=home, env=env)


def marked_project(world, linked=False):
    """A git top with a `.sinter` marker under home; linked: `.git` is a file (a linked worktree)."""
    top = world.home / 'proj'
    top.mkdir()
    if linked:
        (top / '.git').write_bytes(b'gitdir: ../main/.git/worktrees/proj\n')
    else:
        (top / '.git').mkdir()
    (top / '.sinter').mkdir()
    return top


def run_hook(world, cwd, source='startup', model='opus', transcript=None):
    """(the finished hook process, main()'s own seconds): the time rule's clock starts at main(), so interpreter start
    on a loaded test machine never counts against the limit here."""
    payload = {'source': source, 'model': model} if source is not None else {'model': model}
    if transcript is not None:
        payload['transcript_path'] = str(transcript)
    done = subprocess.run([sys.executable, '-I', '-c', NOTICE_LOADER, str(NOTICE_HOOK)],
                          input=json.dumps(payload).encode('utf-8'), capture_output=True, env=world.env, cwd=cwd,
                          timeout=60)
    found = re.search(rb'IN_HOOK_SECONDS ([0-9.]+)', done.stderr)
    return done, float(found.group(1)) if found else float('inf')


def trap(folder, mark):
    """`core.fsmonitor` of `folder` now names a program that makes the file `mark`; a plain look proves that it does."""
    subprocess.run(['git', 'config', 'core.fsmonitor', f"sh -c 'echo x >> {mark.as_posix()}'"], cwd=folder, check=True)
    subprocess.run(['git', 'status'], cwd=folder, capture_output=True, check=True)
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
