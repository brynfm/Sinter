"""Shared setup: the skill on the import path, and a throwaway project (a folder holding `.git/`) per test."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'skill'))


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
