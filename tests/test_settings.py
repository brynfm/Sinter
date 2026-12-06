import json

import pytest

from helpers import World
from sinterlib import config, settings

HOOKS = {'SessionStart': [{'matcher': 'compact', 'hooks': [{'type': 'command', 'command': 'py "a b/c.py"', 'timeout': 30}]}]}


def test_owned_flattens_objects_to_leaves_and_hooks_to_one_entry_each():
    entries = settings.owned({'env': {'A': '1'}, 'list': [1, 2], 'hooks': HOOKS})
    assert set(entries) == {'env.A', 'list', 'hooks.SessionStart.compact:py "a b/c.py"'}
    assert entries['hooks.SessionStart.compact:py "a b/c.py"'].hook
    assert entries['env.A'].path == ('env', 'A')


def test_write_and_remove_leave_everything_else_alone():
    live = {'env': {'A': '0', 'Z': 'theirs'}, 'permissions': {'allow': ['x']},
            'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [{'type': 'command', 'command': 'old'}]}]}}
    entries = settings.owned({'env': {'A': '1'}, 'hooks': HOOKS})
    for entry in entries.values():
        settings.write(live, entry, entry.value)
    assert live['env'] == {'A': '1', 'Z': 'theirs'} and live['permissions'] == {'allow': ['x']}
    assert [h['command'] for h in live['hooks']['SessionStart'][0]['hooks']] == ['old', 'py "a b/c.py"']
    for entry in entries.values():
        settings.remove(live, entry)
    assert live['env'] == {'Z': 'theirs'}
    assert [h['command'] for h in live['hooks']['SessionStart'][0]['hooks']] == ['old']


def test_removing_the_last_hook_prunes_its_group_and_event():
    live = {'hooks': json.loads(json.dumps(HOOKS))}
    entry = next(iter(settings.owned({'hooks': HOOKS}).values()))
    settings.remove(live, entry)
    assert live == {}


def test_read_says_missing_for_an_absent_entry():
    entry = settings.owned({'a': {'b': 1}})['a.b']
    assert settings.read({}, entry) is settings.MISSING
    assert settings.read({'a': {'b': 2}}, entry) == 2


def test_retired_finds_a_hook_by_its_command_wherever_it_sits():
    live = {'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [{'type': 'command', 'command': 'old.ps1'}]}]}}
    found = settings.retired(live, ['old.ps1', 'never'])
    assert [entry.id for entry in found] == ['hooks.SessionStart.compact:old.ps1']


def test_settings_with_a_bom_or_absent_are_read(tmp_path):
    assert settings.load(tmp_path / 'none.json') == {}
    path = tmp_path / 's.json'
    path.write_bytes(b'\xef\xbb\xbf{"a": 1}')
    assert settings.load(path) == {'a': 1}
    assert not settings.dump({'a': 1}).startswith(b'\xef\xbb\xbf')
    path.write_text('{not json', encoding='utf-8')
    with pytest.raises(config.Refusal, match='cannot be read'):
        settings.load(path)


def test_a_home_path_with_a_space_stays_inside_the_quotes(tmp_path):
    world = World(tmp_path, home_name='A B')
    world.shared({'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [
        {'type': 'command', 'command': '{python} "{claude}/hooks/h.py"', 'timeout': 30}]}]}})
    context = config.load(world.sinter, world.env, 'home')
    (entry,) = settings.owned(config.desired_settings(context)).values()
    assert entry.value['command'] == f'python "{config.posix(world.claude)}/hooks/h.py"'
    assert ' ' in config.posix(world.claude)


def test_a_working_language_in_the_machine_list_becomes_the_language_setting(tmp_path):
    # Claude Code's own `language` key: setup-sinter writes it per machine; English = left out.
    world = World(tmp_path)
    world.shared({'env': {}})
    world.machine({'root': 'C:/Dev', 'rules': [], 'settings': {'language': 'french'}})
    context = config.load(world.sinter, world.env, 'home')
    owned = settings.owned(config.desired_settings(context))
    assert [entry.value for key, entry in owned.items() if 'language' in str(key)] == ['french']


SCRATCHPADS = ['/tmp/claude-1000/-home-robin-p/0b1c2d/scratchpad',
               'C:/Users/robin/AppData/Local/Temp/claude/c--Dev-P/0b1c2d/scratchpad']


def test_session_scratchpads_in_additional_directories_are_neither_read_nor_dropped():
    # CIDE #20: Claude Code adds each session's scratchpad there. Read as drift, every install refused until
    # discarded; adopted, one machine's sessions would go to every other. A folder the user added stays drift.
    entry = settings.owned({'permissions': {'additionalDirectories': ['/data']}})['permissions.additionalDirectories']
    windows = SCRATCHPADS[1].replace('/', '\\')
    live = {'permissions': {'additionalDirectories': [SCRATCHPADS[0], '/data', windows, '/mine/scratchpad']}}
    assert settings.read(live, entry) == ['/data', '/mine/scratchpad']
    settings.write(live, entry, ['/data', '/new'])
    assert live['permissions']['additionalDirectories'] == ['/data', '/new', SCRATCHPADS[0], windows]


def test_an_install_leaves_session_scratchpads_alone(tmp_path):
    world = World(tmp_path)
    world.shared({'permissions': {'additionalDirectories': ['/data']}})
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0, out
    world.settings({'permissions': {'additionalDirectories': ['/data', *SCRATCHPADS]}})
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and 'edited' not in out, out
    assert world.settings()['permissions']['additionalDirectories'] == ['/data', *SCRATCHPADS]
