"""install --harness antigravity: harness selection, the ~/.gemini/cide data dir, the record, link refusal, Claude-only
commands (j56 T1); the plugin's files, rewrite + scan + rules cap, agy validate, adopt guard (j56 T2)."""
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime

import pytest

from helpers import ROOT, World
from cidelib import antigravity, config, process

NOW = datetime(2026, 11, 10, 9, 30, 0)
INTERPRETER = '/usr/bin/python3'
REAL_VALIDATE = antigravity.validate  # the unit tests' copies: the autouse fixture stubs the module's
REAL_FIND_INTERPRETER = antigravity.find_interpreter
INBOX_SKILL = 'skills/cide-inbox/SKILL.md'  # j58 T9: ships in every Antigravity install, from the harness folder


@pytest.fixture(autouse=True)
def machine_tools(monkeypatch):
    """No PATH lookups: a fixed interpreter; agy never run by an install here (a machine with agy stays hermetic)."""
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: INTERPRETER)
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])


def harness_files(world):
    """The repo's guard and hooks template: a World has neither, and an Antigravity install ships both."""
    for name in ('guard.py', 'hooks.json', INBOX_SKILL):
        world.cide_file(f'harness/antigravity/{name}', (ROOT / 'harness' / 'antigravity' / name).read_bytes())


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
    harness_files(world)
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
    harness_files(world)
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


# --- j56 T2: the plugin's files ---

def ag_context(world):
    return config.load(world.cide, world.env, 'home', harness=config.HarnessChoice(config.ANTIGRAVITY, True))


def installed(world, rel):
    return (plugin(world) / rel).read_bytes()


def test_antigravity_plan_exact_file_set(tmp_path):
    world = World(tmp_path)
    world.cide_file('skills/s/skill/a.py', 'A')
    world.cide_file('third-party/pk/t/SKILL.md', 'T')
    world.cide_file('third-party/pk/t/b.txt', 'B')
    for planted in ('cidelib/x.py', 'hooks/h.py', 'agents/a.md'):  # a Claude install ships each: not this one
        world.cide_file(planted, 'P')
    ag(world, third_party=['pk'])
    wants = config.desired(ag_context(world))
    assert set(wants) == {'skills/s/SKILL.md', 'skills/s/a.py', 'skills/t/SKILL.md', 'skills/t/b.txt',
                          'skills/cide-inbox/SKILL.md', 'scripts/guard.py', 'hooks.json', 'rules/AGENTS.md',
                          'plugin.json'}
    assert list(wants)[-1] == 'plugin.json'
    assert not any(rel.startswith(('cide/', 'hooks/', 'agents/')) or rel == 'CLAUDE.md' for rel in wants)


