"""Shared setup: the skill on the import path; git and the record folder isolated in tmp_path."""
import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent / 'skill'
sys.path.insert(0, str(SKILL))

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # no console window over a full-screen program


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """This machine's git config (global filter.lfs.process, filter.lfs.required, autocrlf, hooks) and record
    folder never reach a test."""
    gitconfig = tmp_path / 'gitconfig'
    gitconfig.write_text('')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(gitconfig))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    # Repo discovery stops below tmp_path: a test outside a repo stays outside one.
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path))
    # SINTER_PI_RUN: a Pi worker running these tests would add 'pi' to every record's who (j240 I7); SINTER_BEHIND,
    # a behind pass's run, 'behind' (and turn the short lane off).
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'SINTER_NODE', 'SINTER_PI_RUN', 'SINTER_JOB',
                 'SINTER_BEHIND', 'SINTER_TESTS_REUSE_FROM'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('SINTER_TESTS_DIR', str(tmp_path / 'records'))
    monkeypatch.setenv('SINTER_TEST_QUEUE_DIR', str(tmp_path / 'queue'))  # never the machine's test turn
    monkeypatch.delenv('SINTER_TEST_TURN', raising=False)
    monkeypatch.setenv('SINTER_TEST_SLOTS', '1')  # one heavy run at a time unless a test asks for more slots
    monkeypatch.setenv('SINTER_TEST_MEMORY_WAIT_SECONDS', '0')  # a memory pause never waits for real in a test
    monkeypatch.setenv('SINTER_TEST_HARD_CALL_LIMIT', '1')  # the call-limited wait; a test of the long default deletes it
    for name in ('SINTER_TEST_WORKERS', 'SINTER_TEST_RESERVE_THREADS',
                 # the chat running the tests: its harness id never reaches a test
                 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'PI_SESSION_ID',
                 'ANTIGRAVITY_CONVERSATION_ID'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    return tmp_path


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
        return self.git('rev-parse', 'HEAD')

    def cli(self, *args: str, cwd=None) -> Result:
        """Runs testing.main in-process from cwd (default: the repo root)."""
        import testing  # noqa: PLC0415 - imported late so a missing module fails the test, not collection
        self._monkeypatch.chdir(cwd or self.path)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = testing.main(list(args))
        return Result(code, out.getvalue(), err.getvalue())

    def cli_process(self, *args: str, cwd=None) -> Result:
        """Runs testing.py as a separate process (the __main__ path)."""
        proc = subprocess.run([sys.executable, str(SKILL / 'testing.py'), *args], cwd=cwd or self.path,
                              capture_output=True, env=dict(os.environ), creationflags=NO_WINDOW)
        return Result(proc.returncode, proc.stdout.decode('utf-8', 'replace'), proc.stderr.decode('utf-8', 'replace'))


def init_repo(path: Path, monkeypatch, autocrlf: str = 'false') -> Repo:
    path.mkdir(parents=True, exist_ok=True)
    repo = Repo(path, monkeypatch)
    repo.git('init', '-q', '-b', 'main')
    repo.git('config', 'user.name', 'Test')
    repo.git('config', 'user.email', 'test@example.invalid')
    repo.git('config', 'core.autocrlf', autocrlf)
    repo.git('config', 'commit.gpgsign', 'false')
    return repo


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
