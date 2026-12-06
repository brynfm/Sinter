"""Shared setup: the skill on the import path; no test reaches the real machine record."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'skill'))


@pytest.fixture(autouse=True)
def machine_record(tmp_path, monkeypatch):
    path = tmp_path / 'sinter' / 'backup-machine.md'
    monkeypatch.setenv('SINTER_BACKUP_MACHINE', str(path))
    return path
