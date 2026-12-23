"""R14 (j387 5b): Sinter's core pieces. An install whose machine list leaves one out warns once, records the set in
installed.json `declined_pieces`, never refuses; warned again only when the set changes. `status` flags VS Code here
without the Sinter extension."""
import json
from datetime import datetime
from types import SimpleNamespace

from helpers import World
from sinterlib import config, core_pieces

NOW = datetime(2026, 12, 9, 10, 0, 0)
WARNING = 'Core pieces left out'
ALL_SKILLS = ['sessions', 'new-project', 'knowledge', 'testing', 'backup']
FULL_SETTINGS = {'enabledPlugins': {'guard@sinter-mods': True, 'coordinator@sinter-mods': True}}


def with_skills(world, names, **more):
    for name in names:
        world.sinter_file(f'skills/{name}/skill/SKILL.md', f'# {name}\n')
    world.machine({'root': 'C:/Dev', 'skills': list(names), 'rules': ['one'], **more})


def record(world) -> dict:
    return json.loads((world.claude / 'sinter' / 'installed.json').read_text(encoding='utf-8'))


def warning_lines(out: str) -> list:
    return [line for line in out.splitlines() if line.startswith(WARNING)]


def test_a_plan_leaving_core_pieces_out_warns_naming_each_and_writes_nothing(tmp_path):
    world = World(tmp_path)
    with_skills(world, ['sessions', 'knowledge'])
    code, out = world.run('install', '--machine', 'home')
    assert code == 0
    [line] = warning_lines(out)
    for name in ('new-project', 'testing', 'backup', 'guard', 'coordinator', 'sinter.sinter'):
        assert name in line
    assert 'sessions' not in line and 'knowledge' not in line
    assert not (world.claude / 'sinter').exists()


def test_apply_warns_records_the_set_and_never_refuses(tmp_path):
    world = World(tmp_path)
    with_skills(world, ['sessions'])
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and len(warning_lines(out)) == 1
    assert record(world)['declined_pieces'] == ['new-project', 'knowledge', 'testing', 'backup', 'guard',
                                                'coordinator', 'sinter.sinter']


def test_the_same_set_is_not_warned_again(tmp_path):
    world = World(tmp_path)
    with_skills(world, ['sessions'])
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert warning_lines(world.run('install')[1]) == []
    assert warning_lines(world.run('install', '--apply', now=NOW)[1]) == []


def test_a_changed_set_warns_again_and_records_the_new_one(tmp_path):
    world = World(tmp_path)
    with_skills(world, ['sessions'])
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    with_skills(world, ['sessions', 'testing'])
    [line] = warning_lines(world.run('install', '--apply', now=NOW)[1])
    assert 'testing' not in line.split(':', 1)[1].split('.')[0]
    assert 'testing' not in record(world)['declined_pieces']


def test_nothing_left_out_warns_nothing_and_the_record_has_no_key(tmp_path):
    world = World(tmp_path)
    with_skills(world, ALL_SKILLS, settings=FULL_SETTINGS, vscode_extensions=['sinter.sinter'])
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and warning_lines(out) == []
    assert 'declined_pieces' not in record(world)


def test_a_retired_extension_id_counts_as_the_sinter_extension():
    ctx = context(vscode_extensions=['cide.claude-board'])
    assert 'sinter.sinter' not in core_pieces.declined(ctx)


def context(**machine):
    base = {'skills': ALL_SKILLS, 'settings': FULL_SETTINGS, 'vscode_extensions': ['sinter.sinter']}
    return SimpleNamespace(harness=config.CLAUDE, machine={**base, **machine}, shared={}, values={},
                           level_settings=None)


def test_a_files_only_install_counts_skills_alone():
    ctx = context(skills=['sessions'], settings={}, vscode_extensions=[], install='files')
    assert core_pieces.declined(ctx) == ['new-project', 'knowledge', 'testing', 'backup']


def test_a_mod_set_false_counts_as_left_out():
    ctx = context(settings={'enabledPlugins': {'guard@sinter-mods': False, 'coordinator@sinter-mods': True}})
    assert core_pieces.declined(ctx) == ['guard']


def test_antigravity_has_no_core_pieces():
    ctx = SimpleNamespace(harness=config.ANTIGRAVITY, machine={'skills': []}, shared={}, values={})
    assert core_pieces.declined(ctx) is None


