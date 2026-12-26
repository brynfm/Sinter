"""Shared setup: the skill on the import path; git and the record folder isolated in tmp_path."""
import atexit
import functools
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

SKILL = Path(__file__).resolve().parent.parent / 'skill'
sys.path.insert(0, str(SKILL))

sys.path.insert(1, str(Path(__file__).resolve().parents[3] / 'tests'))

import git_start  # noqa: E402
import quick_git  # noqa: E402
import shared_console  # noqa: E402
import testing_turn  # noqa: E402

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # no console window over a full-screen program


shared_console.share_console()


def pytest_addoption(parser):
    parser.addoption('--git-check', action='store_true', help='ask real git too, and fail where quick_git differs')


def pytest_configure(config):
    if config.getoption('--git-check', False):
        os.environ['SINTER_QUICK_GIT'] = 'check'


@pytest.fixture
def own_temp(tmp_path, monkeypatch):
    """The system temp folder is the test's own: a run's <temp>/sinter-tests/<project> goes with it."""
    folder = tmp_path / 'temp'
    folder.mkdir()
    for name in ('TMPDIR', 'TEMP', 'TMP'):
        monkeypatch.setenv(name, str(folder))
    monkeypatch.setattr(tempfile, 'tempdir', str(folder))
    return folder


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """This machine's git config (global filter.lfs.process, filter.lfs.required, autocrlf, hooks) and record
    folder never reach a test."""
    gitconfig = tmp_path / 'gitconfig'
    gitconfig.write_text('')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(gitconfig))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))  # git reads an ignore file there too
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    # Repo discovery stops below tmp_path: a test outside a repo stays outside one.
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path))
    # SINTER_PI_RUN: a Pi worker running these tests would add 'pi' to every record's who (j240 I7); SINTER_BEHIND,
    # a behind pass's run, 'behind' (and turn the short lane off).
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'SINTER_NODE', 'SINTER_PI_RUN', 'SINTER_JOB',
                 'SINTER_BEHIND', 'SINTER_TESTS_REUSE_FROM'):
        monkeypatch.delenv(name, raising=False)
    # A compiled copy is judged by size and whole second: a file changed twice in one would run as it was before.
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE', '1')
    monkeypatch.setenv('SINTER_TESTS_DIR', str(tmp_path / 'records'))
    monkeypatch.setenv('SINTER_TEST_QUEUE_DIR', str(tmp_path / 'queue'))  # never the machine's test turn
    monkeypatch.delenv('SINTER_TEST_TURN', raising=False)
    monkeypatch.setenv('SINTER_TEST_SLOTS', '1')  # one heavy run at a time unless a test asks for more slots
    monkeypatch.setenv('SINTER_TEST_MEMORY_WAIT_SECONDS', '0')  # a memory pause never waits for real in a test
    monkeypatch.setenv('SINTER_TEST_HARD_CALL_LIMIT', '1')  # the call-limited wait; a test of the long default deletes it
    for name in ('SINTER_TEST_WORKERS', 'SINTER_TEST_RESERVE_THREADS',
                 # the chat running the tests: its harness id never reaches a test
                 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'PI_SESSION_ID',
                 'ANTIGRAVITY_CONVERSATION_ID', *(name for name in os.environ if name.startswith('CODEX_SANDBOX'))):
        monkeypatch.delenv(name, raising=False)
    # A pytest a test starts loads no plugin of this machine's Python: one of them can cost more than the start itself.
    monkeypatch.setenv('PYTEST_DISABLE_PLUGIN_AUTOLOAD', '1')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    monkeypatch.setattr(testing_turn, '_spent_s', 0.0)  # an earlier test in this process left its own
    quick_git.wrong.clear()
    yield tmp_path
    assert not quick_git.wrong


@dataclass
class Result:
    code: int
    out: str
    err: str


