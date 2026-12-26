"""j104/j106: machine lists named by kind (windows, macos, linux, linux-sandbox; cloud, j131), none holding a
person's profile or projects folder; a machine's own bits in its local list <sinter>/machine.local.json, laid over the
kind its `base` names; an old list name maps to its kind with a notice."""
import json
from datetime import datetime

from helpers import ROOT, World
from sinterlib import apply as applying
from sinterlib import config, notice, plan, status
from sinterlib.config import posix

NOW = datetime(2026, 11, 12, 9, 0, 0)
KINDS = {'windows', 'macos', 'linux', 'linux-sandbox', 'cloud'}
KIND = {'system': 'windows', 'python': 'python', 'skills': [], 'third_party': [], 'rules': ['profile', 'one'],
        'settings': {}}
PROFILE = {'reviews_code': False, 'tier': 'full', 'languages': ['Python']}
OWN = {'base': 'windows', 'root': '{home}/projects', 'profile': PROFILE}
NOTICE = 'Machine list "home" is now "windows".'


def kind_world(tmp_path, own=None):
    """A World as Sinter is now: the windows kind list, home.json gone; `own` as <sinter>/machine.local.json."""
    world = World(tmp_path)
    (world.sinter / 'machines' / 'home.json').unlink()
    world.machine(KIND, 'windows')
    (world.home / 'projects').mkdir()
    if own is not None:
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps(own))
    return world


def read(world, rel):
    return json.loads((world.sinter / rel).read_text(encoding='utf-8'))


def test_sinter_ships_one_list_per_kind_and_none_named_for_a_place():
    names = {path.stem for path in (ROOT / 'machines').glob('*.json')}
    assert names == KINDS
    assert not [name for name in names if 'work' in name]


def test_no_kind_list_holds_a_persons_profile_or_projects_folder():
    for path in (ROOT / 'machines').glob('*.json'):
        listed = json.loads(path.read_text(encoding='utf-8'))
        assert 'profile' not in listed, path.name  # none: the profile rule's generic lines
        assert listed.get('root', config.ROOT_DEFAULT) == config.ROOT_DEFAULT, path.name
        assert 'base' not in listed, path.name


def test_each_old_name_maps_to_a_kind_list_sinter_ships():
    assert config.LIST_RENAMES == {'home': 'windows', 'work-windows': 'windows', 'macbook': 'macos',
                                   'work-ubuntu': 'linux-sandbox'}
    for old, new in config.LIST_RENAMES.items():
        assert not (ROOT / 'machines' / f'{old}.json').exists(), old
        assert new in KINDS, old


def old_root_here(monkeypatch, root='{home}/projects'):
    """The old `home` list's projects folder as this test's world has it (the table holds Sinter's real old lists)."""
    monkeypatch.setitem(config.OLD_LISTS['home'], 'root', root)


def nothing_written(world):
    return not (world.claude / 'CLAUDE.md').exists() and not (world.claude / 'sinter' / 'installed.json').exists()


def test_the_old_lists_table_holds_only_a_generic_root_per_old_name():
    assert set(config.OLD_LISTS) <= set(config.LIST_RENAMES)
    for old, own in config.OLD_LISTS.items():
        assert set(own) == {'root'}, old  # no profile, extensions or settings: those are a machine's own


def test_an_old_name_with_no_table_entry_installs_its_kind_with_the_notice_and_the_default_root(tmp_path, monkeypatch):
    monkeypatch.delitem(config.OLD_LISTS, 'macbook', raising=False)
    world = World(tmp_path)
    (world.sinter / 'machines' / 'home.json').unlink()
    world.machine({**KIND, 'system': 'darwin'}, 'macos')
    code, out = world.run('install', '--machine', 'macbook', now=NOW)  # no local list: refused with the default root
    assert code == 1 and nothing_written(world), out
    assert out.startswith('Machine list "macbook" is now "macos"') and f'"root": "{config.ROOT_DEFAULT}"' in out, out
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'macos', 'root': config.ROOT_DEFAULT}))
    code, out = world.run('install', '--machine', 'macbook', now=NOW)
    assert code == 0 and out.splitlines()[0] == 'Machine list "macbook" is now "macos".', out


def test_an_old_list_name_maps_to_its_kind_with_a_notice(tmp_path, monkeypatch):
    old_root_here(monkeypatch)
    world = kind_world(tmp_path, OWN)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    lines = out.splitlines()
    assert lines[0] == NOTICE and out.count('is now') == 1, out
    assert lines[1].startswith('Machine "windows" (machines/windows.json + '), out
    assert 'Write it: sinter.py install --machine windows --apply' in out