def test_warning_only_when_the_set_differs_from_the_recorded_one():
    assert core_pieces.warning([], ['guard']) == []
    assert core_pieces.warning(['guard'], ['guard']) == []
    assert len(core_pieces.warning(['guard'], [])) == 1
    assert len(core_pieces.warning(['guard'], ['guard', 'backup'])) == 1


# status: VS Code here without the Sinter extension

def vscode(world, *ids, folder='.vscode'):
    path = world.home / folder / 'extensions' / 'extensions.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{'identifier': {'id': name}, 'version': '1.0.0'} for name in ids]), encoding='utf-8')


def installed(world, extension=True):
    with_skills(world, ALL_SKILLS, settings=FULL_SETTINGS, vscode_extensions=['sinter.sinter'] if extension else [])
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0


def extension_lines(out: str) -> list:
    return [line for line in out.splitlines() if line.startswith('Sinter extension:')]


def test_status_flags_vscode_here_without_the_sinter_extension(tmp_path):
    world = World(tmp_path)
    installed(world)
    vscode(world, 'anthropic.claude-code')
    [line] = extension_lines(world.run('status')[1])
    assert 'python mods/sinter-extension/install.py --part both' in line


def test_status_on_a_remote_host_names_the_board_part(tmp_path):
    world = World(tmp_path)
    installed(world)
    vscode(world, 'anthropic.claude-code', folder='.vscode-server')
    [line] = extension_lines(world.run('status')[1])
    assert 'python mods/sinter-extension/install.py --part board' in line


def test_status_says_nothing_when_the_extension_is_there_or_vscode_is_not(tmp_path):
    world = World(tmp_path)
    installed(world)
    assert extension_lines(world.run('status')[1]) == []
    vscode(world, 'Sinter.Sinter')
    assert extension_lines(world.run('status')[1]) == []


def test_status_says_nothing_when_the_extension_was_declined(tmp_path):
    world = World(tmp_path)
    installed(world, extension=False)  # the list names no sinter.sinter: recorded as declined
    assert 'sinter.sinter' in record(world)['declined_pieces']
    vscode(world, 'anthropic.claude-code')
    assert extension_lines(world.run('status')[1]) == []


# fix round (5b task review)

def test_status_with_a_corrupt_vscode_list_keeps_its_output_and_flags_nothing(tmp_path):
    world = World(tmp_path)
    installed(world)
    path = world.home / '.vscode' / 'extensions' / 'extensions.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[{"identifier": ', encoding='utf-8')  # VS Code stopped mid-write
    code, out = world.run('status')
    assert code == 0 and 'This machine matches Sinter.' in out and extension_lines(out) == []


def test_status_counts_a_retired_extension_id_as_the_sinter_extension(tmp_path):
    world = World(tmp_path)
    installed(world)
    vscode(world, 'cide.claude-board')
    assert extension_lines(world.run('status')[1]) == []


def test_a_refused_apply_records_no_declined_pieces(tmp_path):
    world = World(tmp_path)
    installed(world)
    world.live_file('skills/sessions/SKILL.md', 'edited here\n')
    with_skills(world, ['sessions'], settings=FULL_SETTINGS, vscode_extensions=['sinter.sinter'])
    code, out = world.run('install', '--apply', now=NOW)
    assert code == 1 and 'Edited on this machine' in out
    assert 'declined_pieces' not in record(world)


def test_a_files_only_install_records_only_its_left_out_skills(tmp_path):
    world = World(tmp_path)
    with_skills(world, ['sessions'], install='files')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and len(warning_lines(out)) == 1
    assert record(world)['declined_pieces'] == ['new-project', 'knowledge', 'testing', 'backup']


def test_a_mod_dropped_by_settings_remove_counts_as_left_out(tmp_path):
    world = World(tmp_path)
    world.shared(FULL_SETTINGS)
    with_skills(world, ALL_SKILLS, vscode_extensions=['sinter.sinter'],
                settings_remove=['enabledPlugins.guard@sinter-mods'])
    [line] = warning_lines(world.run('install', '--machine', 'home')[1])
    assert line.startswith('Core pieces left out of this install: guard.')
