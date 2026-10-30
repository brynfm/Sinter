"""The type check (j46 B3, doctrine for Robin 2026-10-15): mypy over the skill's modules, as a ratchet. 102 errors on
2026-10-15; a change may lower the count (then lower MOST here), never raise it. No mypy installed: skipped."""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent / 'skill'
MODULES = sorted(path.name for path in SKILL.glob('sessions*.py'))  # every part (j207 split sessions.py)
MOST = 100


def test_the_code_map_names_every_part():
    # The user, 2026-10-17: a session finds the part by the map in sessions.py's docstring, never by guessing.
    doc = (SKILL / 'sessions.py').read_text(encoding='utf-8').split('"""')[1]
    rows = set(re.findall(r'^ {4}(sessions_\w+) ', doc, re.MULTILINE))
    assert rows == {name.removesuffix('.py') for name in MODULES if name != 'sessions.py'}


@pytest.mark.skipif(importlib.util.find_spec('mypy') is None, reason='mypy is not installed')
def test_the_skill_adds_no_type_errors(tmp_path):
    ran = subprocess.run([sys.executable, '-m', 'mypy', '--ignore-missing-imports', '--no-color-output',
                          f'--cache-dir={tmp_path}', *MODULES], cwd=SKILL, capture_output=True, text=True,
                         timeout=300)
    found = re.search(r'Found (\d+) errors?', ran.stdout)
    count = int(found.group(1)) if found else 0
    assert ran.returncode in (0, 1) and (found or 'Success' in ran.stdout), ran.stdout + ran.stderr
    new = [line for line in ran.stdout.splitlines() if ': error:' in line]
    assert count <= MOST, f'{count} type errors, {count - MOST} more than the {MOST} allowed:\n' + '\n'.join(new[-20:])
