import json
import pytest

from helpers import World
from sinterlib import config, plan


def items_of(world):
    context = config.load(world.sinter, world.env, 'home')
    return {item.id: item for item in plan.build(context, plan.load_record(world.claude))}


def recorded(world, files=None, settings=None):
    record = plan.Record(machine='home', files=files or {}, settings=settings or {})
    world.live_file('sinter/installed.json', plan.record_json(record))


def test_a_fresh_machine_adds_everything(tmp_path):
    world = World(tmp_path)
    world.sinter_file('hooks/h.py', 'H')
    world.shared({'env': {'A': '1'}})
    items = items_of(world)
    assert {i: x.action for i, x in items.items()} == {'hooks/h.py': 'add', 'CLAUDE.md': 'add', 'settings:env.A': 'add'}


def test_same_replace_and_the_three_kinds_of_edited(tmp_path):
    world = World(tmp_path)
    for name in ('same', 'newer', 'edited', 'both', 'norecord'):
        world.sinter_file(f'hooks/{name}.py', 'sinter')
    world.live_file('hooks/same.py', 'sinter')
    world.live_file('hooks/newer.py', 'old')
    world.live_file('hooks/edited.py', 'mine')
    world.live_file('hooks/both.py', 'mine')
    world.live_file('hooks/norecord.py', 'mine')
    recorded(world, {'hooks/newer.py': plan.sha(b'old'), 'hooks/edited.py': plan.sha(b'sinter'),
                     'hooks/both.py': plan.sha(b'old')})
    items = items_of(world)
    assert items['hooks/same.py'].action == 'same'
    assert items['hooks/newer.py'].action == 'replace'
    assert (items['hooks/edited.py'].action, items['hooks/edited.py'].why) == ('edited', 'edited here')
    assert (items['hooks/both.py'].action, items['hooks/both.py'].why) == ('edited', 'changed on both sides')
    assert (items['hooks/norecord.py'].action, items['hooks/norecord.py'].why) == ('edited', 'no record')


