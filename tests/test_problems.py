"""j362: a machine that cannot post to GitHub writes each Sinter problem as a file in issues/, never committed."""
import subprocess

import pytest

from helpers import ROOT


def test_an_issue_file_is_never_committed():
    inside = subprocess.run(['git', 'rev-parse', '--git-dir'], cwd=ROOT, capture_output=True)
    if inside.returncode != 0:
        pytest.skip('not a git repository (an archive copy): nothing to check')
    found = subprocess.run(['git', 'check-ignore', '-q', 'issues/2026-10-20-example.md'], cwd=ROOT)
    assert found.returncode == 0
