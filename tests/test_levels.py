"""Usage levels: the rule text each level's machine reads, and adopt of a CLAUDE.md rendered for a level."""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import datetime

import pytest

from helpers import ROOT, World
from sinterlib import config, level_note, levels, plan, profile_tier

NOW = datetime(2026, 12, 22, 9, 30, 0)
ALL_LEVELS = (None, *levels.LEVELS)
RULES = json.loads((ROOT / 'machines' / 'windows.json').read_text(encoding='utf-8'))['rules']
EXTENDED = b'`extended` tier E.\n\n| e |\n\nFable E.\n\n'
FULL = b'`full` tier F.\n\n| f |\n\nFable F.\n\n'
STANDARD = b'`standard` tier S.\n\n| s |\n\n'
TOP, SHARED = b'# Agents\n\nTop.\n\n', b'Shared: `full` tier, `extended` tier.\n\nMore.\n'


def shipped(rule: str) -> bytes:
    return (ROOT / 'rules' / f'{rule}.md').read_bytes().replace(b'\r\n', b'\n')


def rendered(level) -> dict:
    """Rule name -> its text on a machine of `level` with every rule file Sinter ships."""
    context = config.load(ROOT, {'USERPROFILE': 'C:/Users/X'}, 'windows')
    names = [path.stem for path in sorted((ROOT / 'rules').glob('*.md'))]
    return dict(config.rule_parts(replace(context, machine={
        **context.machine, 'rules': names, 'profile': {'tier': level} if level else {}})))


def test_the_levels_are_numbered_in_order_and_only_full_has_no_settings_of_its_own():
    assert [levels.number(level) for level in ('economy', 'standard', 'full', 'extended')] == [1, 2, 3, 4]
    assert [levels.settings_file(level) for level in (None, 'full')] == [None, None]
    assert levels.settings_file('economy') == 'settings/levels/economy.json'


def test_each_replaced_text_is_in_its_shipped_rule_once():
    assert all(set(pair.levels) <= set(levels.LEVELS) for pair in levels.PAIRS)
    for pair in levels.PAIRS:
        assert shipped(pair.rule).count(pair.old.encode('utf-8')) == 1, (pair.rule, pair.levels, pair.old[:60])


@pytest.mark.parametrize('level', levels.LEVELS)
def test_each_level_reads_its_own_text_of_the_shipped_rules(level):
    parts = rendered(level)
    for pair in levels.PAIRS:
        text = parts[pair.rule].decode('utf-8')
        if level in pair.levels:
            assert pair.old not in text and pair.new in text, pair.old[:60]
    heads = [line for line in parts['agents'].decode('utf-8').splitlines() if ' tier (' in line and line[0] == '`']
    assert len(heads) == 1 and heads[0].startswith(f'`{level}` tier') and profile_tier.SESSIONS_EFFORT.search(heads[0])


def test_no_level_reads_more_words_than_full():
    words = {level: sum(len(data.split()) for data in rendered(level).values()) for level in levels.LEVELS}
    assert max(words.values()) == words['full'], words


def test_extended_is_full_with_three_rows_its_heading_and_its_settings_file():
    full, extended = rendered('full'), rendered('extended')
    changed = [(name, one, other) for name in full
               for one, other in zip(full[name].splitlines(), extended[name].splitlines(), strict=True) if one != other]
    assert [name for name, _, _ in changed] == ['agents'] * 4 + ['compacting']
    assert all(b'`opus`' in other for _, _, other in changed[:4])
    assert [other.split(b'|')[1].split(b' (')[0].split(b':')[0].strip() for _, _, other in changed[1:4]] == [
        b'Review of one feature', b'Re-review of a fix', b'Build']