def test_an_old_name_with_no_local_list_is_refused_and_nothing_written(tmp_path):
    """Ruling (j104 fix 1): an install never quietly changes a machine's projects folder or profile."""
    world = kind_world(tmp_path)
    for argv in (('install', '--machine', 'home'), ('install', '--machine', 'home', '--apply')):
        code, out = world.run(*argv, now=NOW)
        assert code == 1 and nothing_written(world), (argv, out)
        assert out.startswith('Machine list "home" is now "windows"'), out
        assert f'{posix(world.sinter)}/{config.LOCAL_LIST_DEFAULT}' in out and 'Nothing was written.' in out, out
        assert '"base": "windows"' in out and '"root": "C:/Dev"' in out and '"profile"' not in out, out
        assert 'then: sinter.py install --machine windows' in out, out
    code, out = world.run('install', '--machine', 'windows')  # a new name with no local list: generic, no refusal
    assert code == 0 and out.startswith('Machine "windows": '), out


def test_an_old_name_with_a_local_list_on_another_projects_folder_is_refused_unless_named(tmp_path):
    world = kind_world(tmp_path, OWN)  # the old home list's folder: C:/Dev; this local list's: {home}/projects
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and nothing_written(world), out
    assert f'move the projects folder from C:/Dev to {posix(world.home)}/projects' in out, out
    assert '--root' in out and '"root": "C:/Dev"' in out, out
    code, out = world.run('install', '--machine', 'home', '--root', str(world.home / 'projects'))
    assert code == 0, out  # named now: the user's own choice


def test_a_list_kept_under_an_old_name_still_wins(tmp_path):
    world = World(tmp_path)  # machines/home.json: the fake world's own list
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'is now' not in out and out.startswith('Machine "home": '), out


def test_a_machine_recorded_under_an_old_name_installs_its_kind(tmp_path, monkeypatch):
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0  # recorded "home", root {home}/dev
    (world.sinter / 'machines' / 'home.json').rename(world.sinter / 'machines' / 'windows.json')
    for argv in (('install',), ('install', '--machine', 'windows')):  # recorded old name, no local list: refused
        code, out = world.run(*argv)
        assert code == 1 and out.startswith('Machine list "home" is now "windows"'), (argv, out)
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**OWN, 'root': '{home}/projects'}))
    old_root_here(monkeypatch, '{home}/dev')  # the fake old list's folder, where the recorded machine's projects are
    code, out = world.run('install')  # it would move: refused
    assert code == 1 and f'from {posix(world.home)}/dev to {posix(world.home)}/projects' in out, out
    old_root_here(monkeypatch)
    for argv in (('install',), ('install', '--machine', 'home'), ('status',)):
        code, out = world.run(*argv)
        assert code == 0 and out.splitlines()[0] == NOTICE, (argv, out)
    code, out = world.run('install', '--machine', 'windows')  # the new name: no refusal
    assert code == 0 and out.startswith('Machine "windows" (machines/windows.json + '), out
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0  # recorded "windows" now
    assert 'is now' not in world.run('install')[1]


def test_the_local_list_lies_over_the_kind_its_base_names(tmp_path):
    world = kind_world(tmp_path, OWN)
    for name in ('windows', 'home'):
        ctx = config.load(world.sinter, world.env, name)
        assert ctx.machine_name == 'windows' and ctx.machine['profile'] == PROFILE, name
        assert ctx.machine['rules'] == KIND['rules'] and ctx.values['root'] == f'{posix(world.home)}/projects', name
    local = f'{posix(world.sinter)}/{config.LOCAL_LIST_DEFAULT}'
    code, out = world.run('install', '--machine', 'windows')
    assert code == 0, out
    assert out.splitlines()[0] == (f'Machine "windows" (machines/windows.json + {local}): Sinter {posix(world.sinter)} -> '
                                   f'{posix(world.claude)}; projects folder {posix(world.home)}/projects (from {local})')
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0
    assert '- Languages the user knows: Python.' in world.live_bytes('CLAUDE.md').decode('utf-8')


def test_a_local_list_on_another_base_or_none_is_left_out(tmp_path):
    for own in ({**OWN, 'base': 'linux'}, {'root': '{home}/projects', 'profile': PROFILE}):
        world = kind_world(tmp_path / own.get('base', 'none'), own)
        world.machine(KIND, 'linux')
        ctx = config.load(world.sinter, world.env, 'windows')
        assert 'profile' not in ctx.machine and ctx.root_source == f'the default {config.ROOT_DEFAULT}', own


def test_adopt_writes_the_kind_list_without_the_local_bits_and_the_local_list_its_own(tmp_path):
    world = kind_world(tmp_path, {**OWN, 'settings': {'env': {'X': '1'}}})
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0
    world.live_file('skills/new/SKILL.md', 'N')
    assert world.run('adopt', 'skills/new')[0] == 0
    assert read(world, 'machines/windows.json') == {**KIND, 'skills': ['new']}
    world.settings({**world.settings(), 'env': {'X': '2'}})
    local = f'{posix(world.sinter)}/{config.LOCAL_LIST_DEFAULT}'
    assert world.run('adopt', 'settings:env.X')[1].strip() == f'Adopted env.X into {local}.'
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'settings': {'env': {'X': '2'}}}
    assert read(world, 'machines/windows.json') == {**KIND, 'skills': ['new']}


