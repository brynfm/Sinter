"""j104/j106: machine lists named by kind (windows, macos, linux, linux-sandbox), none holding a person's profile or
projects folder; a machine's own bits in its local list <cide>/machine.local.json, laid over the kind its `base` names;
an old list name maps to its kind with a notice."""
import json
from datetime import datetime

from helpers import ROOT, World
from cidelib import config
from cidelib.config import posix

NOW = datetime(2026, 11, 12, 9, 0, 0)
KINDS = {'windows', 'macos', 'linux', 'linux-sandbox'}
KIND = {'system': 'windows', 'python': 'python', 'skills': [], 'third_party': [], 'rules': ['profile', 'one'],
        'settings': {}}
PROFILE = {'reviews_code': False, 'tier': 'full', 'languages': ['Python']}
OWN = {'base': 'windows', 'root': '{home}/projects', 'profile': PROFILE}
NOTICE = 'Machine list "home" is now "windows".'


def kind_world(tmp_path, own=None):
    """A World as CIDE is now: the windows kind list, home.json gone; `own` as <cide>/machine.local.json."""
    world = World(tmp_path)
    (world.cide / 'machines' / 'home.json').unlink()
    world.machine(KIND, 'windows')
    (world.home / 'projects').mkdir()
    if own is not None:
        world.cide_file(config.LOCAL_LIST_DEFAULT, json.dumps(own))
    return world


def read(world, rel):
    return json.loads((world.cide / rel).read_text(encoding='utf-8'))


def test_cide_ships_one_list_per_kind_and_none_named_for_a_place():
    names = {path.stem for path in (ROOT / 'machines').glob('*.json')}
    assert names == KINDS
    assert not [name for name in names if 'work' in name]


def test_no_kind_list_holds_a_persons_profile_or_projects_folder():
    for path in (ROOT / 'machines').glob('*.json'):
        listed = json.loads(path.read_text(encoding='utf-8'))
        assert 'profile' not in listed, path.name  # none: the profile rule's generic lines
        assert listed.get('root', config.ROOT_DEFAULT) == config.ROOT_DEFAULT, path.name
        assert 'base' not in listed, path.name


def test_each_old_name_maps_to_a_kind_list_cide_ships():
    assert config.LIST_RENAMES == {'home': 'windows', 'work-windows': 'windows', 'macbook': 'macos',
                                   'work-ubuntu': 'linux-sandbox'}
    for old, new in config.LIST_RENAMES.items():
        assert not (ROOT / 'machines' / f'{old}.json').exists(), old
        assert new in KINDS, old


def test_an_old_list_name_maps_to_its_kind_with_a_notice(tmp_path):
    world = kind_world(tmp_path)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    lines = out.splitlines()
    assert lines[0] == NOTICE and out.count('is now') == 1, out
    assert lines[1].startswith('Machine "windows": '), out
    assert 'Write it: cide.py install --machine windows --apply' in out


def test_a_list_kept_under_an_old_name_still_wins(tmp_path):
    world = World(tmp_path)  # machines/home.json: the fake world's own list
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'is now' not in out and out.startswith('Machine "home": '), out


def test_a_machine_recorded_under_an_old_name_installs_its_kind(tmp_path):
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0  # recorded "home"
    (world.cide / 'machines' / 'home.json').rename(world.cide / 'machines' / 'windows.json')
    for argv in (('install',), ('install', '--machine', 'home'), ('status',)):
        code, out = world.run(*argv)
        assert code == 0 and out.splitlines()[0] == NOTICE, (argv, out)
    code, out = world.run('install', '--machine', 'windows')  # the new name: no refusal
    assert code == 0 and out.startswith('Machine "windows": '), out
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0  # recorded "windows" now
    assert 'is now' not in world.run('install')[1]


def test_the_local_list_lies_over_the_kind_its_base_names(tmp_path):
    world = kind_world(tmp_path, OWN)
    for name in ('windows', 'home'):
        ctx = config.load(world.cide, world.env, name)
        assert ctx.machine_name == 'windows' and ctx.machine['profile'] == PROFILE, name
        assert ctx.machine['rules'] == KIND['rules'] and ctx.values['root'] == f'{posix(world.home)}/projects', name
    local = f'{posix(world.cide)}/{config.LOCAL_LIST_DEFAULT}'
    code, out = world.run('install', '--machine', 'windows')
    assert code == 0, out
    assert out.splitlines()[0] == (f'Machine "windows" (machines/windows.json + {local}): CIDE {posix(world.cide)} -> '
                                   f'{posix(world.claude)}; projects folder {posix(world.home)}/projects (from {local})')
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0
    assert '- Languages the user knows: Python.' in world.live_bytes('CLAUDE.md').decode('utf-8')


def test_a_local_list_on_another_base_or_none_is_left_out(tmp_path):
    for own in ({**OWN, 'base': 'linux'}, {'root': '{home}/projects', 'profile': PROFILE}):
        world = kind_world(tmp_path / own.get('base', 'none'), own)
        ctx = config.load(world.cide, world.env, 'windows')
        assert 'profile' not in ctx.machine and ctx.root_source == f'the default {config.ROOT_DEFAULT}', own


def test_adopt_writes_the_kind_list_without_the_local_bits_and_the_local_list_its_own(tmp_path):
    world = kind_world(tmp_path, {**OWN, 'settings': {'env': {'X': '1'}}})
    assert world.run('install', '--machine', 'windows', '--apply', now=NOW)[0] == 0
    world.live_file('skills/new/SKILL.md', 'N')
    assert world.run('adopt', 'skills/new')[0] == 0
    assert read(world, 'machines/windows.json') == {**KIND, 'skills': ['new']}
    world.settings({**world.settings(), 'env': {'X': '2'}})
    local = f'{posix(world.cide)}/{config.LOCAL_LIST_DEFAULT}'
    assert world.run('adopt', 'settings:env.X')[1].strip() == f'Adopted env.X into {local}.'
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'settings': {'env': {'X': '2'}}}
    assert read(world, 'machines/windows.json') == {**KIND, 'skills': ['new']}


def test_install_sandbox_records_the_rule_in_the_local_list_not_the_kind(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])  # no real policy file
    world = kind_world(tmp_path, OWN)
    world.cide_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
    code, out = world.run('install', '--machine', 'windows', '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    assert read(world, 'machines/windows.json') == KIND
    assert read(world, config.LOCAL_LIST_DEFAULT) == {**OWN, 'rules': ['profile', 'one', 'sandbox']}


def test_an_old_name_with_the_local_list_plans_what_its_old_list_did(tmp_path):
    """The acceptance check in small: one list holding the owner's bits before, kind + local list after."""
    world = World(tmp_path)
    (world.home / 'projects').mkdir()
    world.machine({**KIND, 'root': '{home}/projects', 'profile': PROFILE})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    before = world.run('install', '--machine', 'home')[1].splitlines()
    (world.cide / 'machines' / 'home.json').unlink()
    world.machine(KIND, 'windows')
    world.cide_file(config.LOCAL_LIST_DEFAULT, json.dumps(OWN))
    after = world.run('install', '--machine', 'home')[1].splitlines()
    assert after[0] == NOTICE, after
    assert [line for line in after[2:] if 'cide.py install' not in line] == \
        [line for line in before[1:] if 'cide.py install' not in line], (before, after)
    assert any(line.startswith('  same ') for line in after), after