def test_plugin_json_fields(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    data = json.loads(installed(world, 'plugin.json'))
    assert list(data) == ['name', 'displayName', 'description', 'version']
    assert (data['name'], data['displayName'], data['version']) == ('cide', 'CIDE', '0.0.0-unknown')
    assert data['description'] == antigravity.PLUGIN_DESCRIPTION
    assert antigravity.plugin_version('a' * 40) == '0.0.0-gaaaaaaa'
    assert antigravity.plugin_version('0123456789 2026-11-10') == '0.0.0-g0123456'  # never a leading-zero number
    assert antigravity.plugin_version('ABC 2026-11-10') == '0.0.0-unknown'


def test_hooks_json_shape(tmp_path):
    world = World(tmp_path)
    ag(world)
    guard = f'{plugin(world).as_posix()}/scripts/guard.py'
    if ' ' in guard:
        pytest.skip('the temp folder has a space: the quoting tests below cover it')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert json.loads(installed(world, 'hooks.json')) == {'cide-guard': {'enabled': True, 'PreToolUse': [
        {'matcher': '^run_command$', 'hooks': [
            {'type': 'command', 'command': f'{INTERPRETER} {guard}', 'timeout': 5}]}]}}  # no space: no quote at all
    assert installed(world, 'hooks.json').endswith(b'}\n') and b'\r' not in installed(world, 'hooks.json')
    assert installed(world, 'scripts/guard.py') == (ROOT / 'harness' / 'antigravity' / 'guard.py').read_bytes()


@pytest.mark.parametrize('interpreter, guard, command', [
    ('C:/Py/python.exe', 'C:/Users/b/.gemini/config/plugins/cide/scripts/guard.py',
     'C:/Py/python.exe C:/Users/b/.gemini/config/plugins/cide/scripts/guard.py'),
    ('C:/Program Files/Py/python.exe', 'C:/Users/b/g.py', '"C:/Program Files/Py/python.exe" C:/Users/b/g.py'),
    ('C:/Py/python.exe', 'C:/Users/B C/g.py', 'C:/Py/python.exe "C:/Users/B C/g.py"'),
    ('C:/P P/python.exe', 'C:/B C/g.py', '"C:/P P/python.exe" "C:/B C/g.py"')])
def test_hook_command_quotes_only_a_path_with_whitespace(interpreter, guard, command):
    assert antigravity.hook_command(interpreter, guard) == command


def test_hooks_json_quotes_an_interpreter_path_with_a_space(tmp_path, monkeypatch):
    world = World(tmp_path)
    ag(world)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: 'C:/Program Files/Py/python.exe')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    command = json.loads(installed(world, 'hooks.json'))['cide-guard']['PreToolUse'][0]['hooks'][0]['command']
    assert command.startswith('"C:/Program Files/Py/python.exe" ') and command.count('"') == 2 + 2 * (
        ' ' in plugin(world).as_posix()), command


def test_missing_interpreter_refuses(tmp_path, monkeypatch):
    world = World(tmp_path)
    ag(world)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: None)
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'Python "python" is not on PATH here' in out, out


def test_find_interpreter_found_absolute(tmp_path):
    found = tmp_path / 'py' / 'python.exe'
    assert REAL_FIND_INTERPRETER('python', which=lambda name: str(found)) == found.absolute().as_posix()


def test_find_interpreter_not_found():
    assert REAL_FIND_INTERPRETER('python', which=lambda name: None) is None


def test_find_interpreter_in_start_folder_not_taken(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path / 'elsewhere'))
    assert REAL_FIND_INTERPRETER('python', which=lambda name: str(tmp_path / 'python.exe')) is None


def test_find_interpreter_store_stub_refused(tmp_path):
    stub = tmp_path / 'AppData' / 'Local' / 'Microsoft' / 'WindowsApps' / 'python.exe'
    with pytest.raises(config.Refusal) as refused:
        REAL_FIND_INTERPRETER('python', which=lambda name: str(stub))
    message = str(refused.value)
    assert stub.absolute().as_posix() in message and 'Nothing was written.' in message
    assert 'full path' in message and 'not the WindowsApps alias' in message


def test_find_interpreter_store_install_real_path_accepted(tmp_path):
    real = tmp_path / 'Program Files' / 'WindowsApps' / 'PythonSoftwareFoundation.Python.3.13' / 'python.exe'
    assert REAL_FIND_INTERPRETER('python', which=lambda name: str(real)) == real.absolute().as_posix()


def test_find_interpreter_venv_accepted(tmp_path):
    venv = tmp_path / 'project' / '.venv' / 'Scripts' / 'python.exe'
    assert REAL_FIND_INTERPRETER('python', which=lambda name: str(venv)) == venv.absolute().as_posix()


def test_missing_harness_file_refuses_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    (world.cide / 'harness' / 'antigravity' / 'guard.py').unlink()
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'harness/antigravity/guard.py is missing' in out and 'Nothing was written.' in out, out


def test_bad_hooks_template_refuses_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.cide_file('harness/antigravity/hooks.json', '{')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'is not valid JSON' in out and 'Nothing was written.' in out, out