def test_install_sandbox_records_the_rule_in_the_local_list_not_the_kind(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])  # no real policy file
    world = kind_world(tmp_path, OWN)
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
    code, out = world.run('install', '--machine', 'windows', '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    assert read(world, 'machines/windows.json') == KIND
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'rules_add': ['sandbox']}
    world.machine({**KIND, 'rules': ['profile', 'one', 'later']}, 'windows')  # a rule added to the kind later
    assert config.load(world.sinter, world.env, 'windows').machine['rules'] == ['profile', 'one', 'later', 'sandbox']


def test_install_sandbox_leaves_a_rules_key_the_local_list_already_has(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    world = kind_world(tmp_path, {**OWN, 'rules': ['one']})
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
    assert world.run('install', '--machine', 'windows', '--sandbox', '--apply', now=NOW)[0] == 0
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'rules': ['one', 'sandbox']}


def test_an_old_name_with_the_local_list_plans_what_its_old_list_did(tmp_path, monkeypatch):
    """The acceptance check in small: one list holding the owner's bits before, kind + local list after."""
    old_root_here(monkeypatch)
    world = World(tmp_path)
    (world.home / 'projects').mkdir()
    world.machine({**KIND, 'root': '{home}/projects', 'profile': PROFILE})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    before = world.run('install', '--machine', 'home')[1].splitlines()
    (world.sinter / 'machines' / 'home.json').unlink()
    world.machine(KIND, 'windows')
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps(OWN))
    after = world.run('install', '--machine', 'home')[1].splitlines()
    assert after[0] == NOTICE, after
    assert [line for line in after[2:] if 'sinter.py install' not in line] == \
        [line for line in before[1:] if 'sinter.py install' not in line], (before, after)
    assert any(line.startswith('  same ') for line in after), after


# -- Fix 2 (review M2, M3, M5, M7, M8, M9)

def old_world(tmp_path, old='home', root=None):
    """A World installed under an old list name, then that list renamed to its kind (as Sinter did)."""
    world = World(tmp_path)
    if old != 'home':
        (world.sinter / 'machines' / 'home.json').rename(world.sinter / 'machines' / f'{old}.json')
    flags = ('--root', str(root)) if root is not None else ()
    assert world.run('install', '--machine', old, *flags, '--apply', now=NOW)[0] == 0
    (world.sinter / 'machines' / f'{old}.json').rename(world.sinter / 'machines' / 'windows.json')
    return world


def test_a_baseless_local_list_is_never_laid_over_a_kind_and_the_install_says_so(tmp_path):
    for name, text in (('list', '[1]'), ('baseless', json.dumps({'root': '{home}/x'}))):
        world = kind_world(tmp_path / name)
        world.sinter_file(config.LOCAL_LIST_DEFAULT, text)
        code, out = world.run('install', '--machine', 'windows')
        assert code == 0 and out.startswith('Machine "windows": '), (name, out)
        assert f'Not used here: {posix(world.sinter)}/{config.LOCAL_LIST_DEFAULT}' in out, (name, out)


def test_adopt_of_an_edited_profile_names_the_local_list(tmp_path):
    world = kind_world(tmp_path, OWN)
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0
    live = world.live_bytes('CLAUDE.md').decode('utf-8')
    world.live_file('CLAUDE.md', live.replace('knows: Python.', 'knows: Rust.'))
    out = world.run('adopt', 'CLAUDE.md')[1]
    assert f'rendered from "profile" in {posix(world.sinter)}/{config.LOCAL_LIST_DEFAULT}' in out, out


def test_one_old_name_passes_on_a_machine_recorded_under_another_of_the_same_kind(tmp_path, monkeypatch):
    for old, given in (('work-windows', 'home'), ('home', 'work-windows')):
        for each in ('home', 'work-windows'):
            monkeypatch.setitem(config.OLD_LISTS[each], 'root', '{home}/projects')
        world = old_world(tmp_path / old, old)
        (world.home / 'projects').mkdir()
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps(OWN))
        code, out = world.run('install', '--machine', given)
        assert code == 0 and out.startswith(f'Machine list "{given}" is now "windows".'), out


def test_a_projects_folder_written_another_way_is_the_same_folder(tmp_path, monkeypatch):
    old_root_here(monkeypatch, '{home}/Projects')
    trailing = '{home}/projects/' if config.sys.platform == 'win32' else '{home}/Projects/'  # case: Windows only
    world = kind_world(tmp_path, {**OWN, 'root': trailing})
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out


def test_a_recorded_root_wins_over_a_local_list_on_another_folder(tmp_path):
    projects = tmp_path / 'projects'
    projects.mkdir()
    world = old_world(tmp_path / 'w', root=projects)
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**OWN, 'root': '{home}/other'}))
    code, out = world.run('install')
    assert code == 0 and f'projects folder {posix(projects)} (from the install record)' in out, out


