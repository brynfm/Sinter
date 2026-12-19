"""Shared setup: the skill on the import path, and a throwaway project (a folder holding `.git/`) per test."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'skill'))

# Read before any test redirects it: the confinement check below looks here, never writes.
REAL_CONFIG_DIR = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')


@pytest.fixture(autouse=True)
def fake_config_dir(tmp_path_factory, monkeypatch) -> Path:
    """Every test's CLAUDE_CONFIG_DIR is a fresh tmp folder beside (never inside) its project: no budget cache or
    other state write reaches the real config dir."""
    folder = tmp_path_factory.mktemp('claude-config')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(folder))
    return folder


@pytest.fixture(scope='session', autouse=True)
def budget_cache_confined(tmp_path_factory):
    """After the suite: the real budget cache holds no entry keyed by a path under this run's tmp root (folder =
    project key, file stem = tree key, both testing's record_key form). Not "folder unchanged": Sinter's own gate
    target may write there beside the suite."""
    yield
    base = re.sub(r'[^A-Za-z0-9]', '-', os.path.normcase(os.path.realpath(tmp_path_factory.getbasetemp())))

    def under_tmp(key: str) -> bool:
        return key == base or key.startswith(base + '-')

    cache = REAL_CONFIG_DIR / 'sinter' / 'knowledge' / 'budget'
    leaked: list[str] = []
    try:
        projects = list(cache.iterdir())
    except OSError:
        return
    for project_folder in projects:
        if under_tmp(project_folder.name):
            leaked.append(str(project_folder))
        try:
            entries = list(project_folder.iterdir()) if project_folder.is_dir() else []
        except OSError:
            continue
        leaked += [str(entry) for entry in entries if under_tmp(entry.stem)]
    assert not leaked, f'budget cache entries for test projects in the real config dir: {leaked}'


@pytest.fixture(autouse=True)
def no_harness_session_ids(monkeypatch):
    """The chat running the tests: its harness id never reaches any test (decide's written_in; a test sets its own)."""
    for key in ('CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'PI_SESSION_ID',
                'ANTIGRAVITY_CONVERSATION_ID'):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    """A project root, `.git/` and all, that is also the cwd, as a session's Bash tool would be."""
    (tmp_path / '.git').mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def write(project):
    """write(relative, text) -> Path: a file in the project, UTF-8, newlines exactly as given, parents made."""
    def put(relative: str, text: str) -> Path:
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        return path
    return put


@pytest.fixture
def note(write):
    """note(name, description='A note.', body='# Title\n', **fields) -> Path: docs/knowledge/<name>.md whose
    frontmatter holds the description and the fields (strings, or lists of strings), written as quoted JSON."""
    def text(value) -> str:
        if isinstance(value, list):
            return '[' + ', '.join(json.dumps(item, ensure_ascii=False) for item in value) + ']'
        return json.dumps(value, ensure_ascii=False)

    def make(name: str, description: str = 'A note.', body: str = '# Title\n', **fields) -> Path:
        head = [f'description: {text(description)}'] + [f'{key}: {text(value)}' for key, value in fields.items()]
        return write(f'docs/knowledge/{name}.md', '\n'.join(['---', *head, '---']) + '\n' + body)
    return make
