"""T12b (spec R5, I6, I7): the shipped `retire` entries for the old notice hook, run through a real in-process install
on a tmp home. `extensions.run_command` is faked (autouse): install.py never runs. Old names only via old_names."""
import json

import pytest

from helpers import ROOT, World
from sinterlib import config, extensions
from sinterlib.old_names import NEW_NOTICE_HOOK, OLD_NOTICE_HOOK


@pytest.fixture(autouse=True)
def no_editor_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(extensions, 'run_command', lambda command, timeout=None: calls.append(command) or 0)
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: 'code')
    return calls


def shipped_retire():
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    return shared[config.RETIRE_KEY]


def hook_entry(world, name):
    return {'matcher': 'startup', 'hooks': [{'type': 'command', 'command': f'python "{config.posix(world.claude)}/hooks/{name}"'}]}


def commands(world):
    groups = world.settings().get('hooks', {}).get('SessionStart', [])
    return [entry['command'] for group in groups for entry in group['hooks']]


def test_shipped_retire_names_the_old_notice_hook_command_and_file():
    retire = shipped_retire()
    assert '{python} "{claude}/hooks/' + OLD_NOTICE_HOOK + '"' in retire['hooks']
    assert '{claude}/hooks/' + OLD_NOTICE_HOOK in retire['files']


def test_old_notice_hook_retired_new_kept(tmp_path):
    world = World(tmp_path)
    world.shared({'hooks': {'SessionStart': [{'matcher': 'startup', 'hooks': [
                      {'type': 'command', 'command': '{python} "{claude}/hooks/' + NEW_NOTICE_HOOK + '"'}]}]},
                  config.RETIRE_KEY: shipped_retire()})
    world.sinter_file('hooks/' + NEW_NOTICE_HOOK, '# the notice hook\n')
    world.live_file('hooks/' + OLD_NOTICE_HOOK, '# the old notice hook\n')
    world.settings({'hooks': {'SessionStart': [hook_entry(world, OLD_NOTICE_HOOK)]}})
    old_command = f'python "{config.posix(world.claude)}/hooks/{OLD_NOTICE_HOOK}"'
    assert commands(world) == [old_command]
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0, out
    assert old_command not in commands(world)
    assert f'python "{config.posix(world.claude)}/hooks/{NEW_NOTICE_HOOK}"' in commands(world)
    assert world.live_bytes('hooks/' + OLD_NOTICE_HOOK) is None
    assert world.live_bytes('hooks/' + NEW_NOTICE_HOOK) == b'# the notice hook\n'