def test_status_and_adopt_on_an_old_name_record_with_no_local_list(tmp_path):
    world = old_world(tmp_path)
    code, out = world.run('status')
    assert code == 0 and out.splitlines()[0] == NOTICE, out
    world.live_file('skills/new/SKILL.md', 'N')
    assert world.run('adopt', 'skills/new')[0] == 0
    assert read(world, 'machines/windows.json')['skills'] == ['new']


# -- j114: `<key>_add` / `<key>_remove` in the local list

def merged(world, **own):
    """The machine dict as load builds it: the windows kind with the local list (OWN + `own`) laid over."""
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**OWN, **own}))
    return config.load(world.sinter, world.env, 'windows').machine


def refusal(world, **own):
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**OWN, **own}))
    try:
        config.load(world.sinter, world.env, 'windows')
    except config.Refusal as error:
        return str(error)
    raise AssertionError('no Refusal')


def test_add_appends_to_the_kinds_list_in_given_order(tmp_path):
    world = kind_world(tmp_path)
    assert merged(world, rules_add=['b', 'a'])['rules'] == ['profile', 'one', 'b', 'a']


def test_remove_drops_listed_items_and_an_absent_one_is_no_error(tmp_path):
    world = kind_world(tmp_path)
    assert merged(world, rules_remove=['one', 'nothing'])['rules'] == ['profile']


def test_add_and_remove_together_and_an_item_already_there_is_not_doubled(tmp_path):
    world = kind_world(tmp_path)
    assert merged(world, rules_add=['one', 'new', 'new'], rules_remove=['profile'])['rules'] == ['one', 'new']


def test_a_remove_wins_over_an_add_of_the_same_item(tmp_path):
    world = kind_world(tmp_path)
    assert merged(world, rules_add=['new'], rules_remove=['new'])['rules'] == ['profile', 'one']


def test_the_local_list_own_key_replaces_then_add_then_remove_apply(tmp_path):
    world = kind_world(tmp_path)
    got = merged(world, rules=['x', 'y'], rules_add=['z'], rules_remove=['x'])
    assert got['rules'] == ['y', 'z']


def test_any_string_list_key_of_the_kind_takes_them(tmp_path):
    world = kind_world(tmp_path)
    world.machine({**KIND, 'skills': ['s1', 's2'], 'vscode_extensions': ['a.b']}, 'windows')
    got = merged(world, skills_remove=['s1'], vscode_extensions_add=['c.d'])
    assert got['skills'] == ['s2'] and got['vscode_extensions'] == ['a.b', 'c.d']


def test_the_suffix_keys_never_reach_the_merged_machine(tmp_path):
    world = kind_world(tmp_path)
    got = merged(world, rules_add=['a'], rules_remove=['one'])
    assert not [key for key in got if key.endswith(('_add', '_remove'))]


def test_a_suffix_key_that_is_not_a_list_of_strings_is_refused_naming_key_and_file(tmp_path):
    world = kind_world(tmp_path)
    for bad in ('one', [1], {'a': 'b'}):
        text = refusal(world, rules_add=bad)
        assert '"rules_add"' in text and posix(world.sinter / config.LOCAL_LIST_DEFAULT) in text, text
    assert '"rules_remove"' in refusal(world, rules_remove='one')


def test_a_suffix_key_for_a_key_the_kind_has_no_list_for_is_refused(tmp_path):
    world = kind_world(tmp_path)
    assert '"nothing_add"' in refusal(world, nothing_add=['a'])
    assert '"system_remove"' in refusal(world, system_remove=['a'])  # a string in the kind
    assert '"settings_add"' in refusal(world, settings_add=['a'])  # an object in the kind


def test_settings_remove_keeps_its_own_meaning(tmp_path):
    world = kind_world(tmp_path)
    assert merged(world, settings_remove=['a.b'])['settings_remove'] == ['a.b']


def test_a_machine_file_with_a_suffix_key_is_refused(tmp_path):
    world = kind_world(tmp_path)
    source = tmp_path / 'mine.json'
    source.write_text(json.dumps({**KIND, 'rules_add': ['a']}), encoding='utf-8')
    try:
        config.load(world.sinter, world.env, 'local', machine_file=source)
    except config.Refusal as error:
        assert 'only a local list laid over its kind' in str(error) and '"rules_add"' in str(error), error
        assert '--machine <kind>' in str(error) and 'machine.local.json' in str(error), error
        assert 'give this file a "base"' in str(error), error  # j493 M3: the other way that works now
    else:
        raise AssertionError('no Refusal')


# -- j114 review fix: adopt and install --sandbox with a local list that only edits the kind's lists

def adopt_world(tmp_path, own, kind=None):
    """Installed world: `kind` (default KIND + skills a, b) with the local list `own` over it, a skill `new` live."""
    world = kind_world(tmp_path, own)
    world.machine(kind or {**KIND, 'skills': ['a', 'b']}, 'windows')
    for name in ('a', 'b', 'mine'):
        world.sinter_file(f'skills/{name}/skill/SKILL.md', name)
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0
    world.live_file('skills/new/SKILL.md', 'N')
    return world