class Repo:
    """A git repo in tmp_path, with helpers to write, commit and run the CLI."""

    def __init__(self, path: Path, monkeypatch):
        self.path = path
        self._monkeypatch = monkeypatch

    def git(self, *args, cwd=None, check=True) -> str:
        proc = subprocess.run(['git', *args], cwd=cwd or self.path, capture_output=True, env=dict(os.environ),
                              creationflags=NO_WINDOW)
        if check and proc.returncode != 0:
            raise AssertionError(f'git {args}: {proc.stderr.decode(errors="replace")}')
        return proc.stdout.decode('utf-8', 'surrogateescape').strip()

    def write(self, rel: str, text: str = 'x\n') -> Path:
        """Writes the text's bytes exactly (no newline translation)."""
        return self.write_bytes(rel, text.encode('utf-8'))

    def write_bytes(self, rel: str, data: bytes) -> Path:
        path = self.path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def write_map(self, data: dict) -> Path:
        return self.write('.claude/tests.json', json.dumps(data, indent=2) + '\n')

    def commit(self, *paths: str, message: str = 'c') -> str:
        self.git('add', '-A', '--', *(paths or ('.',)))
        self.git('commit', '-q', '--allow-empty', '-m', message)
        store = self.path / '.git'
        head = (store / 'HEAD').read_text().strip() if store.is_dir() else ''
        branch = store / head.partition('ref: ')[2]
        return branch.read_text().strip() if head and branch.is_file() else self.git('rev-parse', 'HEAD')

    def start_from(self, name: str, build: Callable[[], None]) -> None:
        """This empty repository filled by `build`, once a process by real git, else a copy of what it made then."""
        kept = _new_repo().parent / f'{_new_repo().name}-{name}'
        if kept.exists():
            shutil.copytree(kept, self.path, dirs_exist_ok=True)
            return
        build()
        self.git('repack', '-adq')
        shutil.copytree(self.path, kept)
        atexit.register(shutil.rmtree, kept, ignore_errors=True)

    def cli(self, *args: str, cwd=None) -> Result:
        """Runs testing.main in-process from cwd (default: the repo root)."""
        import testing  # noqa: PLC0415 - imported late so a missing module fails the test, not collection
        self._monkeypatch.chdir(cwd or self.path)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), self._monkeypatch.context() as patched:
            patched.setattr(git_start, 'git', quick_git.answering(git_start.git))
            code = testing.main(list(args))
        return Result(code, out.getvalue(), err.getvalue())

    def cli_process(self, *args: str, cwd=None) -> Result:
        """Runs testing.py as a separate process (the __main__ path)."""
        proc = subprocess.run([sys.executable, str(SKILL / 'testing.py'), *args], cwd=cwd or self.path,
                              capture_output=True, env=dict(os.environ), creationflags=NO_WINDOW)
        return Result(proc.returncode, proc.stdout.decode('utf-8', 'replace'), proc.stderr.decode('utf-8', 'replace'))


@functools.cache
def _new_repo() -> Path:
    """An empty repository real git made, once a process: each test's own is a copy. No sample hooks."""
    folder = Path(tempfile.mkdtemp(prefix='sinter-new-repo-'))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    subprocess.run(['git', 'init', '-q', '-b', 'main', '--template=', str(folder)], check=True, capture_output=True,
                   creationflags=NO_WINDOW)
    (folder / '.git' / 'info').mkdir()  # tests write its `exclude`
    return folder


def init_repo(path: Path, monkeypatch, autocrlf: str = 'false') -> Repo:
    shutil.copytree(_new_repo(), path, dirs_exist_ok=True)
    with (path / '.git' / 'config').open('a', encoding='utf-8') as config:  # not four `git config` calls a test
        config.write(f'[user]\n\tname = Test\n\temail = test@example.invalid\n[core]\n\tautocrlf = {autocrlf}\n'
                     '\ttrustctime = false\n'
                     '[commit]\n\tgpgsign = false\n')
    if autocrlf == 'false':
        quick_git.SURE_CONFIG = (path / '.git' / 'config').read_bytes()
    return Repo(path, monkeypatch)


@pytest.fixture
def make_repo(tmp_path, monkeypatch):
    """make_repo(name, autocrlf='false') -> Repo at tmp_path/name."""
    return lambda name, autocrlf='false': init_repo(tmp_path / name, monkeypatch, autocrlf)


@pytest.fixture
def repo(make_repo) -> Repo:
    return make_repo('repo')


def _simple_map(**overrides) -> dict:
    data: dict = {
        'version': 1,
        'full': {'budget_minutes': 5},
        'targets': [
            {'name': 'a', 'paths': ['a/**'], 'command': ['{python}', '-c', 'pass']},
            {'name': 'b', 'paths': ['b/**'], 'command': ['{python}', '-c', 'pass']},
        ],
        'no_tests': ['docs/**', '.claude/**'],
    }
    data.update(overrides)
    return data


@pytest.fixture
def simple_map():
    """simple_map(**top_level_overrides) -> a valid map: targets a (a/**) and b (b/**), docs and .claude no_tests,
    no full command. A fixture, not an import: every suite's conftest is module `conftest`."""
    return _simple_map
