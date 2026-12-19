"""A key in .claude/tests.json must already be accepted by the runner of the last publish: an installed runner refuses
an unknown key, so a map that uses a new key breaks every machine until it installs. Add the key to the runner, publish,
and only then use it in the map."""
import ast
import json
import subprocess

import pytest

from helpers import ROOT

RUNNER = 'skills/testing/skill/testing.py'
CONFIG = 'skills/testing/skill/testing_config.py'  # holds the key sets since j550; older publishes: RUNNER
KEY_SETS = ('TOP_KEYS', 'FULL_KEYS', 'TARGET_KEYS')


def _git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True, encoding='utf-8')


def _published_runner():
    """The key sets' source at the newest `Publish <date>` commit: testing_config.py when that commit has it, else
    testing.py; None when this clone has no such commit."""
    found = _git('log', '--all', '--format=%H', '--grep=^Publish 20', '-1')
    commit = found.stdout.strip() if found.returncode == 0 else ''
    if not commit:
        return None
    for source in (CONFIG, RUNNER):
        shown = _git('show', f'{commit}:{source}')
        if shown.returncode == 0:
            return shown.stdout
    return None


def _key_sets(source):
    """name -> keys of each `NAME = frozenset({...})` (or annotated) assignment; a missing or odd one fails the test."""
    sets = {}
    for node in ast.parse(source).body:
        target = node.targets[0] if isinstance(node, ast.Assign) else getattr(node, 'target', None)
        name = getattr(target, 'id', '')
        if name not in KEY_SETS:
            continue
        call = node.value
        literal = call.args[0] if isinstance(call, ast.Call) and call.args else None
        assert isinstance(literal, (ast.Set, ast.List, ast.Tuple)) and all(
            isinstance(item, ast.Constant) for item in literal.elts), (
            f'{name} in the published runner is not a frozenset of literal keys: update this test to read it')
        sets[name] = {item.value for item in literal.elts}
    return sets


def test_the_map_uses_only_keys_the_last_published_runner_accepts():
    source = _published_runner()
    if source is None:
        pytest.skip('no published runner to compare with in this clone')
    published = _key_sets(source)
    assert set(published) == set(KEY_SETS), (
        f'the published runner defines {sorted(published)}, not {list(KEY_SETS)}: the key check cannot run; '
        'update this test to read the runner\'s new key sets')
    data = json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))
    used = {'TOP_KEYS': set(data), 'FULL_KEYS': set(data.get('full', {})),
            'TARGET_KEYS': {key for target in data.get('targets', []) for key in target}}
    unknown = {name: sorted(keys - published[name]) for name, keys in used.items() if keys - published[name]}
    assert not unknown, (f'{unknown}: the last published runner refuses these keys. Publish the runner that accepts '
                         f'them first, then use them in tests.json ({RUNNER}).')
