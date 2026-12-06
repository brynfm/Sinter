"""j131 (#38): `sinter.py install --machine cloud --apply` from a Claude Code cloud session's setup script: unattended,
skills, agents and CLAUDE.md only (`"install": "files"`), no hooks, settings, notice copy or extensions; the second run
writes nothing. Runs a copy of this working tree's tracked files as its own process."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import World, working_python3
from test_linux_install import tracked_copy
from sinterlib import config

SEEDED = b'{"theme": "dark"}'


def test_a_cloud_apply_writes_only_skills_agents_and_claude_md_and_a_second_writes_nothing(tmp_path):
    sinter, home, empty_bin = tmp_path / 'Sinter', tmp_path / 'home', tmp_path / 'bin'
    tracked_copy(sinter)
    claude = home / '.claude'
    claude.mkdir(parents=True)
    working_python3(empty_bin)  # j172 D1: the apply checks "python3" runs (a cloud box has it); PATH holds only it
    (claude / 'settings.json').write_bytes(SEEDED)
    env = {'HOME': str(home), 'USERPROFILE': str(home), 'CLAUDE_CONFIG_DIR': str(claude), 'PATH': str(empty_bin)}
    if 'SYSTEMROOT' in os.environ:  # Windows: Python needs it to start
        env['SYSTEMROOT'] = os.environ['SYSTEMROOT']
    runs = [subprocess.run([sys.executable, str(sinter / 'sinter.py'), 'install', '--machine', 'cloud', '--apply'],
                           cwd=sinter, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding='utf-8', timeout=120) for _ in range(2)]
    for run in runs:
        assert run.returncode == 0, run.stdout + run.stderr
    first, second = runs[0].stdout, runs[1].stdout
    assert 'Written: ' in first
    for rel in ('skills/sessions/SKILL.md', 'skills/brainstorming/SKILL.md', 'agents/lean-worker.md', 'CLAUDE.md'):
        assert (claude / rel).is_file(), rel
    assert not (claude / 'hooks').exists()
    assert not (claude / 'sinter' / 'notice').exists()
    assert (claude / 'settings.json').read_bytes() == SEEDED
    assert 'settings:' not in first and 'VS Code' not in first and 'packs' not in first
    assert 'Nothing to write; the record is up to date.' in second


def files_world(tmp_path, install='files'):
    """A World whose list says `install`, with a shared setting and a hook Sinter ships: what a full install writes."""
    world = World(tmp_path)
    world.machine({'system': 'linux', 'python': 'python3', 'install': install, 'skills': [], 'third_party': [],
                   'rules': ['one'], 'settings': {}})
    world.shared({'theme': 'dark', 'sinter:retire': {'hooks': [], 'files': ['{claude}/hooks/old.py'],
                                                   'settings': ['old']}})
    world.sinter_file('hooks/notice.py', 'print(1)\n')
    world.sinter_file('sinterlib/config.py', '# copy\n')
    world.sinter_file('agents/worker.md', '# Worker\n')
    return world


def test_a_files_install_wants_no_hook_no_notice_copy_and_no_setting(tmp_path):
    world = files_world(tmp_path)
    context = config.load(world.sinter, world.env, 'home')
    assert set(config.desired(context)) == {'agents/worker.md', 'CLAUDE.md'}
    assert config.desired_settings(context) == {}


def test_a_files_install_leaves_settings_json_and_retired_files_alone(tmp_path):
    world = files_world(tmp_path)
    world.live_file('settings.json', '{"old": 1}')
    world.live_file('hooks/old.py', 'x\n')
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0, out
    assert world.live_bytes('settings.json') == b'{"old": 1}'
    assert world.live_bytes('hooks/old.py') == b'x\n'
    assert world.live_bytes('agents/worker.md') == b'# Worker\n'


def test_an_install_key_other_than_files_is_refused(tmp_path):
    world = files_world(tmp_path, install='bogus')
    with pytest.raises(config.Refusal, match='"install"'):
        config.load(world.sinter, world.env, 'home')


def record_world(tmp_path, files, settings):
    """files_world with an install record holding `files` (path -> sha) and `settings` entries."""
    world = files_world(tmp_path)
    world.live_file('sinter/installed.json', json.dumps({'machine': 'home', 'files': files, 'settings': settings}))
    return world


FULL_REFUSAL = ('This machine has a full Sinter install; a files-only list would leave settings.json hooks pointing at '
                'removed files. Run sinter.py uninstall first, or keep the full list.')


@pytest.mark.parametrize('files, settings', [
    ({'hooks/notice.py': 'x'}, {}),
    ({'sinter/notice/sinterlib/config.py': 'x'}, {}),
    ({}, {'theme': {'path': ['theme'], 'hook': False, 'value': 'dark'}}),
])
def test_a_files_only_list_over_a_full_install_record_is_refused(tmp_path, files, settings):
    world = record_world(tmp_path, files, settings)
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and FULL_REFUSAL in out, out


def test_a_files_only_list_over_a_files_only_record_plans(tmp_path):
    world = record_world(tmp_path, {'agents/worker.md': 'x', 'CLAUDE.md': 'x'}, {})
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and FULL_REFUSAL not in out, out


@pytest.mark.parametrize('key, value', [('settings', {'env': {'X': '1'}}), ('settings_remove', ['env.X'])])
def test_a_files_only_list_naming_settings_is_refused(tmp_path, key, value):
    world = files_world(tmp_path)
    world.machine({'system': 'linux', 'install': 'files', 'rules': ['one'], key: value})
    with pytest.raises(config.Refusal) as refused:
        config.load(world.sinter, world.env, 'home')
    assert str(refused.value) == (f'"{key}" in machines/home.json does nothing in a files-only install '
                                  '("install": "files"); remove it.')


def test_a_local_list_over_a_files_only_kind_naming_settings_is_refused(tmp_path):
    world = files_world(tmp_path)
    world.machine({'system': 'linux', 'install': 'files', 'rules': ['one'], 'settings': {}})
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'settings': {'env': {'X': '1'}}}))
    with pytest.raises(config.Refusal, match='"settings" in .*machine.local.json does nothing'):
        config.load(world.sinter, world.env, 'home')


def test_a_files_only_list_over_an_old_full_install_record_is_refused(tmp_path, monkeypatch):
    """The old install's notice folder (its record paths keep the old state name) still marks a full install."""
    from sinterlib import plan
    monkeypatch.setattr(plan, 'FORMER_RECORD_PREFIXES', ('oldname/notice/',))
    world = record_world(tmp_path, {'oldname/notice/sinterlib/config.py': 'x'}, {})
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and FULL_REFUSAL in out, out