def test_a_recorded_file_sinter_dropped_is_removed_unless_edited(tmp_path):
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
    world.sinter_file('hooks/h.py', 'H')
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
    # Acceptance: `claude plugin marketplace add C:/Dev/Sinter/mods` writes C:\Dev\Sinter\mods into settings.json.
    world = World(tmp_path)
    world.shared({'m': {'path': 'C:/Dev/Sinter/mods'}, 'n': {'path': 'C:/New'}})
    world.settings({'m': {'path': 'C:\\Dev\\Sinter\\mods'}, 'n': {'path': 'C:\\Old'}})
    recorded(world, settings={'n.path': {'path': ['n', 'path'], 'hook': False, 'value': 'C:/Old'}})
    items = items_of(world)
    assert items['settings:m.path'].action == 'same'
    assert items['settings:n.path'].action == 'replace'  # Sinter moved it; the live one is the recorded one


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
    world.shared({'sinter:retire': {'hooks': ['ps "{home}/.claude/hooks/old.ps1"'],
                                  'files': ['{claude}/hooks/old.ps1']}})
    command = f'ps "{config.posix(world.home)}/.claude/hooks/old.ps1"'
    world.settings({'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [{'type': 'command', 'command': command}]}]}})
    world.live_file('hooks/old.ps1', 'old')
    items = items_of(world)
    assert items['hooks/old.ps1'].action == 'remove (retired)'
    assert items[f'settings:hooks.SessionStart.compact:{command}'].action == 'remove (retired)'


def test_a_retired_settings_key_is_removed_and_the_other_keys_stay(tmp_path):
    # j96: sinter:retire "settings" = dotted key paths; the plan shows the key, absent -> no line.
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': ['extraKnownMarketplaces.ponytail']}})
    world.settings({'extraKnownMarketplaces': {'ponytail': {'source': {'source': 'github', 'repo': 'x/ponytail'}},
                                               'sinter-mods': {'source': {'source': 'directory', 'path': 'p'}}},
                    'env': {'A': '1'}})
    items = items_of(world)
    assert items['settings:extraKnownMarketplaces.ponytail'].action == 'remove (retired)'
    assert not [each for each in items if 'sinter-mods' in each or each == 'settings:env.A']
    world.settings({'env': {'A': '1'}})
    assert 'settings:extraKnownMarketplaces.ponytail' not in items_of(world)


PONYTAIL = 'extraKnownMarketplaces.ponytail'


def ponytail_record(world, repo='x/ponytail'):
    """The record owns both leaves of the retired marketplace (installed when Sinter still set them)."""
    recorded(world, settings={
        f'{PONYTAIL}.source.source': {'path': PONYTAIL.split('.') + ['source', 'source'], 'hook': False, 'value': 'github'},
        f'{PONYTAIL}.source.repo': {'path': PONYTAIL.split('.') + ['source', 'repo'], 'hook': False, 'value': repo}})


def test_a_retired_object_whose_every_leaf_is_recorded_goes_by_its_leaves_alone(tmp_path):
    # j96 M2: the covered branch; the recorded leaves are planned, so no second line for the parent.
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': [PONYTAIL]}})
    ponytail_record(world)
    world.settings({'extraKnownMarketplaces': {'ponytail': {'source': {'source': 'github', 'repo': 'x/ponytail'}}}})
    items = items_of(world)
    assert items[f'settings:{PONYTAIL}.source.source'].action == 'remove'
    assert items[f'settings:{PONYTAIL}.source.repo'].action == 'remove'
    assert f'settings:{PONYTAIL}' not in items


def test_an_edited_recorded_leaf_keeps_the_retired_object_out_of_the_plan(tmp_path):
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': [PONYTAIL]}})
    ponytail_record(world)
    world.settings({'extraKnownMarketplaces': {'ponytail': {'source': {'source': 'github', 'repo': 'mine/ponytail'}}}})
    items = items_of(world)
    assert items[f'settings:{PONYTAIL}.source.repo'].action == 'edited'
    assert f'settings:{PONYTAIL}' not in items


def test_a_retired_object_with_a_key_the_record_does_not_own_is_retired_too(tmp_path):
    # j96 M1: {source, autoUpdate}: the leaves go, then the object, else a sourceless stub waits for the next install.
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': [PONYTAIL]}})
    ponytail_record(world)
    world.settings({'extraKnownMarketplaces': {'ponytail': {'source': {'source': 'github', 'repo': 'x/ponytail'},
                                                            'autoUpdate': True}}})
    items = list(items_of(world))
    assert items.index(f'settings:{PONYTAIL}') > items.index(f'settings:{PONYTAIL}.source.repo')  # leaves first


def test_a_sibling_key_a_non_dict_parent_and_no_settings_file_add_no_retire_line(tmp_path):
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': [PONYTAIL]}})
    assert not [each for each in items_of(world) if each.startswith('settings:')]  # no settings.json
    world.settings({'extraKnownMarketplaces': {'ponytail-x': {'source': {'source': 'github', 'repo': 'x/y'}}}})
    assert not [each for each in items_of(world) if each.startswith('settings:')]
    world.settings({'extraKnownMarketplaces': 'not an object'})
    assert not [each for each in items_of(world) if each.startswith('settings:')]
    world.settings({'extraKnownMarketplaces': ['ponytail']})
    assert not [each for each in items_of(world) if each.startswith('settings:')]


@pytest.mark.parametrize('bad', ['extraKnownMarketplaces.ponytail', [1], {'a': 'b'}])
def test_a_retire_settings_field_that_is_not_a_list_of_strings_is_refused_by_name(tmp_path, bad):
    # j96 M3: a string would split into characters, a number would raise AttributeError at split.
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': bad}})
    with pytest.raises(config.Refusal, match='sinter:retire.*settings.*list of'):
        items_of(world)


def test_a_retired_file_outside_the_config_dir_is_refused(tmp_path):
    world = World(tmp_path)
    world.shared({'sinter:retire': {'files': ['{home}/elsewhere.txt']}})
    with pytest.raises(config.Refusal, match='outside'):
        items_of(world)


def test_the_plan_text_names_each_change_counts_the_same_and_shows_claude_md_line_endings(tmp_path):
    world = World(tmp_path)
    world.sinter_file('hooks/h.py', 'H')
    world.live_file('CLAUDE.md', b'# One\r\n\r\nText.\r\n')
    context = config.load(world.sinter, world.env, 'home')
    text = '\n'.join(plan.format_plan(context, plan.build(context, plan.load_record(world.claude))))
    assert 'add      hooks/h.py' in text
    assert 'edited   CLAUDE.md (no record): line endings only (CRLF -> LF)' in text
    assert '--discard CLAUDE.md' in text
    # The first apply has no record to name the machine: the printed command must carry it (acceptance, Task 9).
    assert 'sinter.py install --machine home --apply' in text


SESSIONS_HOOKS = {'hooks': {
    'SessionEnd': [{'matcher': 'clear', 'hooks': [
        {'type': 'command', 'command': '{python} "{claude}/hooks/compact-handoff.py"'},
        {'type': 'command', 'command': '{python} "{claude}/skills/sessions/sessions.py" after-clear'}]}],
    'PreToolUse': [{'matcher': 'AskUserQuestion', 'hooks': [
        {'type': 'command', 'command': '{python} "{claude}/skills/sessions/sessions.py" remote --hook'}]}],
    'Stop': [{'hooks': [  # j291
        {'type': 'command', 'command': '{python} "{claude}/skills/sessions/sessions.py" background --hook'}]}]}}
ASK = 'settings:hooks.PreToolUse.AskUserQuestion:'


def sessions_world(tmp_path, skills):
    world = World(tmp_path)
    world.sinter_file('skills/sessions/skill/SKILL.md', 'S')
    world.shared(SESSIONS_HOOKS)
    world.machine({'root': 'C:/Dev', 'skills': skills, 'rules': ['one']})
    return world


def test_a_list_without_sessions_gets_no_hook_that_runs_its_script(tmp_path):
    items = items_of(sessions_world(tmp_path, []))
    assert not any(each.startswith(ASK) for each in items)
    assert not any('after-clear' in each for each in items)
    assert not any('background --hook' in each for each in items)
    assert any('compact-handoff' in each for each in items)  # a hook naming no skill stays


def test_a_list_with_sessions_keeps_both_hooks(tmp_path):
    items = items_of(sessions_world(tmp_path, ['sessions']))
    assert any(each.startswith(ASK) for each in items) and any('after-clear' in each for each in items)
    assert any('background --hook' in each for each in items)


def test_dropping_sessions_plans_its_recorded_hooks_as_removals(tmp_path):
    world = sessions_world(tmp_path, ['sessions'])
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']})
    actions = {item_id: item.action for item_id, item in items_of(world).items()}
    assert [action for item_id, action in actions.items() if item_id.startswith(ASK)] == ['remove']
    assert [action for item_id, action in actions.items() if 'after-clear' in item_id] == ['remove']
    assert [action for item_id, action in actions.items() if 'background --hook' in item_id] == ['remove']


def test_the_plan_notes_a_rule_or_skill_that_runs_sessions_py_without_the_sessions_skill(tmp_path):
    world = sessions_world(tmp_path, ['tracker'])
    world.sinter_file('rules/one.md', '# One\n\nRun `sessions.py busy` first.\n')
    world.sinter_file('skills/tracker/skill/SKILL.md', 'Step: sessions.py project p1 --json')
    text = world.run('install', '--machine', 'home')[1]
    assert '  note: rule one needs the sessions skill' in text
    assert '  note: skill tracker needs the sessions skill' in text
    world.machine({'root': 'C:/Dev', 'skills': ['tracker', 'sessions'], 'rules': ['one']})
    assert 'needs the sessions skill' not in world.run('install', '--machine', 'home')[1]


def test_the_plan_notes_the_worktree_hook_without_the_sessions_skill(tmp_path):
    """T4b-M6: hooks/worktree-create.py loads the sessions skill's room check; without the skill it refuses every tree."""
    world = World(tmp_path)
    world.sinter_file('skills/sessions/skill/SKILL.md', 'S')
    world.shared({'hooks': {'WorktreeCreate': [{'hooks': [
        {'type': 'command', 'command': '{python} "{claude}/hooks/worktree-create.py"'}]}]}})
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']})
    assert '  note: hook worktree-create needs the sessions skill' in world.run('install', '--machine', 'home')[1]
    world.machine({'root': 'C:/Dev', 'skills': ['sessions'], 'rules': ['one']})
    assert 'needs the sessions skill' not in world.run('install', '--machine', 'home')[1]


def test_the_machines_own_part_ends_claude_md_and_is_never_recorded(tmp_path):
    world = World(tmp_path)
    without = items_of(world)['CLAUDE.md'].new
    assert without == b'# One\n\nText.\n'  # no own.md: as before, byte for byte
    world.live_file('sinter/own.md', b'# Mine\r\n\r\nMy rules.\r\n')
    assert items_of(world)['CLAUDE.md'].new == b'# One\n\nText.\n# Mine\n\nMy rules.\n'
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    record = plan.load_record(world.claude)
    assert not any('own' in each for each in record.files)
    assert world.live_bytes('sinter/own.md') == b'# Mine\r\n\r\nMy rules.\r\n'


def test_a_claude_md_with_no_record_names_own_md_as_the_way_to_keep_it(tmp_path):
    world = World(tmp_path)
    world.live_file('CLAUDE.md', '# Mine\n')
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 1 and 'sinter/own.md' in out
    assert 'sinter/own.md' in world.run('install', '--machine', 'home')[1]


def test_old_record_field_read(tmp_path, monkeypatch):
    monkeypatch.setattr(plan, 'FORMER_RECORD_FIELDS', {'before_old': 'before_sinter'})
    world = World(tmp_path)
    path = plan.record_path(world.claude)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'machine': 'home', 'before_old': '2026-10-15_093000'}), encoding='utf-8')
    assert plan.load_record(world.claude).before_sinter == '2026-10-15_093000'
    path.write_text(json.dumps({'machine': 'home', 'before_old': 'old', 'before_sinter': 'new'}), encoding='utf-8')
    assert plan.load_record(world.claude).before_sinter == 'new'  # the current field wins
    record = plan.Record(machine='home', before_sinter='2026-10-15_093000')
    assert json.loads(plan.record_json(record))['before_sinter'] == '2026-10-15_093000'  # written under the current name
    assert 'before_old' not in plan.record_json(record).decode()


def test_full_record_prefixes_hold_both(monkeypatch):
    monkeypatch.setattr(plan, 'FORMER_RECORD_PREFIXES', ('oldname/notice/',))
    prefixes = plan.full_record_prefixes()
    assert set(plan.FULL_RECORD_PREFIXES) <= set(prefixes) and 'oldname/notice/' in prefixes
    assert 'oldname/notice/x.py'.startswith(prefixes) and 'hooks/x.py'.startswith(prefixes)
    assert not 'agents/x.md'.startswith(prefixes)