def test_a_level_keeps_only_its_row_set_and_no_tier_leaves_out_only_the_extended_one():
    data = TOP + EXTENDED + FULL + STANDARD + SHARED
    assert config.agents_for_tier(data, 'full') == TOP + FULL + SHARED
    assert config.agents_for_tier(data, 'extended') == TOP + EXTENDED + SHARED
    for level in ('economy', 'standard'):
        assert config.agents_for_tier(data, level) == TOP + STANDARD + SHARED
    assert config.agents_for_tier(data, None) == TOP + FULL + STANDARD + SHARED


def test_an_agents_rule_without_the_extended_row_set_serves_every_other_level():
    data = TOP + FULL + STANDARD + SHARED
    assert config.agents_for_tier(data, 'full') == TOP + FULL + SHARED
    assert config.agents_for_tier(data, 'economy') == TOP + STANDARD + SHARED
    assert config.agents_for_tier(data, None) == data
    with pytest.raises(config.Refusal, match='`extended` tier'):
        config.agents_for_tier(data, 'extended')


def world_with(tmp_path, level, rules, stubs=None) -> World:
    """A machine of `level` on a copy of the shipped rules, or on `stubs` alone (rule name -> text)."""
    world = World(tmp_path)
    if stubs is None:
        shutil.copytree(ROOT / 'rules', world.sinter / 'rules', dirs_exist_ok=True)
        (world.sinter / 'rules' / 'one.md').unlink()
    for name, text in (stubs or {}).items():
        world.sinter_file(f'rules/{name}.md', text)
    world.machine({'root': '{home}/dev', 'rules': list(rules),
                   'profile': {'tier': level} if level else {'reviews_code': False}})
    return world


OLD_WINDOW = 'Set under `settings/shared.json`.\n'


@pytest.mark.parametrize('text', ['# Compacting\n\nReworded.\n', f'# Compacting\n\n{OLD_WINDOW}{OLD_WINDOW}'])
def test_a_rule_without_the_replaced_text_exactly_once_is_refused(tmp_path, text):
    world = world_with(tmp_path, 'standard', ['profile', 'compacting'], {'compacting': text})
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'Rule "compacting" no longer holds the text level "standard" replaces. Nothing' in out, out
    assert world.live_bytes('CLAUDE.md') is None


def test_a_level_whose_list_has_no_rule_to_replace_text_in_renders(tmp_path):
    world = world_with(tmp_path, 'standard', ['profile', 'one'], {})
    assert config.assemble_rules(config.load(world.sinter, world.env, 'home')).endswith(b'# One\n\nText.\n')


def installed(tmp_path, level) -> tuple[World, dict]:
    """The world after an install of the shipped rules, and the bytes of its rules and list."""
    world = world_with(tmp_path, level, RULES)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    return world, kept(world)


def kept(world) -> dict:
    paths = [*(world.sinter / 'rules').iterdir(), world.sinter / 'machines' / 'home.json']
    return {path.name: path.read_bytes() for path in paths}


def edit_live(world, *swaps):
    live = world.live_bytes('CLAUDE.md')
    for old, new in swaps:
        assert live.count(old) == 1, old
        live = live.replace(old, new)
    world.live_file('CLAUDE.md', live)


@pytest.mark.parametrize('level', ALL_LEVELS)
def test_adopt_of_an_unedited_claude_md_writes_nothing_into_sinter(tmp_path, level):
    world, before = installed(tmp_path, level)
    code, out = world.run('adopt', 'CLAUDE.md')
    assert (code, out.strip()) == (0, 'CLAUDE.md already matches Sinter.')
    assert kept(world) == before


def test_adopt_keeps_every_section_of_an_edited_rule_around_a_new_heading(tmp_path):
    world, before = installed(tmp_path, 'standard')
    edit_live(world, (b'\n## Owner-only list and stop\n', b'\nMine.\n\n## Owner-only list and stop\n'),
              (b'\n## Defaults\n', b'\n## Typed here\n\nT.\n\n## Defaults\n\nMine too.\n'))
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and 'Updated: rules/working-with-the-user.md' in out and 'Not adopted' not in out, out
    after = kept(world)
    was = before['working-with-the-user.md'].replace(b'\r\n', b'\n')
    assert after.pop('working-with-the-user.md') == was.replace(
        b'\n## Owner-only list and stop\n', b'\nMine.\n\n## Owner-only list and stop\n').replace(
        b'\n## Defaults\n', b'\n## Defaults\n\nMine too.\n')
    assert after.pop('typed-here.md') == b'## Typed here\n\nT.\n\n'
    assert json.loads(after.pop('home.json'))['rules'] == [*RULES, 'typed-here']
    assert after == {name: data for name, data in before.items() if name in after}


