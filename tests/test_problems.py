"""j362: a machine that cannot post to GitHub writes each Sinter problem as a file in issues/, never committed."""
import subprocess

import pytest

from helpers import ROOT


def test_the_readme_tells_the_installing_claude_where_a_problem_goes():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    section = readme[readme.index('## Problems'):]
    assert 'gh issue create' in section
    assert '"<sinter>/issues/' in section and '--body-file' in section


def test_an_issue_file_is_never_committed():
    inside = subprocess.run(['git', 'rev-parse', '--git-dir'], cwd=ROOT, capture_output=True)
    if inside.returncode != 0:
        pytest.skip('not a git repository (an archive copy): nothing to check')
    found = subprocess.run(['git', 'check-ignore', '-q', 'issues/2026-10-20-example.md'], cwd=ROOT)
    assert found.returncode == 0