def test_adopt_new_skill_goes_to_the_local_skills_add_and_never_into_the_kind_list(tmp_path):
    world = adopt_world(tmp_path, {**OWN, 'skills_add': ['mine']})
    kind_before = (world.sinter / 'machines' / 'windows.json').read_bytes()
    assert world.run('adopt', 'skills/new')[0] == 0
    assert (world.sinter / 'machines' / 'windows.json').read_bytes() == kind_before
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'skills_add': ['mine', 'new']}
    assert config.load(world.sinter, world.env, 'windows').machine['skills'] == ['a', 'b', 'mine', 'new']


def test_adopt_new_skill_comes_out_of_the_local_skills_remove(tmp_path):
    world = adopt_world(tmp_path, {**OWN, 'skills_remove': ['new', 'b']})
    kind_before = (world.sinter / 'machines' / 'windows.json').read_bytes()
    assert world.run('adopt', 'skills/new')[0] == 0
    assert (world.sinter / 'machines' / 'windows.json').read_bytes() == kind_before
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'skills_add': ['new'], 'skills_remove': ['b']}
    only = adopt_world(tmp_path / 'again', {**OWN, 'skills_remove': ['new']})
    assert only.run('adopt', 'skills/new')[0] == 0
    assert read(only, config.LOCAL_LIST_DEFAULT) == {**OWN, 'skills_add': ['new']}  # an emptied remove goes


def test_adopt_new_skill_with_no_local_skills_key_goes_to_the_kind_alone(tmp_path):
    world = adopt_world(tmp_path, {**OWN, 'rules_add': ['one']})
    local_before = (world.sinter / config.LOCAL_LIST_DEFAULT).read_bytes()
    assert world.run('adopt', 'skills/new')[0] == 0
    assert read(world, 'machines/windows.json') == {**KIND, 'skills': ['a', 'b', 'new']}
    assert (world.sinter / config.LOCAL_LIST_DEFAULT).read_bytes() == local_before


def test_adopt_claude_md_with_a_local_rules_add_writes_rules_to_the_local_list(tmp_path):
    world = kind_world(tmp_path, {**OWN, 'rules_add': ['two']})
    world.sinter_file('rules/two.md', '# Two\n\nB.\n')
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0
    kind_before = (world.sinter / 'machines' / 'windows.json').read_bytes()
    live = (world.claude / 'CLAUDE.md').read_text(encoding='utf-8')
    assert '# Two' in live
    world.live_file('CLAUDE.md', live[:live.index('# Two')])  # the Two section deleted
    assert world.run('adopt', 'CLAUDE.md')[0] == 0
    assert (world.sinter / 'machines' / 'windows.json').read_bytes() == kind_before
    own = read(world, config.LOCAL_LIST_DEFAULT)
    assert 'rules_add' not in own and 'two' not in own['rules'] and 'one' in own['rules'], own


def test_a_second_install_sandbox_leaves_rules_add_as_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    world = kind_world(tmp_path, OWN)
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
    for _ in range(2):
        assert world.run('install', '--machine', 'windows', '--sandbox', '--apply', now=NOW)[0] == 0
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'rules_add': ['sandbox']}


def test_a_local_list_that_cannot_be_used_refuses_naming_the_mistake(tmp_path):
    """Fault caught: one stray comma, or a misspelt base, dropped the person's own settings and deny lines from the plan
    without a word, and the session-start line went silent with them."""
    deny = 'Read(//c/private/**)'
    world = kind_world(tmp_path, {**OWN, 'settings': {'permissions': {'deny': [deny]}}})
    code, out = world.run('install', '--machine', 'windows', '--apply', now=NOW)
    assert code == 0 and deny in world.live_bytes('settings.json').decode('utf-8'), out
    own = world.sinter / config.LOCAL_LIST_DEFAULT
    before = world.live_bytes('settings.json')
    for text, named in (('{\n  "base": "windows",\n  "root": "x" "y"\n}\n', 'line 3'), ('{"base": "window"}', '"window"')):
        own.write_text(text, encoding='utf-8')
        for more in ((), ('--apply',)):
            code, out = world.run('install', '--machine', 'windows', *more, now=NOW)
            assert code == 1 and posix(own) in out and named in out and 'Nothing was written.' in out, out
        assert notice.brief_line(world.sinter, world.env) == notice.OWN_LIST_WRONG
    assert world.live_bytes('settings.json') == before


# -- j493: --machine-file with a `base` lies over its kind as machine.local.json does; without one, the whole list

DENY = ['Read(~/.claude/.credentials.json)', 'Read(~/.claude/history*)']


def given_file(tmp_path, data, name='mine.json'):
    source = tmp_path / name
    source.write_text(json.dumps(data), encoding='utf-8')
    return source