@pytest.mark.parametrize('level', ALL_LEVELS)
def test_adopt_of_an_edited_agents_section_says_where_to_edit_it(tmp_path, level):
    world, before = installed(tmp_path, level)
    edit_live(world, (b'- Unsure -> the higher.\n', b'- Unsure -> ask.\n'))
    code, out = world.run('adopt', 'CLAUDE.md')
    assert (code, out.strip()) == (0, "Not adopted: rules/agents.md holds every level's text: edit it there; install "
                                      "puts Sinter's text back.")
    assert kept(world) == before


@pytest.mark.parametrize('heading', [b'## Rounds', b'## Defaults'])  # a new part; a heading another listed rule has
def test_adopt_refuses_a_heading_typed_inside_a_rule_the_level_alters(tmp_path, heading):
    world, before = installed(tmp_path, 'standard')
    edit_live(world, (b'\n## Defaults\n', b'\nMine.\n'),
              (b'\nReview rounds:\n', b'\n' + heading + b'\n\nReview rounds:\n'))
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 1 and f'The heading "{heading.decode()}" stands inside the text of rules/agents.md' in out, out
    assert kept(world) == before


def test_adopt_waits_while_the_list_names_another_level_than_the_installed_one(tmp_path):
    world = level_world(tmp_path, 'standard')
    install(world)
    name_level(world, 'full')
    world.live_file('CLAUDE.md', world.live_bytes('CLAUDE.md') + b'Mine.\n')
    live = world.settings()
    live['modelSettings']['opus']['autoCompactWindow'] = 9
    world.settings(live)
    before = {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    for item in ('CLAUDE.md', 'settings:modelSettings.opus.autoCompactWindow'):
        code, out = world.run('adopt', item)
        assert code == 1 and 'python sinter.py profile --tier standard, then adopt again.' in out, out
        assert 'python sinter.py profile --tier full --apply. Nothing was written.' in out
    assert {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()} == before
    name_level(world, 'standard')
    assert world.run('adopt', 'CLAUDE.md')[0] == 0
    assert world.sinter.joinpath('rules/one.md').read_bytes().endswith(b'Mine.\n')


def test_adopt_never_gives_a_typed_section_to_a_rule_this_machine_lacks(tmp_path):
    rules = [name for name in RULES if name != 'working-with-the-user']
    world = world_with(tmp_path, 'full', rules)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    before = kept(world)
    world.live_file('CLAUDE.md', world.live_bytes('CLAUDE.md') + b'## Defaults\n\nMine.\n')
    assert world.run('adopt', 'CLAUDE.md')[0] == 0
    after = kept(world)
    assert after['working-with-the-user.md'] == before['working-with-the-user.md']
    assert after['defaults.md'] == b'## Defaults\n\nMine.\n'


def test_a_heading_two_listed_rules_share_goes_back_to_the_rule_it_stands_in(tmp_path):
    stubs = {'one': '# One\n\nText.\n## Notes\n\nOf one.\n', 'two': '# Two\n\nText.\n## Notes\n\nOf two.\n'}
    world = world_with(tmp_path, 'full', ['profile', 'one', 'two'], stubs)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    before = kept(world)
    assert world.run('adopt', 'CLAUDE.md')[1].strip() == 'CLAUDE.md already matches Sinter.'
    assert kept(world) == before
    edit_live(world, (b'Of one.', b'Of one, edited.'))
    assert 'Updated: rules/one.md' in world.run('adopt', 'CLAUDE.md')[1]
    assert kept(world) == {**before, 'one.md': before['one.md'].replace(b'Of one.', b'Of one, edited.')}


# --- the settings of a level ---

ALIASES = ('opus', 'fable', 'sonnet', 'haiku')
SHARED_SETTINGS = {'env': {'SINTER_FABLE_SHARE': '50'},
                   'modelSettings': {alias: {'autoCompactWindow': 400} for alias in ALIASES}}


def settings_of(name: str) -> dict:
    return json.loads((ROOT / 'settings' / name).read_text(encoding='utf-8'))


def paths(node: dict, lead=()) -> dict:
    out = {}
    for key, value in node.items():
        out.update(paths(value, (*lead, key)) if isinstance(value, dict) else {(*lead, key): value})
    return out


def test_a_level_file_sets_only_windows_and_the_fable_share_and_shared_holds_every_key():
    """A key shared.json lacks would have to be pruned on a step to `full`."""
    shared = paths(settings_of('shared.json'))
    windows = {('modelSettings', alias, 'autoCompactWindow') for alias in ALIASES}
    share = {('env', 'SINTER_FABLE_SHARE')}
    for level, keys in (('economy', windows | share), ('standard', windows | share), ('extended', windows)):
        own = paths(settings_of(f'levels/{level}.json'))
        assert set(own) == keys and keys <= set(shared), level


def machine_settings(tmp_path, level) -> dict:
    """What an install of the shipped windows list writes into settings.json at `level`."""
    listed = json.loads((ROOT / 'machines' / 'windows.json').read_text(encoding='utf-8'))
    source = tmp_path / 'list.json'
    source.write_text(json.dumps({**listed, 'profile': {'tier': level} if level else {}}), encoding='utf-8')
    return config.desired_settings(config.load(ROOT, {'USERPROFILE': 'C:/Users/X'}, 'local', machine_file=source))


def test_the_windows_rise_with_the_level_and_full_is_what_no_level_gets(tmp_path):
    wanted = {level: machine_settings(tmp_path, level) for level in ALL_LEVELS}
    for alias in ALIASES:
        sizes = [wanted[level]['modelSettings'][alias]['autoCompactWindow'] for level in levels.LEVELS]
        assert sizes == sorted(set(sizes)), sizes
    shared = settings_of('shared.json')['env']['SINTER_FABLE_SHARE']
    assert [wanted[level]['env']['SINTER_FABLE_SHARE'] for level in levels.LEVELS] == ['0', '0', shared, shared]
    assert wanted['full'] == wanted[None]


def level_world(tmp_path, level, **machine) -> World:
    """A small shared.json, the shipped level files, and rules that hold no replaced text."""
    world = World(tmp_path)
    world.shared(SHARED_SETTINGS)
    for path in (ROOT / 'settings' / 'levels').glob('*.json'):
        world.sinter_file(f'settings/levels/{path.name}', path.read_bytes())
    name_level(world, level, **machine)
    return world


def name_level(world, level, **machine):
    profile = {'profile': {'tier': level}} if level else {}
    world.machine({'root': '{home}/dev', 'rules': ['one'], **profile, **machine})


def install(world, *more) -> str:
    code, out = world.run('install', '--machine', 'home', '--apply', *more, now=NOW)
    assert code == 0, out
    return out


def record_of(world) -> dict:
    return json.loads(plan.record_path(world.claude).read_text(encoding='utf-8'))


def test_a_step_to_full_puts_the_shared_values_back_and_the_record_names_the_level(tmp_path):
    world = level_world(tmp_path, 'standard')
    install(world)
    standard = settings_of('levels/standard.json')
    assert world.settings() == standard and record_of(world)['level'] == 'standard'
    name_level(world, 'full')
    install(world)
    assert world.settings() == SHARED_SETTINGS and record_of(world)['level'] == 'full'
    name_level(world, None)
    install(world)
    assert world.settings() == SHARED_SETTINGS and 'level' not in record_of(world)


def test_a_machines_own_window_beats_its_level(tmp_path):
    world = level_world(tmp_path, 'economy', settings={'modelSettings': {'opus': {'autoCompactWindow': 7}}})
    install(world)
    live = world.settings()['modelSettings']
    assert live['opus'] == {'autoCompactWindow': 7}
    assert live['sonnet'] == settings_of('levels/economy.json')['modelSettings']['sonnet']


def test_a_level_without_its_settings_file_is_refused_only_where_the_install_writes_settings(tmp_path):
    world = level_world(tmp_path, 'economy')
    (world.sinter / 'settings/levels/economy.json').unlink()
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'settings/levels/economy.json' in out and world.live_bytes('CLAUDE.md') is None, out
    antigravity = config.HarnessChoice(config.ANTIGRAVITY, True)
    assert config.load(world.sinter, world.env, 'home', harness=antigravity).level_settings is None
    name_level(world, 'economy', install='files')
    install(world)
    assert record_of(world)['level'] == 'economy' and world.settings() is None


def test_adopt_of_a_value_the_level_sets_goes_to_the_levels_file(tmp_path):
    world = level_world(tmp_path, 'extended')
    install(world)
    live = world.settings()
    live['modelSettings']['opus']['autoCompactWindow'] = 9
    live['env']['SINTER_FABLE_SHARE'] = '60'
    world.settings(live)
    shared = (world.sinter / 'settings/shared.json').read_bytes()
    code, out = world.run('adopt', 'settings:modelSettings.opus.autoCompactWindow')
    assert code == 0 and 'into settings/levels/extended.json' in out, out
    held = json.loads((world.sinter / 'settings/levels/extended.json').read_text(encoding='utf-8'))
    assert held['modelSettings']['opus'] == {'autoCompactWindow': 9} and 'env' not in held
    assert (world.sinter / 'settings/shared.json').read_bytes() == shared
    code, out = world.run('adopt', 'settings:env.SINTER_FABLE_SHARE')  # this level leaves it to shared.json
    assert code == 0 and 'into settings/shared.json' in out, out


def from_before_levels(world):
    """The machine as an install from before levels left it: no level in the record, the shipped `standard` line."""
    path = world.claude / 'CLAUDE.md'
    old = path.read_bytes().replace(b'`standard` tier (Max 5x', b'`standard` tier (Pro, Max 5x')
    path.write_bytes(old)
    record = record_of(world)
    record.pop('level', None)
    record['files']['CLAUDE.md'] = plan.sha(old)
    plan.record_path(world.claude).write_text(json.dumps(record), encoding='utf-8')


def test_a_machine_that_ran_standard_before_levels_reads_what_changed_once(tmp_path):
    world = world_with(tmp_path, 'standard', RULES)
    install(world)
    from_before_levels(world)
    assert b'`standard` tier (Pro, Max 5x' in world.live_bytes('CLAUDE.md')
    assert level_note.UPGRADE in world.run('install')[1]
    assert level_note.UPGRADE in install(world)
    assert level_note.UPGRADE not in world.run('install')[1] and level_note.UPGRADE not in install(world)


@pytest.mark.parametrize('before', [None, 'full'])
def test_a_machine_moving_to_standard_does_not_read_the_upgrade_line(tmp_path, before):
    world = world_with(tmp_path, before, RULES)
    assert level_note.UPGRADE not in install(world)
    from_before_levels(world)
    world.machine({'root': '{home}/dev', 'rules': RULES, 'profile': {'tier': 'standard'}})
    assert level_note.UPGRADE not in world.run('install')[1] and level_note.UPGRADE not in install(world)


def test_the_upgrade_line_is_for_a_full_claude_code_install_alone(tmp_path):
    world = world_with(tmp_path, 'standard', RULES)
    install(world)
    from_before_levels(world)
    record = plan.load_record(world.claude)
    context = config.load(world.sinter, world.env, 'home', record)
    assert level_note.upgrade_lines(context, record) == [level_note.UPGRADE]
    for harness in (config.CODEX, config.ANTIGRAVITY):
        assert level_note.upgrade_lines(replace(context, harness=harness), record) == []
    files = replace(context, machine={**context.machine, 'install': 'files'})
    assert level_note.upgrade_lines(files, record) == [] == level_note.upgrade_lines(context, plan.Record())


def test_an_own_agents_rule_without_the_replaced_text_is_refused_by_name_and_nothing_is_written(tmp_path):
    own = (TOP + FULL + STANDARD + SHARED).decode('utf-8')
    world = world_with(tmp_path, 'full', ['profile', 'agents'], {'agents': own})
    install(world)  # stands in for the `standard` install of before, which took any agents rule with both row sets
    from_before_levels(world)
    world.machine({'root': '{home}/dev', 'rules': ['profile', 'agents'], 'profile': {'tier': 'standard'}})
    before = {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    code, out = world.run('install', '--apply', now=NOW)
    assert code == 1 and 'Rule "agents" no longer holds the text level "standard" replaces. Nothing was written.' in out
    assert {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()} == before


def test_the_sessions_skill_names_the_same_levels():
    # Read, never imported: the skill's modules resolve only beside each other.
    source = (ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_level.py').read_text(encoding='utf-8')
    values = [ast.literal_eval(node.value) for node in ast.parse(source).body
              if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == 'LEVELS']
    assert values == [levels.LEVELS]


SKILL = ROOT / 'skills' / 'sessions' / 'skill'
LEVEL_SCRIPT = ROOT / 'mods' / 'sinter-extension' / 'sinterLevel.ts'


def test_the_extension_names_the_same_levels_and_says_the_same_scope():
    script = LEVEL_SCRIPT.read_text(encoding='utf-8')
    skill = {ast.unparse(node.targets[0]): node.value for node in ast.parse(
        (SKILL / 'sessions_level.py').read_text(encoding='utf-8')).body if isinstance(node, ast.Assign)}
    for name in ('LEVELS', 'ONE_FOLDER', 'SEVERAL_FOLDERS'):
        found = re.search(rf'^const {name} = (.+?)(?: as const)?\n(?! )', script, re.MULTILINE | re.DOTALL)[1]
        assert ast.literal_eval(f'({found.replace(" +", "")})') in (
            ast.literal_eval(skill[name]), list(levels.LEVELS)), name


def test_the_extension_sees_several_claude_folders_as_the_skill_does(tmp_path):
    node = shutil.which('node')
    if node is None:
        pytest.skip('no Node here')
    cases = []
    for name, others, config in (('one', [], None), ('spelled', [], '.claude/../.claude'), ('empty', ['.claude-work'], None),
                                 ('two', ['.claude-work/sinter/installed.json'], None), ('elsewhere', [], 'other')):
        home = tmp_path / name
        (home / '.claude').mkdir(parents=True)
        for other in others:
            (home / other).mkdir(parents=True)
        cases.append([str(home), str(home / config) if config else None])
    python = ('import json, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import sessions_level; '
              'print(json.dumps([sessions_level.several_folders(Path(home), Path(config or home + "/.claude") / "sinter") '
              'for home, config in json.loads(sys.argv[2])]))')
    script = ('const { severalFolders } = require(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])'
              '.map(([home, config]) => severalFolders({ CLAUDE_CONFIG_DIR: config ?? undefined }, home))))')
    answers = [json.loads(subprocess.run([*command, json.dumps(cases)], capture_output=True, text=True, check=True,
                                         timeout=60, env=os.environ).stdout)
               for command in ([sys.executable, '-c', python, str(SKILL)],
                               [node, '-e', script, str(LEVEL_SCRIPT.with_suffix('.js'))])]
    assert answers == [[False, False, False, True, True]] * 2
