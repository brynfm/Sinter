"""The type check (j46 B3, doctrine for Robin 2026-10-15): mypy over the skill's modules, as a ratchet. 102 errors on
2026-10-15; a change may lower the count (then lower MOST here), never raise it. No mypy installed: skipped."""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import code_map
import pytest

SKILL = Path(__file__).resolve().parent.parent / 'skill'
MODULES = sorted(path.name for path in SKILL.glob('sessions*.py'))  # every part (j207 split sessions.py)
MOST = 89
# mypy follows their imports too; testing_select reads these globs, so a change there picks this file:
# 'harness_*.py' 'outside_hook_*.py' 'pid_*.py' 'prepush_*.py' 'privacy_*.py' 'role_*.py'


def test_the_code_map_names_every_part():
    # The user, 2026-10-17: a session finds the part by the map, never by guessing.
    doc = (Path(__file__).parent / 'code_map.txt').read_text(encoding='utf-8')
    rows = set(re.findall(r'^(sessions_\w+) ', doc, re.MULTILINE))
    assert rows == {name.removesuffix('.py') for name in MODULES if name != 'sessions.py'}


def test_conftest_names_only_the_parts_that_run_every_test():
    """A part taken out of conftest.py loses that; a new one named there runs 371 files a change: either is a choice."""
    text = (Path(__file__).parent / 'conftest.py').read_text(encoding='utf-8')
    named = {name for line in re.findall(r'^ *(?:import|from) (\w+(?: *, *\w+)*)', text, re.MULTILINE)
             for name in re.split(' *, *', line) if (SKILL / f'{name}.py').is_file()}
    assert named == set(code_map.RUN_EVERY_TEST), 'a guard, a record or privacy stands on it: code_map; else: stand_ins'


def files_now():
    """name -> [size, whole-second time, digest] of each file mypy may follow."""
    return {path.name: [path.stat().st_size, int(path.stat().st_mtime), hashlib.sha256(path.read_bytes()).hexdigest()]
            for path in SKILL.glob('*.py')}


def read_record(record):
    try:
        kept = json.loads(record.read_text(encoding='utf-8'))
        return kept['tree'], dict(kept['files'])
    except (OSError, ValueError, KeyError, TypeError):
        return None, {}


def kept_cache(files):
    """(mypy's cache of this tree, its record), outside the repository. mypy takes a file of the same size and second
    for unchanged: such a file with other text, or no record (a run was stopped), empties the cache."""
    caches = Path(tempfile.gettempdir()) / 'sinter-types'
    for other in caches.glob('*/record.json'):
        tree = read_record(other)[0]
        if tree and not Path(tree).is_dir():
            shutil.rmtree(other.parent, ignore_errors=True)
    cache = caches / hashlib.sha256(str(SKILL).encode('utf-8')).hexdigest()[:16]
    tree, held = read_record(cache / 'record.json')
    if tree is None or any(name in files and old[:2] == files[name][:2] and old != files[name] for name, old in held.items()):
        shutil.rmtree(cache, ignore_errors=True)
    (cache / 'record.json').unlink(missing_ok=True)  # back once the run ended
    return cache, cache / 'record.json'


@pytest.mark.skipif(importlib.util.find_spec('mypy') is None, reason='mypy is not installed')
def test_the_skill_adds_no_type_errors():
    files = files_now()
    cache, record = kept_cache(files)
    ran = subprocess.run([sys.executable, '-m', 'mypy', '--ignore-missing-imports', '--no-color-output',
                          f'--cache-dir={cache}', *MODULES], cwd=SKILL, capture_output=True, text=True,
                         timeout=300)
    found = re.search(r'Found (\d+) errors?', ran.stdout)
    count = int(found.group(1)) if found else 0
    assert ran.returncode in (0, 1) and (found or 'Success' in ran.stdout), ran.stdout + ran.stderr
    cache.mkdir(parents=True, exist_ok=True)  # another run of this tree may have emptied it
    record.write_text(json.dumps({'tree': str(SKILL), 'files': files}), encoding='utf-8')
    new = [line for line in ran.stdout.splitlines() if ': error:' in line]
    assert count <= MOST, f'{count} type errors, {count - MOST} more than the {MOST} allowed:\n' + '\n'.join(new[-20:])