def test_a_machine_file_with_a_base_carries_its_kinds_deny_lines(tmp_path):
    """INSTALL.md's example: only additionalDirectories in the file; the real windows kind's Read denies still come."""
    world = kind_world(tmp_path)
    world.machine(json.loads((ROOT / 'machines' / 'windows.json').read_text(encoding='utf-8')), 'windows')
    world.shared(json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8')))
    own = {'base': 'windows', 'settings': {'permissions': {'additionalDirectories': ['{claude}']}}}
    ctx = config.load(world.sinter, world.env, 'local', machine_file=given_file(tmp_path, own))
    permissions = config.desired_settings(ctx)['permissions']
    assert all(line in permissions.get('deny', []) for line in DENY), permissions
    assert posix(world.claude) in permissions['additionalDirectories'], permissions
    assert ctx.machine_name == config.LOCAL and ctx.machine_path == (tmp_path / 'mine.json').absolute()


def test_a_based_machine_file_installs_and_its_copy_still_lies_over_the_kind(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])  # review M5: no host sandbox
    world = kind_world(tmp_path)
    world.machine({**KIND, 'settings': {'permissions': {'deny': DENY}}}, 'windows')
    world.sinter_file('rules/two.md', '# Two\n\nB.\n')
    own_deny = {'settings': {'permissions': {'deny': [SECRET]}}}
    source = given_file(tmp_path, {**OWN, 'base': 'home', 'rules_add': ['two'], **own_deny})  # an old name: its kind
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=NOW)
    assert code == 0, out
    assert world.settings()['permissions']['deny'] == [*DENY, SECRET]
    code, out = world.run('install')  # recorded `local`: the copy in <claude>/sinter/machine.json
    assert code == 0 and ', base home)' in out.splitlines()[0], out
    ctx = config.load(world.sinter, world.env, 'local')
    assert ctx.machine['rules'] == ['profile', 'one', 'two'] and ctx.machine['profile'] == PROFILE, ctx.machine
    assert config.desired_settings(ctx)['permissions']['deny'] == [*DENY, SECRET]


def test_a_machine_file_without_a_base_is_still_the_whole_list(tmp_path):
    world = kind_world(tmp_path)
    world.machine({**KIND, 'settings': {'permissions': {'deny': DENY}}}, 'windows')
    ctx = config.load(world.sinter, world.env, 'local', machine_file=given_file(tmp_path, {**KIND, 'rules': ['one']}))
    assert ctx.overlay_path is None and 'permissions' not in ctx.machine['settings'], ctx.machine
    assert 'one' in ctx.machine['rules'] and 'base' not in ctx.machine


def test_a_machine_file_whose_base_names_no_kind_is_refused(tmp_path):
    world = kind_world(tmp_path)
    world.machine(KIND, 'local')  # review M6: a planted machines/local.json; the base != local guard alone refuses
    for index, base in enumerate(('nosuch', 'local', '../machines/windows', 5, None)):
        source = given_file(tmp_path, {'base': base}, f'bad{index}.json')
        try:
            config.load(world.sinter, world.env, 'local', machine_file=source)
        except config.Refusal as error:
            assert '"base"' in str(error) and posix(source.absolute()) in str(error), error
            assert 'windows' in str(error) and 'Nothing was written' in str(error), error
        else:
            raise AssertionError(f'no Refusal for {base!r}')


def test_install_sandbox_with_a_based_machine_file_adds_to_the_kinds_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    world = kind_world(tmp_path)
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
    code, out = world.run('install', '--machine-file', str(given_file(tmp_path, OWN)), '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    copy = json.loads((world.claude / 'sinter' / 'machine.json').read_text(encoding='utf-8'))
    assert copy == {**OWN, 'rules_add': ['sandbox']}, copy
    assert config.load(world.sinter, world.env, 'local').machine['rules'] == ['profile', 'one', 'sandbox']


# -- j493 fix round (d201): over a kind, permissions.deny adds to the kind's; a kind entry goes only by deny_remove

SECRET = 'Read(~/secrets/**)'


def deny_world(tmp_path):
    world = kind_world(tmp_path)
    world.machine({**KIND, 'settings': {'permissions': {'deny': DENY}}}, 'windows')
    return world


def overlaid_permissions(tmp_path, own, via) -> dict:
    """settings.permissions as install would write them, `own` laid over the windows kind by `via`: a based
    --machine-file, or machine.local.json under --machine windows."""
    world = deny_world(tmp_path / via)
    if via == 'file':
        ctx = config.load(world.sinter, world.env, 'local', machine_file=given_file(tmp_path / via, {**OWN, **own}))
    else:
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**OWN, **own}))
        ctx = config.load(world.sinter, world.env, 'windows')
    return config.desired_settings(ctx)['permissions']


def test_an_own_deny_line_adds_to_the_kinds_deny_on_both_overlay_paths(tmp_path):
    own = {'settings': {'permissions': {'deny': [DENY[1], SECRET]}}}  # one kind line again: not doubled
    for via in ('file', 'local'):
        assert overlaid_permissions(tmp_path, own, via)['deny'] == [*DENY, SECRET], via


