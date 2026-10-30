import pytest

from helpers import World
from cidelib import config, plan


def items_of(world):
    context = config.load(world.cide, world.env, 'home')
    return {item.id: item for item in plan.build(context, plan.load_record(world.claude))}


def recorded(world, files=None, settings=None):
    record = plan.Record(machine='home', files=files or {}, settings=settings or {})
    world.live_file('cide/installed.json', plan.record_json(record))


def test_a_fresh_machine_adds_everything(tmp_path):
    world = World(tmp_path)
    world.cide_file('hooks/h.py', 'H')
    world.shared({'env': {'A': '1'}})
    items = items_of(world)
    assert {i: x.action for i, x in items.items()} == {'hooks/h.py': 'add', 'CLAUDE.md': 'add', 'settings:env.A': 'add'}


def test_same_replace_and_the_three_kinds_of_edited(tmp_path):
    world = World(tmp_path)
    for name in ('same', 'newer', 'edited', 'both', 'norecord'):
        world.cide_file(f'hooks/{name}.py', 'cide')
    world.live_file('hooks/same.py', 'cide')
    world.live_file('hooks/newer.py', 'old')
    world.live_file('hooks/edited.py', 'mine')
    world.live_file('hooks/both.py', 'mine')
    world.live_file('hooks/norecord.py', 'mine')
    recorded(world, {'hooks/newer.py': plan.sha(b'old'), 'hooks/edited.py': plan.sha(b'cide'),
                     'hooks/both.py': plan.sha(b'old')})
    items = items_of(world)
    assert items['hooks/same.py'].action == 'same'
    assert items['hooks/newer.py'].action == 'replace'
    assert (items['hooks/edited.py'].action, items['hooks/edited.py'].why) == ('edited', 'edited here')
    assert (items['hooks/both.py'].action, items['hooks/both.py'].why) == ('edited', 'changed on both sides')
    assert (items['hooks/norecord.py'].action, items['hooks/norecord.py'].why) == ('edited', 'no record')


def test_a_recorded_file_cide_dropped_is_removed_unless_edited(tmp_path):
    world = World(tmp_path)
    world.live_file('hooks/gone.py', 'x')
    world.live_file('hooks/kept.py', 'mine')
    recorded(world, {'hooks/gone.py': plan.sha(b'x'), 'hooks/kept.py': plan.sha(b'x'), 'hooks/absent.py': 'f'})
    items = items_of(world)
    assert items['hooks/gone.py'].action == 'remove' and items['hooks/gone.py'].new is None
    assert items['hooks/kept.py'].action == 'edited'
    assert 'hooks/absent.py' not in items


def test_a_recorded_file_missing_here_is_added_back(tmp_path):
    world = World(tmp_path)
    world.cide_file('hooks/h.py', 'H')
    recorded(world, {'hooks/h.py': plan.sha(b'H')})
    item = items_of(world)['hooks/h.py']
    assert (item.action, item.why) == ('add', 'missing here')


def test_a_record_naming_a_path_outside_the_config_dir_is_refused(tmp_path):
    # Final review minor: a record key was trusted as a path, planned `remove` and unlinked outside {claude}.
    world = World(tmp_path)
    (world.home / 'outside.txt').write_text('x')
    recorded(world, {'../outside.txt': plan.sha(b'x')})
    with pytest.raises(config.Refusal, match='outside'):
        items_of(world)
    assert (world.home / 'outside.txt').exists()


def test_a_null_settings_value_is_refused_by_name(tmp_path):
    # Final review minor: null read as absent (add forever) and wrote as a removal.
    world = World(tmp_path)
    world.shared({'x': {'y': None}})
    with pytest.raises(config.Refusal, match='x.y'):
        items_of(world)


def test_a_windows_path_setting_matches_written_with_either_slash(tmp_path):
    # Acceptance: `claude plugin marketplace add C:/Dev/CIDE/mods` writes C:\Dev\CIDE\mods into settings.json.
    world = World(tmp_path)
    world.shared({'m': {'path': 'C:/Dev/CIDE/mods'}, 'n': {'path': 'C:/New'}})
    world.settings({'m': {'path': 'C:\\Dev\\CIDE\\mods'}, 'n': {'path': 'C:\\Old'}})
    recorded(world, settings={'n.path': {'path': ['n', 'path'], 'hook': False, 'value': 'C:/Old'}})
    items = items_of(world)
    assert items['settings:m.path'].action == 'same'
    assert items['settings:n.path'].action == 'replace'  # CIDE moved it; the live one is the recorded one


def test_settings_entries_follow_the_same_rules(tmp_path):
    world = World(tmp_path)
    world.shared({'a': 1, 'b': 2, 'c': 3, 'd': 4})
    world.settings({'a': 1, 'b': 0, 'c': 9, 'theirs': True})
    recorded(world, settings={'b': {'path': ['b'], 'hook': False, 'value': 0},
                              'gone': {'path': ['theirs'], 'hook': False, 'value': True}})
    items = items_of(world)
    assert items['settings:a'].action == 'same'
    assert items['settings:b'].action == 'replace'
    assert (items['settings:c'].action, items['settings:c'].why) == ('edited', 'no record')
    assert items['settings:d'].action == 'add'
    assert items['settings:gone'].action == 'remove'


def test_retired_hook_entries_and_files_are_removed(tmp_path):
    world = World(tmp_path)
    world.shared({'cide:retire': {'hooks': ['ps "{home}/.claude/hooks/old.ps1"'],
                                  'files': ['{claude}/hooks/old.ps1']}})
    command = f'ps "{config.posix(world.home)}/.claude/hooks/old.ps1"'
    world.settings({'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [{'type': 'command', 'command': command}]}]}})
    world.live_file('hooks/old.ps1', 'old')
    items = items_of(world)
    assert items['hooks/old.ps1'].action == 'remove (retired)'
    assert items[f'settings:hooks.SessionStart.compact:{command}'].action == 'remove (retired)'


def test_a_retired_file_outside_the_config_dir_is_refused(tmp_path):
    world = World(tmp_path)
    world.shared({'cide:retire': {'files': ['{home}/elsewhere.txt']}})
    with pytest.raises(config.Refusal, match='outside'):
        items_of(world)


def test_the_plan_text_names_each_change_counts_the_same_and_shows_claude_md_line_endings(tmp_path):
    world = World(tmp_path)
    world.cide_file('hooks/h.py', 'H')
    world.live_file('CLAUDE.md', b'# One\r\n\r\nText.\r\n')
    context = config.load(world.cide, world.env, 'home')
    text = '\n'.join(plan.format_plan(context, plan.build(context, plan.load_record(world.claude))))
    assert 'add      hooks/h.py' in text
    assert 'edited   CLAUDE.md (no record): line endings only (CRLF -> LF)' in text
    assert '--discard CLAUDE.md' in text
    # The first apply has no record to name the machine: the printed command must carry it (acceptance, Task 9).
    assert 'cide.py install --machine home --apply' in text
