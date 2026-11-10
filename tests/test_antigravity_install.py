"""install --harness antigravity: harness selection, the ~/.gemini/cide data dir, the record, link refusal, Claude-only
commands (j56 T1)."""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

import pytest

from helpers import World
from cidelib import config

NOW = datetime(2026, 11, 10, 9, 30, 0)


def gemini(world):
    return world.home / '.gemini'


def plugin(world):
    return gemini(world) / 'config' / 'plugins' / 'cide'


def skills_list(world, **extra):
    """A skills-only list: skill `s`, rule `one`; `extra` adds keys (harness, vscode_extensions)."""
    world.cide_file('skills/s/skill/SKILL.md', 'S')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one'], **extra})


def ag(world, **extra):
    """A list keyed for Antigravity."""
    skills_list(world, harness='antigravity', **extra)
    return gemini(world)


def record_file(path, data=None):
    path.mkdir(parents=True, exist_ok=True)
    (path / 'installed.json').write_text(json.dumps(data or {'machine': 'home'}), encoding='utf-8')


def junction(target, link):
    subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], check=True, capture_output=True)


def link(target, path):
    """A folder link: a symbolic link, else (Windows without the symlink privilege) a junction, else skip."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, path, target_is_directory=True)
    except OSError:
        if sys.platform != 'win32':
            pytest.skip('no symbolic links here')
        junction(target, path)


def test_select_flag_wins_over_records(tmp_path):
    world = World(tmp_path)
    record_file(world.claude / 'cide')
    record_file(gemini(world) / 'cide')
    assert config.select_harness('antigravity', world.env) == config.HarnessChoice(config.ANTIGRAVITY, True)


def test_select_one_record_picks_it(tmp_path):
    world = World(tmp_path)
    record_file(gemini(world) / 'cide')
    assert config.select_harness(None, world.env) == config.HarnessChoice(config.ANTIGRAVITY, True)


def test_select_both_records_claude_with_note(tmp_path):
    world = World(tmp_path)
    record_file(world.claude / 'cide')
    record_file(gemini(world) / 'cide')
    choice = config.select_harness(None, world.env)
    assert (choice.name, choice.fixed) == (config.CLAUDE, True) and '--harness antigravity' in choice.note


def test_select_no_record_list_key_decides(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    assert out.splitlines()[0].count('.gemini/config/plugins/cide') == 1


def test_select_default_claude(tmp_path):
    world = World(tmp_path)
    assert config.select_harness(None, world.env) == config.HarnessChoice(config.CLAUDE, False)


def test_list_harness_against_flag_refuses(tmp_path):
    world = World(tmp_path)
    skills_list(world, harness='claude')
    code, out = world.run('install', '--machine', 'home', '--harness', 'antigravity')
    assert code == 1 and 'says "harness": "claude"' in out


def test_list_harness_against_recorded_claude_refuses(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    ag(world)
    code, out = world.run('install', '--apply', now=NOW)
    assert code == 1 and 'says "harness": "antigravity"' in out, out
    assert not gemini(world).exists()


def test_bad_harness_value_refuses(tmp_path):
    world = World(tmp_path)
    skills_list(world, harness='gemini')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'must be "claude" or "antigravity"' in out


def test_antigravity_record_and_data_dir(tmp_path):
    world = World(tmp_path)
    data = ag(world) / 'cide'
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    record = json.loads((data / 'installed.json').read_text(encoding='utf-8'))
    assert record['harness'] == 'antigravity' and record['machine'] == 'home'
    assert not (world.claude / 'cide').exists()
    assert (data / 'backup').is_dir() and f'Backup: {(data / "backup").as_posix()}/' in out


def test_claude_record_has_no_harness_key(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert 'harness' not in json.loads((world.claude / 'cide' / 'installed.json').read_text(encoding='utf-8'))


def test_machine_file_copied_to_gemini_data(tmp_path):
    world = World(tmp_path)
    world.cide_file('skills/s/skill/SKILL.md', 'S')
    own = tmp_path / 'mine.json'
    own.write_text(json.dumps({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}), encoding='utf-8')
    code, out = world.run('install', '--machine-file', str(own), '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0, out
    assert (gemini(world) / 'cide' / 'machine.json').read_bytes() == own.read_bytes()
    assert not (world.claude / 'cide').exists()


@pytest.mark.parametrize('where', ['root', 'skills', 'skill'])
def test_link_refused_nothing_written(tmp_path, where):
    world = World(tmp_path)
    ag(world)
    linked = {'root': plugin(world), 'skills': plugin(world) / 'skills', 'skill': plugin(world) / 'skills' / 's'}[where]
    target = tmp_path / 'clone' / where
    target.mkdir(parents=True)
    link(target, linked)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'symbolic link or junction' in out and linked.as_posix() in out, out
    assert not (gemini(world) / 'cide' / 'installed.json').exists() and not any(target.iterdir())


@pytest.mark.skipif(sys.platform != 'win32', reason='junctions are Windows only')
def test_junction_refused_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    linked = plugin(world) / 'skills'
    linked.parent.mkdir(parents=True)
    target = tmp_path / 'clone' / 'skills'
    target.mkdir(parents=True)
    junction(target, linked)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'symbolic link or junction' in out and linked.as_posix() in out, out
    assert not (gemini(world) / 'cide' / 'installed.json').exists() and not any(target.iterdir())


def test_recorded_file_under_linked_folder_refused(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    clone = tmp_path / 'clone' / 's'
    clone.mkdir(parents=True)
    (clone / 'SKILL.md').write_bytes(b'S')
    shutil.rmtree(plugin(world) / 'skills' / 's')
    link(clone, plugin(world) / 'skills' / 's')
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one'], 'harness': 'antigravity'})
    code, out = world.run('install', '--apply', now=NOW)
    assert code == 1 and 'symbolic link or junction' in out, out
    assert (clone / 'SKILL.md').read_bytes() == b'S'


def test_claude_install_into_plugin_through_link_refused(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    (plugin(world) / 'skills').mkdir(parents=True)
    link(plugin(world) / 'skills', world.claude / 'skills')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'leads into the Antigravity plugin' in out, out


@pytest.mark.parametrize('argv', [('install', '--machine', 'home', '--harness', 'antigravity', '--sandbox'),
                                  ('install', '--machine', 'home', '--harness', 'antigravity', '--apply',
                                   '--remove-extension', 'x'),
                                  ('clear-allow',), ('copy-plugins',), ('packs',)])
def test_claude_only_commands_refuse_under_antigravity(tmp_path, argv):
    world = World(tmp_path)
    skills_list(world)
    if argv[0] != 'install':  # only an Antigravity install recorded here
        record_file(gemini(world) / 'cide', {'machine': 'home', 'harness': 'antigravity'})
    code, out = world.run(*argv, now=NOW)
    assert code == 1 and 'Claude Code only' in out, out
    assert not (world.claude / 'cide').exists() and not plugin(world).exists()


def test_antigravity_plan_has_no_settings_or_extensions(tmp_path):
    world = World(tmp_path)
    world.shared({'env': {'A': '1'}})
    ag(world, vscode_extensions=['x.y'])
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    assert 'settings:' not in out and 'VS Code' not in out
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert not (world.claude / 'settings.json').exists() and not (plugin(world) / 'settings.json').exists()