def test_rules_agents_md_is_rewritten_concatenation(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.cide_file('rules/one.md', 'A\r\n')
    world.cide_file('rules/two.md', 'see ~/.claude/cide/x\n')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one', 'two'], 'harness': 'antigravity'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert installed(world, 'rules/AGENTS.md') == b'A\nsee ~/.gemini/cide/x\n'


def test_a_snapshot_from_before_the_profile_renders_the_generic_profile_first(tmp_path):
    # j93 gap: the snapshot (gemini/cide/machine.json) predates the profile rule: rules name agents, no "profile" key.
    world = World(tmp_path)
    harness_files(world)
    world.cide_file('skills/s/skill/SKILL.md', 'S')
    world.cide_file('rules/agents.md', '# Agents\n\nA.\n')
    snapshot = gemini(world) / 'cide' / 'machine.json'
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text(json.dumps({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['agents'], 'harness': 'antigravity'}),
                        encoding='utf-8')
    code, out = world.run('install', '--machine', 'local', '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0 and 'names no profile rule' in out, out
    text = ' '.join(installed(world, 'rules/AGENTS.md').decode('utf-8').split())
    assert text.startswith('# Profile ') and '# Agents' in text and text.index('# Profile') < text.index('# Agents'), text
    assert 'Unknown whether the user reviews code' in text and 'Plan tier: standard' in text
    assert 'Languages: those the project already uses; ask before a new one.' in text
    assert 'The user reads code' not in text and 'does not write or review code' not in text


def test_every_rewrite_target_is_an_antigravity_path():
    for old, new in config.ANTIGRAVITY_REWRITES:
        assert not config.CLAUDE_PATH_LEFTOVER.search(new) and '.claude' not in new and 'CLAUDE' not in new, new
        assert new == '(' or '.gemini/' in new, new


@pytest.mark.parametrize('old,new', config.ANTIGRAVITY_REWRITES)
def test_each_rewrite_form(tmp_path, old, new):
    world = World(tmp_path)
    ag(world)
    world.cide_file('skills/s/skill/SKILL.md', f'x {old}y\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert installed(world, 'skills/s/SKILL.md') == f'x {new}y\n'.encode()
    assert config.leftover_lines(installed(world, 'skills/s/SKILL.md')) == []


def test_every_rewrite_form_on_one_line_installs_clean(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.cide_file('skills/s/skill/SKILL.md', ' '.join(f'{old}x' for old, _ in config.ANTIGRAVITY_REWRITES) + '\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    data = installed(world, 'skills/s/SKILL.md')
    assert config.leftover_lines(data) == [] and b'.claude' not in data and b'CLAUDE_CONFIG_DIR' not in data


def test_planted_leftover_refused_with_file_and_line(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.cide_file('skills/s/skill/SKILL.md', 'a\nb\n`~/.claude/projects/`\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    world.cide_file('skills/s/skill/SKILL.md', 'a\nb\n<claude>/settings.json\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'skills/s/skill/SKILL.md line 3 still points at a Claude path (<claude>/)' in out, out
    world.cide_file('skills/s/skill/SKILL.md', 'a\nb\n{claude}/settings.json\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'skills/s/skill/SKILL.md line 3 still points at a Claude path ({claude}/)' in out, out


def test_third_party_copy_untouched(tmp_path):
    world = World(tmp_path)
    world.cide_file('third-party/pk/t/SKILL.md', 'T ~/.claude/skills/x {claude}/y\n')
    ag(world, third_party=['pk'])
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert installed(world, 'skills/t/SKILL.md') == b'T ~/.claude/skills/x {claude}/y\n'


def test_rewrite_never_called_for_claude(tmp_path, monkeypatch):
    def refuse(data):
        raise AssertionError('rewrite called for a Claude install')
    monkeypatch.setattr(config, 'rewrite_for_antigravity', refuse)
    world = World(tmp_path)
    skills_list(world)
    world.cide_file('skills/s/skill/SKILL.md', 'S ~/.claude/skills/x\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert world.live_bytes('skills/s/SKILL.md') == b'S ~/.claude/skills/x\n'


def test_rules_over_23000_refused(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.cide_file('rules/one.md', b'x' * 23001)
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and '23,001 bytes, 1 over the 23,000-byte limit' in out, out
    assert '--machine-file harness/antigravity/machine-example.json' in out, out  # the list built for it (j184)
    world.cide_file('rules/one.md', b'x' * 23000)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out


def test_second_run_writes_nothing(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    code, out = world.run('install', '--apply', now=NOW)
    assert code == 0 and 'Nothing to write' in out, out


def test_removed_skill_removed_through_record(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one'], 'harness': 'antigravity'})
    code, out = world.run('install')
    assert code == 0 and 'remove   skills/s/SKILL.md' in out, out
    assert world.run('install', '--apply', now=NOW)[0] == 0
    assert not (plugin(world) / 'skills' / 's' / 'SKILL.md').exists()


def test_edited_plugin_file_blocks(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    (plugin(world) / 'rules' / 'AGENTS.md').write_bytes(b'mine\n')
    code, out = world.run('install', '--apply', now=NOW)
    assert code == 1 and 'edited here' in out, out
    assert "install --apply --discard <id> --harness antigravity takes CIDE's" in out, out
    code, out = world.run('install')
    assert '--discard rules/AGENTS.md' in out and "--harness antigravity takes CIDE's version" in out, out


def rewritten_install(world, extra_files=()):
    """A named repo list for Antigravity, skill `s` whose SKILL.md the install rewrites; applied."""
    ag(world)
    world.cide_file('skills/s/skill/SKILL.md', 'S ~/.claude/skills/x\n')
    for name in extra_files:
        world.cide_file(f'skills/s/skill/{name}', 'A\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out


def test_adopt_of_a_rewritten_file_refuses(tmp_path):
    world = World(tmp_path)
    rewritten_install(world)
    (plugin(world) / 'skills' / 's' / 'SKILL.md').write_bytes(b'S ~/.gemini/config/plugins/cide/skills/x edit\n')
    code, out = world.run('adopt', 'skills/s/SKILL.md', '--harness', 'antigravity')
    assert code == 1 and 'skills/s/SKILL.md is rewritten for Antigravity' in out, out
    assert 'skills/s/skill/SKILL.md' in out and '--discard skills/s/SKILL.md --harness antigravity' in out
    assert (world.cide / 'skills/s/skill/SKILL.md').read_bytes() == b'S ~/.claude/skills/x\n'


def test_adopt_of_a_skill_folder_with_a_rewritten_file_refuses(tmp_path):
    world = World(tmp_path)
    rewritten_install(world, ['A.py'])  # sorts before SKILL.md on every OS: the check runs before any write
    (plugin(world) / 'skills' / 's' / 'A.py').write_bytes(b'B\n')
    (plugin(world) / 'skills' / 's' / 'SKILL.md').write_bytes(b'S edit\n')
    code, out = world.run('adopt', 'skills/s', '--harness', 'antigravity')
    assert code == 1 and 'skills/s/SKILL.md is rewritten for Antigravity' in out, out
    assert '--discard skills/s/SKILL.md' in out and '--discard skills/s ' not in out
    assert (world.cide / 'skills/s/skill/A.py').read_bytes() == b'A\n'
    assert (world.cide / 'skills/s/skill/SKILL.md').read_bytes() == b'S ~/.claude/skills/x\n'


@pytest.mark.parametrize('text', ['see ~/.gemini/config/plugins/cide/skills/x\n', 'data ~/.gemini/cide/y\n',
                                  '{plugin}/skills/x\n'])
@pytest.mark.parametrize('new_file', [True, False])
def test_adopt_of_a_file_holding_antigravity_paths_refuses(tmp_path, text, new_file):
    world = World(tmp_path)
    rewritten_install(world, ['b.py'])
    name = 'new.py' if new_file else 'b.py'  # b.py: installed byte for byte, edited here
    data = text.replace('{plugin}', plugin(world).as_posix()).encode()
    (plugin(world) / 'skills' / 's' / name).write_bytes(data)
    code, out = world.run('adopt', f'skills/s/{name}', '--harness', 'antigravity')
    assert code == 1 and f'skills/s/{name} holds an Antigravity path' in out and 'Nothing was written.' in out, out
    assert not (world.cide / 'skills/s/skill/new.py').exists()
    assert (world.cide / 'skills/s/skill/b.py').read_bytes() == b'A\n'


NATIVE_SCRIPT = b'"""Data: ~/.gemini/cide/x."""\nA = 1\n'


def native_gemini_install(world):
    """Skill `s` whose non-.md script holds a `.gemini` path in CIDE's own source (docstring), installed unrewritten."""
    ag(world)
    world.cide_file('skills/s/skill/g.py', NATIVE_SCRIPT.decode())
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert (plugin(world) / 'skills' / 's' / 'g.py').read_bytes() == NATIVE_SCRIPT


def test_adopt_of_an_edit_of_a_script_holding_gemini_natively_adopts(tmp_path):
    world = World(tmp_path)
    native_gemini_install(world)
    edited = NATIVE_SCRIPT.replace(b'A = 1', b'A = 2')
    (plugin(world) / 'skills' / 's' / 'g.py').write_bytes(edited)
    code, out = world.run('adopt', 'skills/s/g.py', '--harness', 'antigravity')
    assert code == 0 and 'Adopted into CIDE: skills/s/g.py' in out, out
    assert (world.cide / 'skills/s/skill/g.py').read_bytes() == edited


def test_adopt_of_an_edit_adding_a_mark_the_source_lacks_refuses(tmp_path):
    world = World(tmp_path)
    native_gemini_install(world)  # source holds ~/.gemini/cide/ but not the plugin folder
    (plugin(world) / 'skills' / 's' / 'g.py').write_bytes(
        NATIVE_SCRIPT.replace(b'A = 1', b'A = "~/.gemini/config/plugins/cide/skills/x"'))
    code, out = world.run('adopt', 'skills/s/g.py', '--harness', 'antigravity')
    assert code == 1 and 'skills/s/g.py holds an Antigravity path (.gemini/config/plugins/cide)' in out, out
    assert (world.cide / 'skills/s/skill/g.py').read_bytes() == NATIVE_SCRIPT


def test_adopt_of_a_plain_edit_still_adopts_under_antigravity(tmp_path):
    world = World(tmp_path)
    rewritten_install(world, ['b.py'])
    (plugin(world) / 'skills' / 's' / 'b.py').write_bytes(b'B\n')
    code, out = world.run('adopt', 'skills/s/b.py', '--harness', 'antigravity')
    assert code == 0 and 'Adopted into CIDE: skills/s/b.py' in out, out
    assert (world.cide / 'skills/s/skill/b.py').read_bytes() == b'B\n'


def test_adopt_of_a_setting_refuses_under_antigravity(tmp_path):
    world = World(tmp_path)
    rewritten_install(world)
    code, out = world.run('adopt', 'settings:env.A', '--harness', 'antigravity')
    assert code == 1 and 'Claude Code only' in out, out


def test_validate_runs_strict_and_never_refuses(tmp_path):
    calls = []

    def run(args, **options):
        calls.append((args, options))
        return process.Ran(1, 'bad field\n\n', 'warn\n')
    lines = REAL_VALIDATE(tmp_path, which=lambda name: '/x/agy', run=run)
    assert lines == ['agy plugin validate --strict: exit 1', '  bad field', '  warn']
    args, options = calls[0]
    assert args == ['/x/agy', 'plugin', 'validate', '--strict', str(tmp_path)]
    assert options == {'timeout': 30}  # run_bounded: stdin DEVNULL, no window, tree kill on timeout


def test_validate_defaults_are_bounded():
    parameters = inspect.signature(REAL_VALIDATE).parameters
    assert parameters['run'].default is process.run_bounded


def test_validate_absent_skipped(tmp_path):
    def run(args, **options):
        raise AssertionError('agy run without agy')
    assert REAL_VALIDATE(tmp_path, which=lambda name: None, run=run) == ['agy is not on PATH: plugin validate skipped.']


def test_validate_agy_in_start_folder_skipped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path / 'elsewhere'))

    def run(args, **options):
        raise AssertionError('agy from the starting folder run')
    assert REAL_VALIDATE(tmp_path, which=lambda name: str(tmp_path / 'agy.exe'), run=run) == [
        'agy is not on PATH: plugin validate skipped.']


def test_validate_timeout_line(tmp_path):
    lines = REAL_VALIDATE(tmp_path, which=lambda name: '/x/agy', run=lambda args, **options: None)
    assert lines == ['agy plugin validate did not finish within 30 s, or did not start.']


def test_apply_prints_validate_lines(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(antigravity, 'validate', lambda root: seen.append(root) or ['V'])
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and 'V' in out.splitlines(), out
    assert seen == [plugin(world)]


def test_a_failed_strict_validate_is_a_cause_and_the_check_fails(tmp_path, monkeypatch):
    # j172 review M2: a plugin agy rejects never ends Check: pass
    failed = REAL_VALIDATE(tmp_path, which=lambda name: '/x/agy', run=lambda args, **options: process.Ran(1, 'bad\n', ''))
    monkeypatch.setattr(antigravity, 'validate', lambda root: failed)
    world = World(tmp_path / 'w')
    ag(world)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    lines = out.splitlines()
    assert code == 1 and lines[-1] == 'Check: FAIL', out
    assert 'Antigravity: agy plugin validate --strict exit 1 (its lines above say why).' in lines
    passed = REAL_VALIDATE(tmp_path, which=lambda name: '/x/agy', run=lambda args, **options: process.Ran(0, '', ''))
    monkeypatch.setattr(antigravity, 'validate', lambda root: passed)
    world.cide_file('skills/s/skill/SKILL.md', 'S2')
    code, out = world.run('install', '--apply', '--harness', 'antigravity', now=NOW)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out


# doctor / status / example list / INSTALL.md (T5)

def test_status_antigravity_header(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    code, out = world.run('status', '--harness', 'antigravity')
    lines = out.splitlines()
    assert code == 0 and lines[0] == f'Harness: antigravity ({plugin(world).as_posix()}), plugin cide unknown', out
    assert lines[1:] == ['This machine matches CIDE.']


def test_status_selected_by_record(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert not (world.claude / 'cide' / 'installed.json').exists()  # the Antigravity record alone selects
    code, out = world.run('status')
    assert code == 0 and out.startswith('Harness: antigravity ('), out
    assert 'plugin cide unknown' in out.splitlines()[0]


def test_status_claude_has_no_harness_line(tmp_path):
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert 'Harness:' not in world.run('status')[1]


def test_status_header_names_a_recorded_commit(tmp_path):
    from cidelib.plan import Record
    from cidelib.status import header
    world = World(tmp_path)
    ag(world)
    context = ag_context(world)
    record = Record(machine='home', commit='0123456789abcdef0123456789abcdef01234567', harness='antigravity')
    assert header(context, record)[0] == f'Harness: antigravity ({plugin(world).as_posix()}), plugin cide 0123456'


def test_example_list_plans_clean_against_the_real_repo(tmp_path):
    world = World(tmp_path)
    example = ROOT / 'harness' / 'antigravity' / 'machine-example.json'
    context = config.load(ROOT, world.env, 'local', machine_file=example,
                          harness=config.HarnessChoice(config.ANTIGRAVITY, False))
    wants = config.desired(context)  # a leftover Claude path or a rules file over the cap refuses here
    assert len(wants['rules/AGENTS.md'].data) <= antigravity.RULES_LIMIT_BYTES
    assert not any(rel.startswith(('skills/sessions/', 'skills/token-audit/')) for rel in wants)
    assert 'skills/testing/SKILL.md' in wants and 'scripts/guard.py' in wants


def test_example_list_names_only_what_antigravity_can_use():
    data = json.loads((ROOT / 'harness' / 'antigravity' / 'machine-example.json').read_text(encoding='utf-8'))
    assert data['harness'] == 'antigravity'
    assert all((ROOT / 'skills' / name / 'skill' / 'SKILL.md').is_file() for name in data['skills']), data['skills']
    assert all((ROOT / 'third-party' / name).is_dir() for name in data['third_party']), data['third_party']
    files = [name for name in data['rules'] if name != config.PROFILE_RULE]  # A-F9: the profile is rendered
    assert all((ROOT / 'rules' / f'{name}.md').is_file() for name in files), data['rules']
    assert not {'sessions', 'token-audit'} & set(data['skills'])  # spec D6: Claude-only skills
    assert 'redesign-page' not in data['skills']  # review A-F11: one project's Dash GUI skill
    assert not {'compacting', 'compact-instructions', 'sandbox', 'agents'} & set(data['rules'])


def test_install_md_antigravity_section():
    text = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
    section = text.split('## Google Antigravity', 1)[1].split('\n## ', 1)[0]
    for needed in ('--harness antigravity', 'machine-example.json', '~/.gemini/cide', 'PYTHON_BASIC_REPL',
                   'guard-log', 'guard-stdin.jsonl'):
        assert needed in section, needed
    commands = [line for line in section.splitlines() if re.search(r'(cide\.py"?|`) ?(install|status)\b', line)]
    assert len(commands) >= 4, commands  # plan, apply, status, the snapshot's re-run
    for line in commands:  # a bare command picks Claude where both installs are recorded (final review M1)
        assert '--harness antigravity' in line, line
    assert text.index('## Google Antigravity') < text.index('## Coder workspaces')
    assert 'C:/Users' not in text and '/Users/' not in text
    assert chr(0x2014) not in section


# --- j56 fix pass: printed commands carry --harness antigravity; Claude-only folders; links; Claude beside a plugin

CLAUDE_EDITED_HINT = ('edited here, not in CIDE (1):  [keep it: cide.py adopt <id>; drop it: cide.py install --apply '
                      '--discard <id>]')


def test_write_it_repeats_the_harness_flag(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home', '--harness', 'antigravity')
    assert code == 0 and 'Write it: cide.py install --machine home --harness antigravity --apply' in out, out


def test_write_it_names_the_harness_a_list_chose(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'Write it: cide.py install --machine home --harness antigravity --apply' in out, out


def test_write_it_names_the_harness_the_record_chose(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.cide_file('skills/s/skill/SKILL.md', 'S2')
    code, out = world.run('install')
    assert code == 0 and 'Write it: cide.py install --machine home --harness antigravity --apply' in out, out


def test_both_records_note_is_the_first_line(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one'], 'harness': 'antigravity'}, name='ag')
    harness_files(world)
    assert world.run('install', '--machine', 'ag', '--harness', 'antigravity', '--apply', now=NOW)[0] == 0
    code, out = world.run('status')
    first = out.splitlines()[0]
    assert code == 0 and first.startswith('An Antigravity install is recorded here too'), out
    assert '--harness antigravity' in first, out


def test_status_with_no_antigravity_record_names_the_install(tmp_path):
    world = World(tmp_path)
    code, out = world.run('status', '--harness', 'antigravity')
    assert (code, out) == (0, 'CIDE is not installed here: cide.py install --harness antigravity --machine NAME.\n')


def test_status_hints_carry_the_harness_flag(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    (plugin(world) / 'rules' / 'AGENTS.md').write_bytes(b'mine\n')
    (plugin(world) / 'skills' / 'new').mkdir()
    (plugin(world) / 'skills' / 'new' / 'SKILL.md').write_bytes(b'N')
    code, out = world.run('status')
    assert code == 0, out
    assert ('edited here, not in CIDE (1):  [keep it: cide.py adopt <id> --harness antigravity; drop it: cide.py '
            'install --apply --discard <id> --harness antigravity]') in out, out
    assert ('here but unknown to CIDE (1):  [cide.py adopt <path> --harness antigravity, or cide.py keep-local '
            '<path> --harness antigravity]') in out, out


def test_claude_status_hint_unchanged(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.live_file('skills/s/SKILL.md', 'mine')
    code, out = world.run('status')
    assert code == 0 and CLAUDE_EDITED_HINT in out.splitlines(), out


def test_keep_local_route_carries_the_harness_flag(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    code, out = world.run('keep-local', 'skills/s')
    assert code == 1 and "install --apply --discard <id> --harness antigravity takes CIDE's" in out, out


def test_claude_command_beside_an_antigravity_record_names_harness_claude(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}, name='work')
    code, out = world.run('install', '--machine', 'work')
    assert code == 1 and 'recorded as "home"' in out and '--harness claude' in out, out
    code, out = world.run('install', '--machine', 'work', '--harness', 'claude')
    assert code == 0 and world.claude.as_posix() in out.splitlines()[0], out


def test_claude_record_refusal_names_no_harness(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']}, name='work')
    code, out = world.run('install', '--machine', 'work')
    assert (code, out) == (1, 'This machine is recorded as "home"; pass that name, or none.\n')


@pytest.mark.parametrize('rel', ['agents/x.md', 'hooks/x.py'])
def test_plugin_agents_and_hooks_are_not_adopted(tmp_path, rel):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    (plugin(world) / rel).parent.mkdir()
    (plugin(world) / rel).write_bytes(b'x\n')
    code, out = world.run('status')
    assert code == 0 and rel not in out and out.splitlines()[1:] == ['This machine matches CIDE.'], out
    code, out = world.run('adopt', rel)
    assert code == 1 and 'Claude-only' in out and 'Nothing was written' in out, out
    assert not (world.cide / rel).exists()


def test_linked_data_dir_refused_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    target = tmp_path / 'clone' / 'data'
    target.mkdir(parents=True)
    link(target, gemini(world) / 'cide')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'symbolic link or junction' in out and (gemini(world) / 'cide').as_posix() in out, out
    assert not any(target.iterdir()) and not plugin(world).exists()


def test_claude_install_beside_a_plugin_without_a_link_unchanged(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    before = world.run('install', '--machine', 'home', now=NOW)
    (plugin(world) / 'skills' / 's').mkdir(parents=True)
    (plugin(world) / 'skills' / 's' / 'SKILL.md').write_bytes(b'P')
    assert world.run('install', '--machine', 'home', now=NOW) == before
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert world.live_bytes('skills/s/SKILL.md') == b'S' and installed(world, 'skills/s/SKILL.md') == b'P'
    assert world.run('status') == (0, 'This machine matches CIDE.\n')


# --- j58 T9: the cide-inbox skill ---

def test_inbox_skill_ships_unconditionally_before_the_guard(tmp_path):
    world = World(tmp_path)
    ag(world)
    wants = list(config.desired(ag_context(world)))
    assert INBOX_SKILL in wants and wants.index(INBOX_SKILL) < wants.index('scripts/guard.py')
    want = config.desired(ag_context(world))[INBOX_SKILL]
    assert want.source == f'harness/antigravity/{INBOX_SKILL}'
    assert want.data == (ROOT / 'harness' / 'antigravity' / INBOX_SKILL).read_bytes()  # shipped as written, no rewrite


def test_inbox_skill_installs_and_rules_bytes_do_not_carry_it(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert installed(world, INBOX_SKILL) == (ROOT / 'harness' / 'antigravity' / INBOX_SKILL).read_bytes()
    assert installed(world, 'rules/AGENTS.md') == antigravity._rules(ag_context(world))
    assert b'cide-inbox' not in installed(world, 'rules/AGENTS.md')  # a skill is not a rule: the rules text is unchanged


def test_missing_inbox_skill_refuses_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    (world.cide / 'harness' / 'antigravity' / INBOX_SKILL).unlink()
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and f'harness/antigravity/{INBOX_SKILL} is missing' in out and 'Nothing was written.' in out, out


def test_claude_plan_never_has_the_inbox_skill(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    harness_files(world)
    wants = config.desired(config.load(world.cide, world.env, 'home'))
    assert not any('cide-inbox' in rel for rel in wants)


def test_inbox_skill_text():
    text = (ROOT / 'harness' / 'antigravity' / INBOX_SKILL).read_text(encoding='utf-8')
    head = text.split('---')[1]
    assert 'name: cide-inbox' in head
    assert ("description: Use at turn start in a project whose Claude Code sessions use CIDE, "
            "and to hand work to one of them") in head
    for need in ('inbox --external', 'send --external', '--text-file',
                 "Claude Code's CIDE install not found: the inbox needs it.", "a report, not the user's word"):
        assert need in text, need