def test_deny_remove_drops_exactly_that_kind_entry_on_both_overlay_paths(tmp_path):
    own = {'settings': {'permissions': {'deny': [SECRET], 'deny_remove': [DENY[0]]}}}
    for via in ('file', 'local'):
        permissions = overlaid_permissions(tmp_path, own, via)
        assert permissions['deny'] == [DENY[1], SECRET] and 'deny_remove' not in permissions, (via, permissions)


def test_deny_remove_in_a_whole_list_is_refused(tmp_path):
    world = deny_world(tmp_path)
    source = given_file(tmp_path, {**KIND, 'settings': {'permissions': {'deny_remove': [DENY[0]]}}})
    try:
        config.load(world.sinter, world.env, 'local', machine_file=source)
    except config.Refusal as error:
        assert '"settings.permissions.deny_remove"' in str(error) and 'give this file a "base"' in str(error), error
    else:
        raise AssertionError('no Refusal')


def test_install_sandbox_on_a_based_file_whose_kind_has_the_rule_copies_the_file_as_given(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    world = kind_world(tmp_path)
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
    world.machine({**KIND, 'rules': ['profile', 'one', 'sandbox']}, 'windows')
    source = given_file(tmp_path, OWN)
    code, out = world.run('install', '--machine-file', str(source), '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    assert (world.claude / 'sinter' / 'machine.json').read_bytes() == source.read_bytes()


def test_a_base_whose_kind_file_is_no_object_is_refused_in_one_line(tmp_path):
    world = kind_world(tmp_path)
    world.sinter_file('machines/listy.json', '[1]')
    code, out = world.run('install', '--machine-file', str(given_file(tmp_path, {'base': 'listy'})))
    assert code == 1 and 'is not a JSON object' in out and len(out.strip().splitlines()) == 1, out


def test_a_refused_base_on_apply_writes_nothing(tmp_path):
    world = kind_world(tmp_path)
    before = {path: path.read_bytes() for path in world.claude.rglob('*') if path.is_file()}
    code, out = world.run('install', '--machine-file', str(given_file(tmp_path, {'base': 'nosuch'})), '--apply', now=NOW)
    assert code == 1 and 'names no kind' in out, out
    assert {path: path.read_bytes() for path in world.claude.rglob('*') if path.is_file()} == before


def test_the_edited_skill_route_of_a_based_list_without_skills_names_skills_remove(tmp_path):
    world = kind_world(tmp_path)
    world.machine({**KIND, 'skills': ['a']}, 'windows')
    ctx = config.load(world.sinter, world.env, 'local', machine_file=given_file(tmp_path, OWN))
    assert 'add the skill to "skills_remove" in ' in plan.edited_route(ctx)
    assert 'add the skill to "skills_remove" in ' in status.hints(ctx)[status.EDITED_HERE]
    assert applying._drop_skill(ctx, 'skills/a/SKILL.md').startswith(', or add "a" to "skills_remove" in ')
    listed = given_file(tmp_path, {**OWN, 'skills': ['a']}, 'listed.json')
    ctx = config.load(world.sinter, world.env, 'local', machine_file=listed)
    assert 'drop the skill from "skills" in ' in plan.edited_route(ctx)
    assert applying._drop_skill(ctx, 'skills/a/SKILL.md').startswith(', or drop "a" from "skills" in ')


# -- j493 last Minors (N1-N3; N2 ruling d203)

def overlay_refusal(tmp_path, own, via) -> str:
    try:
        overlaid_permissions(tmp_path, own, via)
    except config.Refusal as error:
        return str(error)
    raise AssertionError(f'no Refusal for {own!r} by {via}')


def test_a_local_list_whose_settings_or_permissions_is_no_object_is_refused_naming_file_and_key(tmp_path):
    """N1: deep_merge would put the odd value over the kind's settings, losing every kind deny line quietly."""
    cases = [('settings', None), ('settings', 'x'), ('settings.permissions', []), ('settings.permissions', 'x')]
    for index, (key, value) in enumerate(cases):
        own = {'settings': value} if key == 'settings' else {'settings': {'permissions': value}}
        for via in ('file', 'local'):
            error = overlay_refusal(tmp_path / str(index), own, via)
            named = 'mine.json' if via == 'file' else config.LOCAL_LIST_DEFAULT
            assert f'"{key}" in ' in error and named in error and 'not a JSON object' in error, (via, error)
            assert len(error.splitlines()) == 1, error


def test_a_based_file_with_no_object_permissions_on_apply_writes_nothing(tmp_path):
    world = deny_world(tmp_path)
    before = {path: path.read_bytes() for path in world.claude.rglob('*') if path.is_file()}
    source = given_file(tmp_path, {**OWN, 'settings': {'permissions': []}})
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=NOW)
    assert code == 1 and '"settings.permissions" in ' in out, out
    assert {path: path.read_bytes() for path in world.claude.rglob('*') if path.is_file()} == before


def test_settings_remove_of_the_deny_list_over_a_kind_is_refused_naming_deny_remove(tmp_path):
    """N2, d203: over a kind a deny line goes only by deny_remove, never wholesale by settings_remove."""
    for index, key in enumerate(('permissions.deny', 'permissions')):
        for via in ('file', 'local'):
            error = overlay_refusal(tmp_path / str(index), {'settings_remove': ['env.X', key]}, via)
            assert f'"settings_remove" in ' in error and f'"{key}"' in error, (via, error)
            assert '"settings.permissions.deny_remove"' in error and len(error.splitlines()) == 1, error
    assert 'deny' in overlaid_permissions(tmp_path / 'other', {'settings_remove': ['permissions.ask']}, 'file')


def test_settings_remove_of_the_deny_list_in_a_whole_list_still_drops_it(tmp_path):
    world = deny_world(tmp_path)
    whole = {**KIND, 'settings': {'permissions': {'deny': DENY}}, 'settings_remove': ['permissions.deny']}
    ctx = config.load(world.sinter, world.env, 'local', machine_file=given_file(tmp_path, whole))
    assert 'deny' not in config.desired_settings(ctx).get('permissions', {})


def deny_adopt_world(tmp_path, monkeypatch, own, via):
    """Installed: the windows kind with DENY, `own` (OWN + own) over it by `via`; returns (world, local list path)."""
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    world = deny_world(tmp_path / via)
    if via == 'file':
        args = ('--machine-file', str(given_file(tmp_path / via, {**OWN, **own})))
    else:
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**OWN, **own}))
        args = ('--machine', 'windows')
    code, out = world.run('install', *args, '--apply', now=NOW)
    assert code == 0, out
    local = world.claude / 'sinter' / 'machine.json' if via == 'file' else world.sinter / config.LOCAL_LIST_DEFAULT
    return world, local


