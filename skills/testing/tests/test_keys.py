"""A target's `keys`: files that change its id (so an old pass is not reused) without selecting it."""
import json

import testing

MAP = {'version': 1, 'full': {'budget_minutes': 1}, 'targets': [
    {'name': 'part', 'paths': ['part/**'], 'keys': ['shared/**'], 'command': ['x']},
    {'name': 'rest', 'paths': ['shared/**'], 'command': ['x']}]}


def config(tmp_path):
    (tmp_path / '.claude').mkdir()
    (tmp_path / '.claude' / 'tests.json').write_text(json.dumps(MAP), encoding='utf-8')
    return testing.load_config(tmp_path)


def test_a_key_file_does_not_select_the_target(tmp_path):
    assert testing.select(config(tmp_path), ['shared/a.py']).targets == ('rest',)


def test_a_key_file_changes_the_target_id(tmp_path):
    loaded = config(tmp_path)
    before, after = {'part/a.py': '1', 'shared/a.py': '1'}, {'part/a.py': '1', 'shared/a.py': '2'}
    assert testing.target_id(loaded, 'part', before, '') != testing.target_id(loaded, 'part', after, '')