def live_deny(world, lines):
    settings = world.settings()
    world.settings({**settings, 'permissions': {**settings['permissions'], 'deny': lines}})


def test_adopt_of_a_deny_list_missing_a_kind_line_is_refused_naming_deny_remove(tmp_path, monkeypatch):
    """N3: the merge adds a kind line back, so adopting a trimmed list into the local list could never stick."""
    for via in ('file', 'local'):
        world, local = deny_adopt_world(tmp_path, monkeypatch, {'settings': {'permissions': {'deny': [SECRET]}}}, via)
        before = local.read_bytes()
        live_deny(world, [DENY[1], SECRET])
        code, out = world.run('adopt', 'settings:permissions.deny')
        assert code == 1 and f'"{DENY[0]}"' in out and '"settings.permissions.deny_remove"' in out, (via, out)
        assert 'Nothing was written' in out and local.read_bytes() == before, via


def test_adopt_of_a_deny_list_that_keeps_every_kind_line_or_drops_one_by_deny_remove_goes_ahead(tmp_path, monkeypatch):
    extra = 'Read(~/other/**)'
    world, local = deny_adopt_world(tmp_path, monkeypatch, {'settings': {'permissions': {'deny': [SECRET]}}}, 'local')
    live_deny(world, [*DENY, SECRET, extra])
    assert world.run('adopt', 'settings:permissions.deny')[0] == 0
    assert json.loads(local.read_text(encoding='utf-8'))['settings']['permissions']['deny'] == [*DENY, SECRET, extra]
    own = {'settings': {'permissions': {'deny': [SECRET], 'deny_remove': [DENY[0]]}}}
    world, local = deny_adopt_world(tmp_path / 'removed', monkeypatch, own, 'local')
    live_deny(world, [DENY[1]])
    code, out = world.run('adopt', 'settings:permissions.deny')
    assert code == 0, out
    assert json.loads(local.read_text(encoding='utf-8'))['settings']['permissions'] == {
        'deny': [DENY[1]], 'deny_remove': [DENY[0]]}


def test_an_own_third_party_list_keeps_the_skills_of_a_plugin_the_kind_turns_off(tmp_path):
    # j832 F1: the list replaces the kind's, the plugin's `false` merges in: the skills were gone without a word.
    key = 'superpowers@claude-plugins-official'
    kind = {**KIND, 'third_party': ['superpowers', 'other'], 'settings': {'enabledPlugins': {key: False}}}
    cases = (({'third_party': []}, ['superpowers']), ({'third_party': [], 'third_party_remove': ['superpowers']}, []),
             ({'third_party': [], 'settings': {'enabledPlugins': {key: True}}}, []), ({}, ['superpowers', 'other']))
    for index, (own, packs) in enumerate(cases):
        world = kind_world(tmp_path / str(index), {**OWN, **own})
        world.machine(kind, 'windows')
        for pack in kind['third_party']:
            world.sinter_file(f'third-party/{pack}/{pack}-skill/SKILL.md', 'Text.\n')
        context = config.load(world.sinter, world.env, 'windows')
        assert context.machine['third_party'] == packs, own
        assert ('superpowers-skill' in config.skill_names(context)) is ('superpowers' in packs)
        assert context.packs_added == (('superpowers',) if index == 0 else ()), own
