"""install --harness antigravity: harness selection, the ~/.gemini/sinter data dir, the record, link refusal, Claude-only
commands (j56 T1); the plugin's files, rewrite + scan + rules cap, agy validate, adopt guard (j56 T2)."""
import ast
import importlib.util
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
from sinterlib import antigravity, codex, config, contribute, pack, process, proven, tool_list
from sinterlib import plan as planning
from sinterlib.old_names import OLD_STATE

NOW = datetime(2026, 11, 10, 9, 30, 0)
INTERPRETER = '/usr/bin/python3'
REAL_VALIDATE = antigravity.validate  # the unit tests' copies: the autouse fixture stubs the module's
REAL_FIND_INTERPRETER = antigravity.find_interpreter
INBOX_SKILL = 'skills/sinter-inbox/SKILL.md'  # j58 T9: ships in every Antigravity install, from the harness folder
CLAUDE_COPY = 'skills/sessions/ag-command.json'  # j215 T7: the Claude install writes and records it
CORE_SOURCE = 'skills/sessions/skill/outside_hook_core.py'  # the board hook's core (j361)
PATHS_SOURCE = 'skills/sessions/skill/outside_hook_paths.py'  # its look at links
BUDGET_SOURCE = 'skills/sessions/skill/pi/pi_budget_start.py'  # j550 T11: the start line's spawn, beside the hook
# G10, Codex's plain-read test, the lexer, the POSIX parse (j524): guard.py loads each from beside it
GUARD_PARTS = ('guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py', 'guard_requests.py', 'guard_lexer.py',
               'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py')
_hook_spec = importlib.util.spec_from_file_location('ag_hook', ROOT / 'harness' / 'antigravity' / 'ag_hook.py')
ag_hook = importlib.util.module_from_spec(_hook_spec)
_hook_spec.loader.exec_module(ag_hook)


@pytest.fixture(autouse=True)
def machine_tools(monkeypatch):
    """No PATH lookups: a fixed interpreter; agy never run by an install here (a machine with agy stays hermetic)."""
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: INTERPRETER)
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])


def harness_files(world):
    """The repo's guard, board hook, its core and hooks template: a World has none, and an Antigravity install ships
    each."""
    plain_temp(world)
    for name in ('guard.py', 'guard_windows.py', *GUARD_PARTS, 'ag_hook.py', 'hooks.json', INBOX_SKILL):
        world.sinter_file(f'harness/antigravity/{name}', (ROOT / 'harness' / 'antigravity' / name).read_bytes())
    for source in (CORE_SOURCE, PATHS_SOURCE, BUDGET_SOURCE):
        world.sinter_file(source, (ROOT / source).read_bytes())


def gemini(world):
    return world.home / '.gemini'


def plugin(world):
    return gemini(world) / 'config' / 'plugins' / 'sinter'


def skills_list(world, **extra):
    """A skills-only list: skill `s`, rule `one`; `extra` adds keys (harness, vscode_extensions)."""
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one'], **extra})


def plain_temp(world):
    """The command prefix holds the Claude config path unquoted, and a path a pasted PowerShell line breaks on (a space)
    refuses the whole plugin install (spec D1 m4): a test needing it to pass skips on such a temp path (review M4)."""
    character = antigravity.unsafe_character(world.claude.as_posix())
    if character is not None:
        pytest.skip(f'the temp path {world.claude.as_posix()} holds {character!r}: the command prefix refuses it')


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
    record_file(world.claude / 'sinter')
    record_file(gemini(world) / 'sinter')
    assert config.select_harness('antigravity', world.env) == config.HarnessChoice(config.ANTIGRAVITY, True)


def test_select_one_record_picks_it(tmp_path):
    world = World(tmp_path)
    record_file(gemini(world) / 'sinter')
    assert config.select_harness(None, world.env) == config.HarnessChoice(config.ANTIGRAVITY, True)


def test_select_both_records_claude_with_note(tmp_path):
    world = World(tmp_path)
    record_file(world.claude / 'sinter')
    record_file(gemini(world) / 'sinter')
    choice = config.select_harness(None, world.env)
    assert (choice.name, choice.fixed) == (config.CLAUDE, True) and '--harness antigravity' in choice.note


def test_select_no_record_list_key_decides(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    assert out.splitlines()[0].count('.gemini/config/plugins/sinter') == 1


def test_bare_install_with_only_an_antigravity_record_goes_there(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--harness', 'antigravity', '--apply', now=NOW)[0] == 0
    for more in ((), ('--apply',)):
        code, out = world.run('install', '--machine', 'home', *more, now=NOW)
        assert code == 0 and 'Main tool: Antigravity.' in out and not (world.claude / 'sinter').exists(), out
    code, out = world.run('install', '--machine', 'home', '--harness', 'claude')
    assert code == 1 and 'but this install is for claude' in out, out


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
    assert code == 1 and 'must be "claude", "antigravity", "codex" or "pi"' in out


def test_antigravity_record_and_data_dir(tmp_path):
    world = World(tmp_path)
    data = ag(world) / 'sinter'
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    record = json.loads((data / 'installed.json').read_text(encoding='utf-8'))
    assert record['harness'] == 'antigravity' and record['machine'] == 'home'
    assert not (world.claude / 'sinter').exists()
    assert (data / 'backup').is_dir() and f'Backup: {(data / "backup").as_posix()}/' in out


def test_claude_record_has_no_harness_key(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert 'harness' not in json.loads((world.claude / 'sinter' / 'installed.json').read_text(encoding='utf-8'))


def test_machine_file_copied_to_gemini_data(tmp_path):
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    harness_files(world)
    own = tmp_path / 'mine.json'
    own.write_text(json.dumps({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}), encoding='utf-8')
    code, out = world.run('install', '--machine-file', str(own), '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0, out
    assert (gemini(world) / 'sinter' / 'machine.json').read_bytes() == own.read_bytes()
    assert not (world.claude / 'sinter').exists()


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
    assert not (gemini(world) / 'sinter' / 'installed.json').exists() and not any(target.iterdir())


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
    assert not (gemini(world) / 'sinter' / 'installed.json').exists() and not any(target.iterdir())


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
    code, out = world.run('install', '--harness', 'antigravity', '--apply', now=NOW)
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
        record_file(gemini(world) / 'sinter', {'machine': 'home', 'harness': 'antigravity'})
    code, out = world.run(*argv, now=NOW)
    assert code == 1 and 'does not work for Antigravity yet' in out, out
    assert not (world.claude / 'sinter').exists() and not plugin(world).exists()


def stopped_rollback(world, monkeypatch):
    folder = gemini(world) / 'sinter' / 'backup' / '20261110_090000'
    folder.mkdir(parents=True)
    (folder / 'apply.json').write_text(json.dumps({'rollback': {}}), encoding='utf-8')


def unproven(world, monkeypatch):
    monkeypatch.setattr(proven, 'gate', lambda sinter, canary: (['UNPROVEN'], False))


def renamed_list(world, monkeypatch):
    (world.sinter / 'machines' / 'home.json').rename(world.sinter / 'machines' / 'windows.json')


def uncommitted(world, monkeypatch):
    monkeypatch.setattr(pack, 'install_dirty', lambda sinter: ['rules/one.md'])


def in_a_worktree(world, monkeypatch):
    monkeypatch.setattr(config, 'worktree_of', lambda sinter: world.sinter.parent / 'Main')


@pytest.mark.parametrize('causes, flags, code, expected', [
    ([stopped_rollback], ['--apply'], 1, ['A rollback stopped part way (']),
    ([stopped_rollback], [], 1, ['A rollback stopped part way (']),
    ([unproven], ['--apply'], 1, ["UNPROVEN Install it anyway only on the user's yes: --apply --unproven."]),
    ([renamed_list], ['--apply'], 1, ['Machine list "home" is now "windows", which holds no projects folder']),
    ([uncommitted], ['--apply'], 1, ['Shipped files have uncommitted changes']),
    ([in_a_worktree], ['--apply'], 1, ['Sinter {sinter} is a git worktree of {main}: install --apply runs only']),
    ([], ['--apply', '--skip-editor-extensions'], 1, ['--skip-editor-extensions requires a full Claude Code']),
    ([], ['--apply', '--main', 'codex'], 1, ['Codex cannot be the main tool yet']),
    ([in_a_worktree, unproven, uncommitted], [], 0,
     ['Sinter {sinter} is a git worktree of {main}: this plan is for reading', 'UNPROVEN',
      'Uncommitted shipped files: rules/one.md. --apply refuses']),
])
def test_antigravity_install_keeps_every_gate(tmp_path, monkeypatch, causes, flags, code, expected):
    """Fault: a gate Claude Code's install has is lost, or comes after the first write, in Antigravity's own."""
    world = World(tmp_path)
    ag(world)
    for cause in causes:
        cause(world, monkeypatch)
    before = {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    ended, out = world.run('install', '--machine', 'home', '--harness', 'antigravity', *flags, now=NOW)
    said = out.splitlines()
    places = {'sinter': world.sinter.as_posix(), 'main': (world.sinter.parent / 'Main').as_posix()}
    assert ended == code and len(said) >= len(expected), out
    for line, start in zip(said, expected):
        assert line.startswith(start.format(**places)), out
    assert {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()} == before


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
    return config.load(world.sinter, world.env, 'home', harness=config.HarnessChoice(config.ANTIGRAVITY, True))


def installed(world, rel):
    return (plugin(world) / rel).read_bytes()


def test_antigravity_plan_exact_file_set(tmp_path):
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/a.py', 'A')
    world.sinter_file('third-party/pk/t/SKILL.md', 'T')
    world.sinter_file('third-party/pk/t/b.txt', 'B')
    for planted in ('sinterlib/x.py', 'hooks/h.py', 'agents/a.md'):  # a Claude install ships each: not this one
        world.sinter_file(planted, 'P')
    ag(world, third_party=['pk'])  # Antigravity only: no inbox skill (j391)
    wants = config.desired(ag_context(world))
    assert set(wants) == {'skills/s/SKILL.md', 'skills/s/a.py', 'skills/t/SKILL.md', 'skills/t/b.txt',
                          'scripts/guard.py', 'scripts/guard_windows.py', 'scripts/guard_names.py',
                          'scripts/guard_claudefiles.py', 'scripts/guard_toolfiles.py',
                          'scripts/guard_requests.py', 'scripts/guard_lexer.py',
                          'scripts/guard_reader.py', 'scripts/guard_shell.py', 'scripts/guard_git_tree.py',
                          'scripts/guard_git_refs.py', 'scripts/guard_git.py',
                          'scripts/ag_hook.py', 'scripts/outside_hook_core.py', 'scripts/outside_hook_paths.py',
                          'scripts/pi_budget_start.py',
                          'scripts/ag-command.json', 'hooks.json',
                          'rules/AGENTS.md', 'plugin.json'}
    assert list(wants)[-1] == 'plugin.json'
    assert not any(rel.startswith(('sinter/', 'hooks/', 'agents/')) or rel == 'CLAUDE.md' for rel in wants)


def test_plugin_json_fields(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    data = json.loads(installed(world, 'plugin.json'))
    assert list(data) == ['name', 'displayName', 'description', 'version']
    assert (data['name'], data['displayName'], data['version']) == ('sinter', 'Sinter', '0.0.0-unknown')
    assert data['description'] == antigravity.PLUGIN_DESCRIPTION
    assert antigravity.plugin_version('a' * 40) == '0.0.0-gaaaaaaa'
    assert antigravity.plugin_version('0123456789 2026-11-10') == '0.0.0-g0123456'  # never a leading-zero number
    assert antigravity.plugin_version('ABC 2026-11-10') == '0.0.0-unknown'


def test_hooks_json_shape(tmp_path):
    world = World(tmp_path)
    ag(world)
    guard = f'{plugin(world).as_posix()}/scripts/guard.py'  # ag() skipped a temp path with a space: no quote
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    board = f'{INTERPRETER} -I {plugin(world).as_posix()}/scripts/ag_hook.py'  # j431: isolated, no cwd or env path

    def run(event):
        return {'type': 'command', 'command': f'{board} {event}', 'timeout': 5}

    assert json.loads(installed(world, 'hooks.json')) == {
        'sinter-guard': {'enabled': True, 'PreToolUse': [
            {'matcher': antigravity.board_matcher(('run_command', *guard_file_tools())), 'hooks': [
                {'type': 'command', 'command': f'{INTERPRETER} -I {guard}', 'timeout': 5}]}]},  # no space: no quote
        'sinter-board': {'enabled': True, 'PreInvocation': [run('PreInvocation')], 'Stop': [run('Stop')],
                       'PreToolUse': [{'matcher': '^(' + '|'.join(ag_hook.WRITE_TOOLS) + ')$',
                                       'hooks': [run('PreToolUse')]}]}}  # no SessionStart (spec D1 m6)
    assert installed(world, 'hooks.json').endswith(b'}\n') and b'\r' not in installed(world, 'hooks.json')
    assert installed(world, 'scripts/guard.py') == (ROOT / 'harness' / 'antigravity' / 'guard.py').read_bytes()
    assert installed(world, 'scripts/ag_hook.py') == (ROOT / 'harness' / 'antigravity' / 'ag_hook.py').read_bytes()


def guard_file_tools():
    """guard.py's FILE_TOOLS, by its text: a tool the matcher leaves out is never judged."""
    source = (ROOT / 'harness' / 'antigravity' / 'guard.py').read_text(encoding='utf-8')
    tools = next(ast.literal_eval(node.value) for node in ast.parse(source).body
                 if isinstance(node, ast.Assign) and node.targets[0].id == 'FILE_TOOLS')
    assert set(ag_hook.WRITE_TOOLS) < set(tools)
    return tools


def test_board_matcher_takes_every_write_tool():
    matcher = re.compile(antigravity.board_matcher(ag_hook.WRITE_TOOLS))
    for tool in ag_hook.WRITE_TOOLS:
        assert matcher.search(tool), tool
    for other in ('run_command', 'view_file', 'write_file_x', 'x_write_file', ''):
        assert not matcher.search(other), other
    assert {'replace_file_content', 'multi_replace_file_content'} <= set(ag_hook.WRITE_TOOLS)  # ruling B6-M2


@pytest.mark.parametrize('interpreter, guard, command', [
    ('C:/Py/python.exe', 'C:/Users/robin/.gemini/config/plugins/sinter/scripts/guard.py',
     'C:/Py/python.exe C:/Users/robin/.gemini/config/plugins/sinter/scripts/guard.py'),
    ('C:/Program Files/Py/python.exe', 'C:/Users/robin/g.py', '"C:/Program Files/Py/python.exe" C:/Users/robin/g.py'),
    ('C:/Py/python.exe', 'C:/Users/Robin Lee/g.py', 'C:/Py/python.exe "C:/Users/Robin Lee/g.py"'),
    ('C:/P P/python.exe', 'C:/Some Dir/g.py', '"C:/P P/python.exe" "C:/Some Dir/g.py"')])
def test_hook_command_quotes_only_a_path_with_whitespace(interpreter, guard, command):
    assert antigravity.hook_command(interpreter, guard) == command


def test_an_isolated_hook_command_puts_dash_i_after_the_interpreter():
    # j431: the two hooks run `python -I` (no script folder, cwd, PYTHON* env or user site on sys.path); sessions.py
    # lines stay plain (they import their sibling modules from the script's folder).
    assert antigravity.hook_command('C:/P P/python.exe', 'C:/g.py', isolated=True) == '"C:/P P/python.exe" -I C:/g.py'
    assert antigravity.hook_command('C:/Py/python.exe', 'C:/g.py') == 'C:/Py/python.exe C:/g.py'


BREAKERS = [' ', '"', "'", '$', '&', ';', '(', ')', '`', '@', '{', '}', '%', ',', '|', '<', '>', '^', '!', '[']


def prefix_refusals(out):
    return [line for line in out.splitlines() if line.startswith('The Antigravity command prefix ')]


def shown(character):
    return 'a space' if character == ' ' else f'`{character}`'


@pytest.mark.parametrize('character', [' ', '"'])  # each other one: test_claude_copy_never_of_a_breaking_prefix
def test_prefix_with_a_breaking_character_refused(tmp_path, monkeypatch, character):
    # m4, review M3: the prefix is pasted unquoted into PowerShell and cmd lines; a character either breaks on refuses
    world = World(tmp_path)
    ag(world)
    claude_installed(world)  # j391: the prefix serves board commands, which run the Claude install's sessions.py
    monkeypatch.setattr(antigravity, '_platform', lambda: 'darwin')  # this check, not Windows' spaced-hook one
    interpreter = f'C:/Py{character}3/python.exe'
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: interpreter)
    for apply in ((), ('--apply',)):
        code, out = plugin_install(world, *apply)
        refusals = prefix_refusals(out)
        assert code == 1 and len(refusals) == 1, out  # one line
        assert f'{interpreter} {world.claude.as_posix()}/skills/sessions/sessions.py' in refusals[0], out
        assert shown(character) in refusals[0] and 'command guard' in refusals[0], out  # review M4: the guard waits too
        assert refusals[0].endswith('Nothing was written.'), out
    assert not plugin(world).exists() and not (gemini(world) / 'sinter').exists()
    assert not (world.claude / CLAUDE_COPY).exists()


def test_claude_config_path_with_a_space_refused(tmp_path):
    world = World(tmp_path)  # review M6: the Claude side of the prefix, not only the interpreter
    ag(world)
    spaced = tmp_path / 'my claude'
    world.env['CLAUDE_CONFIG_DIR'] = str(spaced)
    record_file(spaced / 'sinter', {'machine': 'box'})  # j391: checked only beside a Claude install
    for apply in ((), ('--apply',)):
        code, out = plugin_install(world, *apply)
        refusals = prefix_refusals(out)
        assert code == 1 and len(refusals) == 1 and 'a space' in refusals[0], out
        assert f'{INTERPRETER} {spaced.as_posix()}/skills/sessions/sessions.py' in refusals[0], out
    assert not plugin(world).exists()


def test_prefix_takes_a_short_name_and_any_letter(tmp_path, monkeypatch):
    world = World(tmp_path)  # an 8.3 name avoids a space; a home may hold letters past ASCII
    ag(world)
    claude_list(world)
    interpreter = 'C:/PROGRA~1/Pythön/python.exe'
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: interpreter)
    assert plugin_install(world, '--apply')[0] == 0
    code, out = claude_install(world, '--apply')
    assert code == 0 and json.loads(world.live_bytes(CLAUDE_COPY))['prefix'].startswith(f'{interpreter} '), out
    assert antigravity.unsafe_character('~/x/python3') == '~'  # home shorthand: a native program never expands it
    assert antigravity.unsafe_character('C:/PROGRA~1/x') is None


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
    (world.sinter / 'harness' / 'antigravity' / 'guard.py').unlink()
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'harness/antigravity/guard.py is missing' in out and 'Nothing was written.' in out, out


def test_missing_core_source_refuses_nothing_written(tmp_path):
    # j361: the board hook's core ships beside it; a Sinter checkout without it refuses before anything is written
    world = World(tmp_path)
    ag(world)
    (world.sinter / CORE_SOURCE).unlink()
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and f'{CORE_SOURCE} is missing' in out and 'Nothing was written.' in out, out


def test_bad_hooks_template_refuses_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.sinter_file('harness/antigravity/hooks.json', '{')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'is not valid JSON' in out and 'Nothing was written.' in out, out


def test_rules_agents_md_is_rewritten_concatenation(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.sinter_file('rules/one.md', 'A\r\n')
    world.sinter_file('rules/two.md', 'see ~/.claude/sinter/x\n')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one', 'two'], 'harness': 'antigravity'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert installed(world, 'rules/AGENTS.md') == f'A\nsee {world.home.as_posix()}/.gemini/sinter/x\n'.encode('utf-8')


CLAUDE_TOOL_RULES = ('# Kept\n\nKeep this.\n\nRun `sessions.py\nbusy` first.\n\n- one\n- Edit `~/.claude/settings.json`\n'
                     '  then go on.\n- two\n\n# Gone\n\nOnly `sessions.py raise` here.\n\n# Last\n\nEnd.\n')


def test_antigravity_only_rules_drop_every_block_naming_a_claude_tool(tmp_path):
    # j391: sessions.py and ~/.claude/settings.json are Claude's: an Antigravity-only machine has neither; a block (as
    # the bridge splits them, a hard wrap included) goes whole, and a heading left with nothing under it goes too
    world = World(tmp_path)
    ag(world)
    world.sinter_file('rules/one.md', CLAUDE_TOOL_RULES)
    assert antigravity._rules(ag_context(world)) == b'# Kept\n\nKeep this.\n\n- one\n- two\n\n# Last\n\nEnd.\n'
    claude_installed(world)  # beside a Claude install the rules keep every line
    assert antigravity._rules(ag_context(world)) == CLAUDE_TOOL_RULES.encode('utf-8')


def test_claude_skill_dir_becomes_the_skills_plugin_folder(tmp_path):
    # j391: Antigravity does not substitute ${CLAUDE_SKILL_DIR}: the install writes the skill's own folder, absolute
    # (`~` never expands inside the quotes these lines use)
    world = World(tmp_path)
    ag(world)
    world.sinter_file('skills/s/skill/SKILL.md', 'Run `python "${CLAUDE_SKILL_DIR}/s.py"`.\n')
    world.sinter_file('skills/s/skill/more/step.md', 'See ${CLAUDE_SKILL_DIR}/more/x.md\n')
    world.sinter_file('skills/s/skill/s.py', 'print("${CLAUDE_SKILL_DIR}")\n')  # not skill text: as it is
    wants = config.desired(ag_context(world))
    folder = f'{plugin(world).as_posix()}/skills/s'
    assert wants['skills/s/SKILL.md'].data == f'Run `python "{folder}/s.py"`.\n'.encode('utf-8')
    assert wants['skills/s/more/step.md'].data == f'See {folder}/more/x.md\n'.encode('utf-8')
    assert wants['skills/s/s.py'].data == b'print("${CLAUDE_SKILL_DIR}")\n'


def test_a_snapshot_from_before_the_profile_renders_the_generic_profile_first(tmp_path):
    # j93 gap: the snapshot (gemini/sinter/machine.json) predates the profile rule: rules name agents, no "profile" key.
    world = World(tmp_path)
    harness_files(world)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('rules/agents.md', '# Agents\n\nA.\n')
    snapshot = gemini(world) / 'sinter' / 'machine.json'
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text(json.dumps({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['agents'], 'harness': 'antigravity'}),
                        encoding='utf-8')
    code, out = world.run('install', '--machine', 'local', '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0 and 'names no profile rule' in out, out
    text = ' '.join(installed(world, 'rules/AGENTS.md').decode('utf-8').split())
    assert text.startswith('# Profile ') and '# Agents' in text and text.index('# Profile') < text.index('# Agents'), text
    assert 'Unknown whether the user reviews code' in text
    assert 'Languages: those the project already uses; ask before a new one.' in text
    assert 'The user reads code' not in text and 'does not write or review code' not in text


def test_every_rewrite_target_is_an_antigravity_path():
    for old, new in antigravity.ANTIGRAVITY_REWRITES:
        assert not antigravity.CLAUDE_PATH_LEFTOVER.search(new) and '.claude' not in new and 'CLAUDE' not in new, new
        assert new == '(' or '.gemini/' in new, new


@pytest.mark.parametrize('old,new', antigravity.ANTIGRAVITY_REWRITES)
def test_each_rewrite_form(tmp_path, old, new):
    world = World(tmp_path)
    ag(world)
    world.sinter_file('skills/s/skill/SKILL.md', f'x {old}y\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    absolute = new.replace('~/.gemini/', f'{world.home.as_posix()}/.gemini/')  # j391: `~` in quotes stays `~`
    assert installed(world, 'skills/s/SKILL.md') == f'x {absolute}y\n'.encode()
    assert antigravity.leftover_lines(installed(world, 'skills/s/SKILL.md')) == []


def test_every_rewrite_form_on_one_line_installs_clean(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.sinter_file('skills/s/skill/SKILL.md', ' '.join(f'{old}x' for old, _ in antigravity.ANTIGRAVITY_REWRITES) + '\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    data = installed(world, 'skills/s/SKILL.md')
    assert antigravity.leftover_lines(data) == [] and b'.claude' not in data and b'CLAUDE_CONFIG_DIR' not in data


def test_planted_leftover_refused_with_file_and_line(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.sinter_file('skills/s/skill/SKILL.md', 'a\nb\n`~/.claude/projects/`\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    world.sinter_file('skills/s/skill/SKILL.md', 'a\nb\n<claude>/settings.json\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'skills/s/skill/SKILL.md line 3 still points at a Claude path (<claude>/)' in out, out
    world.sinter_file('skills/s/skill/SKILL.md', 'a\nb\n{claude}/settings.json\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'skills/s/skill/SKILL.md line 3 still points at a Claude path ({claude}/)' in out, out


def test_third_party_copy_untouched(tmp_path):
    world = World(tmp_path)
    world.sinter_file('third-party/pk/t/SKILL.md', 'T ~/.claude/skills/x {claude}/y\n')
    ag(world, third_party=['pk'])
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert installed(world, 'skills/t/SKILL.md') == b'T ~/.claude/skills/x {claude}/y\n'


def test_rewrite_never_called_for_claude(tmp_path, monkeypatch):
    def refuse(data):
        raise AssertionError('rewrite called for a Claude install')
    monkeypatch.setattr(antigravity, 'rewrite_for_antigravity', refuse)
    world = World(tmp_path)
    skills_list(world)
    world.sinter_file('skills/s/skill/SKILL.md', 'S ~/.claude/skills/x\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert world.live_bytes('skills/s/SKILL.md') == b'S ~/.claude/skills/x\n'


def test_rules_over_23000_refused(tmp_path):
    world = World(tmp_path)
    ag(world)
    world.sinter_file('rules/one.md', b'x' * 23001)
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and '23,001 bytes, 1 over the 23,000-byte limit' in out, out
    listed = f'--machine {tool_list.default_name(config.ANTIGRAVITY)}'
    assert listed in out, out  # the list built for it (j184), for this system (j391)
    world.sinter_file('rules/one.md', b'x' * 23000)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out


def test_second_run_writes_nothing(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    code, out = world.run('install', '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0 and 'Nothing to write' in out, out
    claude_list(world)  # j215 T7: beside a Claude install holding the prefix copy, each second run still writes nothing
    assert claude_install(world, '--apply')[0] == 0 and (world.claude / CLAUDE_COPY).is_file()
    code, out = plugin_install(world, '--apply')  # j391: the Claude install now there, the inbox skill arrives
    assert code == 0 and 'Written: 1 add' in out, out
    for run in (plugin_install, claude_install):
        code, out = run(world, '--apply')
        assert code == 0 and 'Nothing to write' in out, out


def test_removed_skill_removed_through_record(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one'], 'harness': 'antigravity'})
    code, out = world.run('install')
    assert code == 0 and 'remove   skills/s/SKILL.md' in out, out
    assert world.run('install', '--harness', 'antigravity', '--apply', now=NOW)[0] == 0
    assert not (plugin(world) / 'skills' / 's' / 'SKILL.md').exists()


def test_edited_plugin_file_blocks(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    (plugin(world) / 'rules' / 'AGENTS.md').write_bytes(b'mine\n')
    code, out = world.run('install', '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 1 and 'edited here' in out, out
    assert "install --apply --discard <id> --harness antigravity takes Sinter's" in out, out
    code, out = world.run('install')
    assert '--discard rules/AGENTS.md' in out and "--harness antigravity takes Sinter's version" in out, out


def rewritten_install(world, extra_files=()):
    """A named repo list for Antigravity, skill `s` whose SKILL.md the install rewrites; applied."""
    ag(world)
    world.sinter_file('skills/s/skill/SKILL.md', 'S ~/.claude/skills/x\n')
    for name in extra_files:
        world.sinter_file(f'skills/s/skill/{name}', 'A\n')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out


def test_adopt_of_a_rewritten_file_refuses(tmp_path):
    world = World(tmp_path)
    rewritten_install(world)
    (plugin(world) / 'skills' / 's' / 'SKILL.md').write_bytes(b'S ~/.gemini/config/plugins/sinter/skills/x edit\n')
    code, out = world.run('adopt', 'skills/s/SKILL.md', '--harness', 'antigravity')
    assert code == 1 and 'skills/s/SKILL.md is rewritten for Antigravity' in out, out
    assert 'skills/s/skill/SKILL.md' in out and '--discard skills/s/SKILL.md --harness antigravity' in out
    assert (world.sinter / 'skills/s/skill/SKILL.md').read_bytes() == b'S ~/.claude/skills/x\n'


def test_adopt_of_a_skill_folder_with_a_rewritten_file_refuses(tmp_path):
    world = World(tmp_path)
    rewritten_install(world, ['A.py'])  # sorts before SKILL.md on every OS: the check runs before any write
    (plugin(world) / 'skills' / 's' / 'A.py').write_bytes(b'B\n')
    (plugin(world) / 'skills' / 's' / 'SKILL.md').write_bytes(b'S edit\n')
    code, out = world.run('adopt', 'skills/s', '--harness', 'antigravity')
    assert code == 1 and 'skills/s/SKILL.md is rewritten for Antigravity' in out, out
    assert '--discard skills/s/SKILL.md' in out and '--discard skills/s ' not in out
    assert (world.sinter / 'skills/s/skill/A.py').read_bytes() == b'A\n'
    assert (world.sinter / 'skills/s/skill/SKILL.md').read_bytes() == b'S ~/.claude/skills/x\n'


@pytest.mark.parametrize('text', ['see ~/.gemini/config/plugins/sinter/skills/x\n', 'data ~/.gemini/sinter/y\n',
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
    assert not (world.sinter / 'skills/s/skill/new.py').exists()
    assert (world.sinter / 'skills/s/skill/b.py').read_bytes() == b'A\n'


NATIVE_SCRIPT = b'"""Data: ~/.gemini/sinter/x."""\nA = 1\n'


def native_gemini_install(world):
    """Skill `s` whose non-.md script holds a `.gemini` path in Sinter's own source (docstring), installed unrewritten."""
    ag(world)
    world.sinter_file('skills/s/skill/g.py', NATIVE_SCRIPT.decode())
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert (plugin(world) / 'skills' / 's' / 'g.py').read_bytes() == NATIVE_SCRIPT


def test_adopt_of_an_edit_of_a_script_holding_gemini_natively_adopts(tmp_path):
    world = World(tmp_path)
    native_gemini_install(world)
    edited = NATIVE_SCRIPT.replace(b'A = 1', b'A = 2')
    (plugin(world) / 'skills' / 's' / 'g.py').write_bytes(edited)
    code, out = world.run('adopt', 'skills/s/g.py', '--harness', 'antigravity')
    assert code == 0 and 'Adopted into Sinter: skills/s/g.py' in out, out
    assert (world.sinter / 'skills/s/skill/g.py').read_bytes() == edited


def test_adopt_of_an_edit_adding_a_mark_the_source_lacks_refuses(tmp_path):
    world = World(tmp_path)
    native_gemini_install(world)  # source holds ~/.gemini/sinter/ but not the plugin folder
    (plugin(world) / 'skills' / 's' / 'g.py').write_bytes(
        NATIVE_SCRIPT.replace(b'A = 1', b'A = "~/.gemini/config/plugins/sinter/skills/x"'))
    code, out = world.run('adopt', 'skills/s/g.py', '--harness', 'antigravity')
    assert code == 1 and 'skills/s/g.py holds an Antigravity path (.gemini/config/plugins/sinter)' in out, out
    assert (world.sinter / 'skills/s/skill/g.py').read_bytes() == NATIVE_SCRIPT


def test_adopt_of_a_plain_edit_still_adopts_under_antigravity(tmp_path):
    world = World(tmp_path)
    rewritten_install(world, ['b.py'])
    (plugin(world) / 'skills' / 's' / 'b.py').write_bytes(b'B\n')
    code, out = world.run('adopt', 'skills/s/b.py', '--harness', 'antigravity')
    assert code == 0 and 'Adopted into Sinter: skills/s/b.py' in out, out
    assert (world.sinter / 'skills/s/skill/b.py').read_bytes() == b'B\n'


def test_adopt_of_a_setting_refuses_under_antigravity(tmp_path):
    world = World(tmp_path)
    rewritten_install(world)
    code, out = world.run('adopt', 'settings:env.A', '--harness', 'antigravity')
    assert code == 1 and 'does not work for Antigravity yet' in out, out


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
    world.sinter_file('skills/s/skill/SKILL.md', 'S2')
    code, out = world.run('install', '--apply', '--harness', 'antigravity', now=NOW)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out


# doctor / status / example list / INSTALL.md (T5)

def test_status_antigravity_header(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    code, out = world.run('status', '--harness', 'antigravity')
    lines = out.splitlines()
    assert code == 0 and lines[0] == f'Harness: antigravity ({plugin(world).as_posix()}), plugin sinter unknown', out
    assert lines[1:] == ['This machine matches Sinter.', 'Main tool: Antigravity.']


def test_status_selected_by_record(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert not (world.claude / 'sinter' / 'installed.json').exists()  # the Antigravity record alone selects
    code, out = world.run('status')
    assert code == 0 and out.startswith('Harness: antigravity ('), out
    assert 'plugin sinter unknown' in out.splitlines()[0]


def test_status_claude_has_no_harness_line(tmp_path):
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert 'Harness:' not in world.run('status')[1]


def test_status_header_names_a_recorded_commit(tmp_path):
    from sinterlib.plan import Record
    from sinterlib.status import header
    world = World(tmp_path)
    ag(world)
    context = ag_context(world)
    record = Record(machine='home', commit='0123456789abcdef0123456789abcdef01234567', harness='antigravity')
    assert header(context, record)[0] == f'Harness: antigravity ({plugin(world).as_posix()}), plugin sinter 0123456'


SKILL_LOAD_LIMIT_BYTES = 24000


def test_existing_new_project_skill_fits_after_path_expansion(tmp_path):
    """Older custom plugin lists may include new-project even though neither example recommends it."""
    world = World(tmp_path)
    plain_temp(world)
    example = ROOT / 'harness' / 'antigravity' / 'machine-windows.json'
    machine = json.loads(example.read_text(encoding='utf-8'))
    machine['skills'].append('new-project')
    own = tmp_path / 'custom.json'
    own.write_text(json.dumps(machine), encoding='utf-8')
    context = config.load(ROOT, world.env, 'local', machine_file=own,
                          harness=config.HarnessChoice(config.ANTIGRAVITY, False))
    wants = config.desired(context)
    entry = wants['skills/new-project/SKILL.md'].data
    assert len(entry) <= SKILL_LOAD_LIMIT_BYTES, len(entry)
    assert b'${CLAUDE_SKILL_DIR}' not in entry
    assert b'/templates/' in entry and 'skills/new-project/templates/AGENTS.md' in wants


LISTS = [f'machine-{system}.json' for system in ('example', 'linux', 'macos', 'windows')]


@pytest.mark.parametrize('name', LISTS)
def test_example_list_plans_clean_against_the_real_repo(tmp_path, name):
    world = World(tmp_path)
    plain_temp(world)
    example = ROOT / 'harness' / 'antigravity' / name
    context = config.load(ROOT, world.env, 'local', machine_file=example,
                          harness=config.HarnessChoice(config.ANTIGRAVITY, False))
    wants = config.desired(context)  # a leftover Claude path or a rules file over the cap refuses here
    assert len(wants['rules/AGENTS.md'].data) <= antigravity.RULES_LIMIT_BYTES
    assert not any(rel.startswith(('skills/sessions/', 'skills/token-audit/')) for rel in wants)
    assert 'skills/testing/SKILL.md' in wants and 'scripts/guard.py' in wants
    over = {rel: len(want.data) for rel, want in wants.items()
            if rel.endswith('/SKILL.md') and len(want.data) > SKILL_LOAD_LIMIT_BYTES}
    assert not over, over  # j215 live: Antigravity loads only the first 24,000 bytes of a SKILL.md
    rules = wants['rules/AGENTS.md'].data  # j391: no Claude install in this world
    assert b'sessions.py' not in rules and b'~/.claude/settings.json' not in rules
    assert b'~/.gemini' not in rules  # review M4: PowerShell 5.1 hands python a bare `~` as it is
    assert not [rel for rel, want in wants.items() if b'${CLAUDE_SKILL_DIR}' in want.data]
    assert not [rel for rel, want in wants.items()  # j391 part 2: `~` in quotes never expands
                if rel.startswith('skills/') and rel.endswith('.md') and b'~/.gemini' in want.data]


@pytest.mark.parametrize('name', LISTS)
def test_example_list_names_only_what_antigravity_can_use(name):
    data = json.loads((ROOT / 'harness' / 'antigravity' / name).read_text(encoding='utf-8'))
    assert data['harness'] == 'antigravity'
    assert all((ROOT / 'skills' / name / 'skill' / 'SKILL.md').is_file() for name in data['skills']), data['skills']
    assert all((ROOT / 'third-party' / name).is_dir() for name in data['third_party']), data['third_party']
    files = [name for name in data['rules'] if name != config.PROFILE_RULE]  # A-F9: the profile is rendered
    assert all((ROOT / 'rules' / f'{name}.md').is_file() for name in files), data['rules']
    assert not {'sessions', 'token-audit'} & set(data['skills'])  # spec D6: Claude-only skills
    assert 'new-project' not in data['skills']  # j391: its steps set up sessions and a project's .claude/ layout
    assert 'redesign-page' not in data['skills']  # review A-F11: one project's Dash GUI skill
    assert not {'compacting', 'compact-instructions', 'sandbox', 'agents'} & set(data['rules'])


def test_install_md_antigravity_section():
    text = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
    section = text.split('## Google Antigravity', 1)[1].split('\n## ', 1)[0]
    for needed in ('--harness antigravity', 'machine-windows.json', '~/.gemini/sinter',
                   'PYTHON_BASIC_REPL',
                   'guard-log', 'guard-stdin.jsonl'):
        assert needed in section, needed
    commands = [line for line in section.splitlines() if re.search(r'(sinter\.py"?|`) ?(install|status)\b', line)]
    assert len(commands) >= 4, commands  # plan, apply, status, the snapshot's re-run
    for line in commands:  # a bare command picks Claude where both installs are recorded (final review M1)
        assert '--harness antigravity' in line, line
    assert text.index('## Google Antigravity') < text.index('## Coder workspaces')
    assert 'C:/Users' not in text and '/Users/' not in text
    assert chr(0x2014) not in section


# --- j56 fix pass: printed commands carry --harness antigravity; Claude-only folders; links; Claude beside a plugin

CLAUDE_EDITED_HINT = ('edited here, not in Sinter (1):  [keep it: sinter.py adopt <id>; drop it: sinter.py install --apply '
                      '--discard <id>]')


def test_write_it_repeats_the_harness_flag(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home', '--harness', 'antigravity')
    assert code == 0 and 'Write it: sinter.py install --machine home --harness antigravity --apply' in out, out


def test_write_it_names_the_harness_a_list_chose(tmp_path):
    world = World(tmp_path)
    ag(world)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'Write it: sinter.py install --machine home --harness antigravity --apply' in out, out


def test_write_it_names_the_harness_the_record_chose(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.sinter_file('skills/s/skill/SKILL.md', 'S2')
    code, out = world.run('install')
    assert code == 0 and 'Write it: sinter.py install --machine home --harness antigravity --apply' in out, out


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
    assert (code, out) == (0, 'Sinter is not installed here: sinter.py install --harness antigravity.\n')


def test_status_hints_carry_the_harness_flag(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    (plugin(world) / 'rules' / 'AGENTS.md').write_bytes(b'mine\n')
    (plugin(world) / 'skills' / 'new').mkdir()
    (plugin(world) / 'skills' / 'new' / 'SKILL.md').write_bytes(b'N')
    code, out = world.run('status')
    assert code == 0, out
    assert ('edited here, not in Sinter (1):  [keep it: sinter.py adopt <id> --harness antigravity; drop it: sinter.py '
            'install --apply --discard <id> --harness antigravity]') in out, out
    assert ('here but unknown to Sinter (1):  [sinter.py adopt <path> --harness antigravity, or sinter.py keep-local '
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
    assert code == 1 and "install --apply --discard <id> --harness antigravity takes Sinter's" in out, out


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
    assert code == 0 and rel not in out and out.splitlines()[1:-1] == ['This machine matches Sinter.'], out
    code, out = world.run('adopt', rel)
    assert code == 1 and 'Claude-only' in out and 'Nothing was written' in out, out
    assert not (world.sinter / rel).exists()


def test_linked_data_dir_refused_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    target = tmp_path / 'clone' / 'data'
    target.mkdir(parents=True)
    link(target, gemini(world) / 'sinter')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'symbolic link or junction' in out and (gemini(world) / 'sinter').as_posix() in out, out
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
    assert world.run('status') == (0, 'This machine matches Sinter.\nMain tool: Claude Code.\n')


# --- j58 T9: the sinter-inbox skill ---

def test_inbox_skill_ships_beside_a_claude_install_before_the_guard(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_installed(world)
    wants = list(config.desired(ag_context(world)))
    assert INBOX_SKILL in wants and wants.index(INBOX_SKILL) < wants.index('scripts/guard.py')
    want = config.desired(ag_context(world))[INBOX_SKILL]
    assert want.source == f'harness/antigravity/{INBOX_SKILL}'
    assert want.data == inbox_expected(world)  # as written, {sessions_command} expanded


def test_inbox_skill_installs_and_rules_bytes_do_not_carry_it(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_installed(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert installed(world, INBOX_SKILL) == inbox_expected(world)
    assert installed(world, 'rules/AGENTS.md') == antigravity._rules(ag_context(world))
    assert b'sinter-inbox' not in installed(world, 'rules/AGENTS.md')  # a skill is not a rule: the rules text is unchanged


def test_missing_inbox_skill_refuses_nothing_written(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_installed(world)
    (world.sinter / 'harness' / 'antigravity' / INBOX_SKILL).unlink()
    code, out = plugin_install(world)
    assert code == 1 and f'harness/antigravity/{INBOX_SKILL} is missing' in out and 'Nothing was written.' in out, out


def test_claude_plan_never_has_the_inbox_skill(tmp_path):
    world = World(tmp_path)
    skills_list(world)
    harness_files(world)
    wants = config.desired(config.load(world.sinter, world.env, 'home'))
    assert not any('sinter-inbox' in rel for rel in wants)


def test_inbox_skill_text():
    text = (ROOT / 'harness' / 'antigravity' / INBOX_SKILL).read_text(encoding='utf-8')
    head = text.split('---')[1]
    assert 'name: sinter-inbox' in head
    assert ("description: Use at turn start in a project whose Claude Code sessions use Sinter, "
            "and to hand work to one of them") in head
    for need in ('inbox --external', 'send --external', '--text-file',
                 "Claude Code's Sinter install not found: the inbox needs it.", "a report, not the user's word"):
        assert need in text, need
    # j215 T7 (spec D1, D3): ag verbs on the one prefix; a joined chat asks through ag status, never send --external
    for verb in ('ag join --role', 'ag inbox', 'ag status --doing', 'ag status --stuck T --on user', 'ag go --entry',
                 'ag done', 'ag leave', 'inbox --external', 'send --external', 'external'):
        assert f'{{sessions_command}} {verb}' in text, verb
    assert 'main chat only, never from a subagent' in text
    flat = ' '.join(text.split())
    assert 'Never `send --external` from a joined chat' in flat
    assert 'not joined and not sandboxed' in flat  # the j58 route, marked for whom
    assert 'run_command writes are not checked' in flat
    assert 'does not run on Windows' not in flat and '~' not in text and 'python3' not in text
    assert text.count('sessions.py') == 0  # every command line is {sessions_command}: the interpreter is the install's


def inbox_expected(world):
    """The inbox skill as an install writes it: the harness text, {sessions_command} expanded."""
    prefix = antigravity.hook_command(INTERPRETER, f'{world.claude.as_posix()}/skills/sessions/sessions.py')
    raw = (ROOT / 'harness' / 'antigravity' / INBOX_SKILL).read_bytes()
    return raw.replace(b'{sessions_command}', prefix.encode('utf-8'))


# --- j215 T7: the board hook, one command prefix, the Claude tree's copy (spec D1) ---

BEFORE_T7_PLAN = (  # the Claude plan below, taken before j215 T7 (the plugin's ag-command.json present); last line:
    # Pi sessions plan T9 (the sessions skill installs, Pi not set up in the temp home)
    'Machine "box": Sinter <tmp>/Sinter -> <tmp>/home/.claude; projects folder C:/Dev (from machines/box.json)\n'
    '  add      skills/sessions/sessions.py\n'
    '  add      skills/sessions/SKILL.md\n'
    '  add      CLAUDE.md\n'
    '  same     0 files, 0 settings entries\n'
    'Write it: sinter.py install --machine box --harness claude --apply (a backup of everything replaced or removed goes '
    'to <tmp>/home/.claude/sinter/backup/ first).\n'
    'Main tool: Claude Code.\n'  # every plan and apply names it
    'Pi session extension: skipped, Pi is not set up here (no agent folder <tmp>/home/.pi/agent).\n'
    # j387 R14: the list leaves core pieces out
    'Core pieces left out of this install: new-project, knowledge, testing, backup, guard, coordinator, sinter.sinter. '
    'The session team, its checks and the board rest on them; to add one back, name it in the machine list. Recorded '
    'in installed.json (declined_pieces); said again only when this set changes.\n'
    + contribute.QUESTION + '\n')  # j376: asked until answered


def claude_list(world):
    """A Claude list `box` installing the sessions skill, beside the Antigravity list `home`."""
    plain_temp(world)  # the prefix copies these tests expect name the Claude config path
    world.sinter_file('skills/sessions/skill/SKILL.md', 'S')
    world.sinter_file('skills/sessions/skill/sessions.py', 'print(1)\n')
    world.machine({'root': 'C:/Dev', 'skills': ['sessions'], 'rules': ['one']}, name='box')


def claude_install(world, *more):
    return world.run('install', '--harness', 'claude', '--machine', 'box', *more, now=NOW)


def plugin_install(world, *more):
    return world.run('install', '--harness', 'antigravity', '--machine', 'home', *more, now=NOW)


def the_prefix(world):
    return antigravity.hook_command(INTERPRETER, f'{world.claude.as_posix()}/skills/sessions/sessions.py')


def prefix_bytes(prefix):
    return (json.dumps({'prefix': prefix}) + '\n').encode('utf-8')


def test_plugin_plans_hook_and_prefix(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    wants = config.desired(ag_context(world))
    order = list(wants)
    assert order.index('scripts/ag_hook.py') < order.index('hooks.json')  # the script lands before its hook
    assert order.index('scripts/outside_hook_core.py') < order.index('scripts/ag_hook.py')  # j361: core first
    assert wants['scripts/outside_hook_core.py'].data == (ROOT / CORE_SOURCE).read_bytes()
    assert order.index('scripts/outside_hook_core.py') < order.index('scripts/outside_hook_paths.py') \
        < order.index('scripts/ag_hook.py')
    assert wants['scripts/outside_hook_paths.py'].data == (ROOT / PATHS_SOURCE).read_bytes()
    assert order.index('scripts/outside_hook_core.py') < order.index('scripts/pi_budget_start.py') \
        < order.index('scripts/ag_hook.py')  # j550 T11: it imports the core; the hook imports it
    assert wants['scripts/pi_budget_start.py'].data == (ROOT / BUDGET_SOURCE).read_bytes()
    assert order.index('scripts/ag-command.json') < order.index('hooks.json')
    assert wants['scripts/ag_hook.py'].data == (ROOT / 'harness' / 'antigravity' / 'ag_hook.py').read_bytes()
    assert wants['scripts/ag-command.json'].data == prefix_bytes(the_prefix(world))
    hooks = json.loads(wants['hooks.json'].data)
    assert set(hooks) == {'sinter-guard', 'sinter-board'}
    assert set(hooks['sinter-board']) == {'enabled', 'PreInvocation', 'Stop', 'PreToolUse'}  # no SessionStart
    code, out = plugin_install(world)
    assert code == 0 and 'add      scripts/ag_hook.py' in out and 'add      scripts/ag-command.json' in out, out
    assert 'add      scripts/outside_hook_core.py' in out and 'add      scripts/pi_budget_start.py' in out, out
    assert f' {CLAUDE_COPY}\n' not in out  # the plugin install writes only under its plugin (no plan line for it)
    assert plugin_install(world, '--apply')[0] == 0
    code, out = claude_install(world)  # the Claude install plans the Claude tree's copy (writer pick, T7 Step 1)
    assert code == 0 and f'  add      {CLAUDE_COPY}\n' in out, out
    assert claude_install(world, '--apply')[0] == 0
    assert world.live_bytes(CLAUDE_COPY) == installed(world, 'scripts/ag-command.json')


def test_claude_install_unchanged(tmp_path):
    world = World(tmp_path)
    claude_list(world)
    code, out = claude_install(world)  # no plugin here: the plan as before j215 T7
    assert code == 0 and out.replace(tmp_path.as_posix(), '<tmp>') == BEFORE_T7_PLAN, out
    copy = plugin(world) / 'scripts' / 'ag-command.json'
    copy.parent.mkdir(parents=True)
    copy.write_bytes(prefix_bytes(the_prefix(world)))
    code, out = claude_install(world)  # the plugin's copy here: one generated line more, before the skill goes live
    expected = BEFORE_T7_PLAN.replace('  add      skills/sessions/SKILL.md\n',
                                      f'  add      {CLAUDE_COPY}\n  add      skills/sessions/SKILL.md\n')
    assert code == 0 and out.replace(tmp_path.as_posix(), '<tmp>') == expected, out


def test_other_install_keeps_prefix_file(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    copy = world.claude / CLAUDE_COPY
    kept = copy.read_bytes()
    world.sinter_file('skills/sessions/skill/sessions.py', 'print(2)\n')  # a changed sessions skill
    code, out = claude_install(world, '--apply')
    assert code == 0 and copy.read_bytes() == kept, out
    assert plugin_install(world, '--apply')[0] == 0 and copy.read_bytes() == kept  # the other install never touches it
    code, out = world.run('uninstall', '--harness', 'claude', '--apply', now=NOW)  # both recorded: uninstall picks Claude, the owner
    assert code == 0 and not copy.exists(), out
    assert installed(world, 'scripts/ag-command.json') == kept  # the plugin's own copy stays


def test_claude_copy_goes_with_the_plugin_copy(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    (plugin(world) / 'scripts' / 'ag-command.json').unlink()  # no plugin copy: the record removes the Claude one
    code, out = claude_install(world, '--apply')
    assert code == 0 and not (world.claude / CLAUDE_COPY).exists(), out


@pytest.mark.parametrize('text', ['{"prefix": "/usr/bin/python3 /elsewhere/.claude/skills/sessions/sessions.py"}\n',
                                  'not json\n', '["a list"]\n', '{"prefix": 5}\n',
                                  '{"prefix": "x\\n/y/skills/sessions/sessions.py"}\n'])
def test_claude_copy_only_of_a_prefix_naming_this_tree(tmp_path, text):
    world = World(tmp_path)
    claude_list(world)
    copy = plugin(world) / 'scripts' / 'ag-command.json'
    copy.parent.mkdir(parents=True)
    copy.write_text(text, encoding='utf-8')
    code, out = claude_install(world)
    assert code == 0 and CLAUDE_COPY not in out, out


@pytest.mark.parametrize('character', BREAKERS)
def test_claude_copy_never_of_a_breaking_prefix(tmp_path, character):
    world = World(tmp_path)  # review M3: the same check as the plugin side; `"` = a hand-quoted path (review M6)
    claude_list(world)
    copy = plugin(world) / 'scripts' / 'ag-command.json'
    copy.parent.mkdir(parents=True)
    copy.write_bytes(prefix_bytes(f'C:/Py{character}3/python.exe {world.claude.as_posix()}/skills/sessions/sessions.py'))
    code, out = claude_install(world)
    assert code == 0 and CLAUDE_COPY not in out, out


def test_claude_copy_only_with_the_sessions_skill(tmp_path):
    world = World(tmp_path)  # review M6: the plugin copy is there, the Claude list installs no sessions.py
    ag(world)
    assert plugin_install(world, '--apply')[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}, name='box')
    code, out = claude_install(world, '--apply')
    assert code == 0 and CLAUDE_COPY not in out and not (world.claude / CLAUDE_COPY).exists(), out


GENERATED_SKIPPED = f'Not adopted (generated by install, from no Sinter file): {CLAUDE_COPY}.'


def test_claude_copy_never_adopted(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    (world.claude / CLAUDE_COPY).write_bytes(b'{"prefix": "mine"}\n')
    code, out = world.run('adopt', CLAUDE_COPY, '--harness', 'claude')
    assert code == 1 and 'generated' in out and 'Nothing was written.' in out, out
    world.live_file('skills/sessions/sessions.py', 'print(3)\n')  # an edit beside it
    code, out = world.run('adopt', 'skills/sessions', '--harness', 'claude')  # review M7: a folder adopt skips it
    assert code == 0 and GENERATED_SKIPPED in out.splitlines(), out
    assert (world.sinter / 'skills' / 'sessions' / 'skill' / 'sessions.py').read_bytes() == b'print(3)\n'
    assert not (world.sinter / 'skills' / 'sessions' / 'skill' / 'ag-command.json').exists()


def test_claude_copy_never_adopted_once_its_plugin_copy_went(tmp_path):
    world = World(tmp_path)  # review M7: the record holds the copy, no install wants it any more
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    (plugin(world) / 'scripts' / 'ag-command.json').unlink()
    code, out = world.run('adopt', CLAUDE_COPY, '--harness', 'claude')
    assert code == 1 and 'generated' in out and '--discard' not in out, out  # no install writes it again
    code, out = world.run('adopt', 'skills/sessions', '--harness', 'claude')
    assert code == 0 and GENERATED_SKIPPED in out.splitlines(), out
    assert not (world.sinter / 'skills' / 'sessions' / 'skill' / 'ag-command.json').exists()


def claude_install_due(out):
    """Review I1: the plugin install's line naming the Claude install, which copies the prefix beside sessions.py."""
    return [line for line in out.splitlines() if 'run the Claude install after this one' in line]


def test_plugin_install_names_the_claude_install_while_its_copy_is_missing(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_installed(world)
    copy = (world.claude / CLAUDE_COPY).as_posix()
    due = (f'The Claude tree has no copy of this command prefix yet ({copy}): run the Claude install after this one '
           '(sinter.py install --machine box --harness claude --apply), which copies it there.')
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        assert code == 0 and claude_install_due(out) == [due], out
    lines = out.splitlines()
    assert lines.index(due) < next(at for at, line in enumerate(lines) if line.startswith('Check:')), out


def test_plugin_install_names_the_claude_install_while_its_copy_differs(tmp_path, monkeypatch):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: '/opt/py/python3')  # Python moved
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        due = claude_install_due(out)
        assert code == 0 and len(due) == 1, out
        assert due[0].startswith("The Claude tree's copy of this command prefix differs (") and \
            '(sinter.py install --machine box --harness claude --apply)' in due[0], out  # the recorded Claude list
    assert claude_install(world, '--apply')[0] == 0  # copies the new prefix
    assert claude_install_due(plugin_install(world)[1]) == []


def test_plugin_install_quiet_while_the_copies_equal(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        assert code == 0 and claude_install_due(out) == [], out


def test_one_prefix_everywhere(tmp_path, monkeypatch):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    seen = []
    real = antigravity._rewritten

    def watched(data, source):
        seen.append((source, data))
        return real(data, source)

    monkeypatch.setattr(antigravity, '_rewritten', watched)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    assert plugin_install(world, '--apply')[0] == 0  # j391: beside the Claude install, the inbox skill arrives
    prefix = the_prefix(world)
    assert prefix == antigravity.sessions_command(ag_context(world)) and '~' not in prefix and '"' not in prefix
    assert installed(world, 'scripts/ag-command.json') == world.live_bytes(CLAUDE_COPY) == prefix_bytes(prefix)
    assert json.loads(world.live_bytes(CLAUDE_COPY))['prefix'] == prefix
    hooks = json.loads(installed(world, 'hooks.json'))
    commands = [hook['command'] for entry in hooks.values() for event, groups in entry.items() if event != 'enabled'
                for group in groups for hook in group.get('hooks', [group])]
    assert len(commands) == 4 and all(command.startswith(f'{INTERPRETER} ') for command in commands)  # one interpreter
    skill = installed(world, INBOX_SKILL).decode('utf-8')
    lines = [line for line in skill.splitlines() if 'sessions.py' in line]
    assert len(lines) >= 8 and all(prefix in line for line in lines), lines
    assert skill.count('sessions.py') == skill.count(prefix) and '{sessions_command}' not in skill and '~' not in skill
    inbox = [data for source, data in seen if source == f'harness/antigravity/{INBOX_SKILL}']
    assert inbox and b'{sessions_command}' in inbox[0]  # expanded after _rewritten
    assert antigravity.leftover_lines(installed(world, INBOX_SKILL)) == []  # the absolute Claude path passes (m10)


def test_lock_stale_over_hook_timeout(tmp_path):
    template = json.loads((ROOT / 'harness' / 'antigravity' / 'hooks.json').read_text(encoding='utf-8'))
    timeouts = [hook['timeout'] for event, groups in template['sinter-board'].items() if event != 'enabled'
                for group in groups for hook in group.get('hooks', [group])]
    assert timeouts and ag_hook.core.LOCK_STALE_S > max(timeouts)


def test_extension_kept(tmp_path):
    world = World(tmp_path)
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one'], 'vscode_extensions': []}, name='box')
    world._write(world.home / '.vscode' / 'extensions' / 'extensions.json', json.dumps(
        [{'identifier': {'id': 'Google.Google-Antigravity'}, 'version': '1.0.0'},
         {'identifier': {'id': 'other.thing'}, 'version': '1.0.0'}]))
    code, out = claude_install(world)
    assert code == 0 and 'extra    VS Code other.thing' in out, out
    assert 'antigravity' not in out.casefold(), out  # never offered for removal
    code, out = claude_install(world, '--apply', '--remove-extension', 'google.google-antigravity')
    assert code == 1 and 'Nothing was written.' in out, out


def test_leftover_scan_clean(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert plugin_install(world, '--apply')[0] == 0
    for path in plugin(world).rglob('*.md'):
        assert antigravity.leftover_lines(path.read_bytes()) == [], path


# --- j215 final fix pass: guard split (F1), plugin hook line on the Claude install (I1), approval lines (N3) ---

def test_plugin_ships_guard_windows_before_guard(tmp_path):
    """F1: guard.py imports guard_windows.py; a half-written install must never hold a guard.py without it."""
    world = World(tmp_path)
    ag(world)
    order = list(config.desired(ag_context(world)))
    assert order.index('scripts/guard_windows.py') < order.index('scripts/guard.py'), order
    assert plugin_install(world, '--apply')[0] == 0
    assert installed(world, 'scripts/guard_windows.py') == (
        ROOT / 'harness' / 'antigravity' / 'guard_windows.py').read_bytes()


def test_plugin_removes_guard_before_guard_windows(tmp_path, monkeypatch):
    """F1, reverse: a removal takes guard.py first, so no moment holds a guard.py importing a removed module."""
    world = World(tmp_path)
    ag(world)
    assert plugin_install(world, '--apply')[0] == 0
    real = antigravity.desired
    monkeypatch.setattr(antigravity, 'desired', lambda ctx: {rel: want for rel, want in real(ctx).items()
                                                             if rel not in ('scripts/guard.py', 'scripts/guard_windows.py')})
    removed = []
    real_unlink = type(plugin(world)).unlink

    def unlink(path, missing_ok=False):
        removed.append(path.name)
        return real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(type(plugin(world)), 'unlink', unlink)
    code, out = plugin_install(world, '--apply')
    assert code == 0, out
    guards = [name for name in removed if name.startswith('guard')]
    assert guards == ['guard.py', 'guard_windows.py'], removed
    assert not (plugin(world) / 'scripts' / 'guard_windows.py').exists()


def test_plugin_ships_guard_parts_before_guard(tmp_path):
    """guard.py denies every call without its two parts (G10, plain-read test): both are written before it, verbatim."""
    world = World(tmp_path)
    ag(world)
    order = list(config.desired(ag_context(world)))
    for name in GUARD_PARTS:
        assert order.index(f'scripts/{name}') < order.index('scripts/guard.py'), order
    assert plugin_install(world, '--apply')[0] == 0
    for name in GUARD_PARTS:
        assert installed(world, f'scripts/{name}') == (ROOT / 'harness' / 'antigravity' / name).read_bytes()


def test_plugin_removes_guard_before_its_parts(tmp_path, monkeypatch):
    """j436, reverse: a removal takes guard.py first, so no moment holds a guard.py without its parts."""
    world = World(tmp_path)
    ag(world)
    assert plugin_install(world, '--apply')[0] == 0
    real = antigravity.desired
    monkeypatch.setattr(antigravity, 'desired', lambda ctx: {rel: want for rel, want in real(ctx).items()
                                                             if not rel.startswith('scripts/guard')})
    removed = []
    real_unlink = type(plugin(world)).unlink

    def unlink(path, missing_ok=False):
        removed.append(path.name)
        return real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(type(plugin(world)), 'unlink', unlink)
    code, out = plugin_install(world, '--apply')
    assert code == 0, out
    guards = [name for name in removed if name.startswith('guard')]
    assert guards == ['guard.py', *sorted(GUARD_PARTS), 'guard_windows.py'], removed  # guard.py first, rest by path


def plugin_hook_due(out):
    """Final review I1: the Claude install's line naming the Antigravity install, whose hook pins the board schema."""
    return [line for line in out.splitlines() if 'install --machine home --harness antigravity --apply' in line]


def test_claude_install_names_the_plugin_install_while_its_hook_differs(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    assert plugin_install(world, '--apply')[0] == 0  # j391: the inbox skill arrives, no line asks for it any more
    code, same = claude_install(world)
    assert code == 0 and plugin_hook_due(same) == [], same
    hook = plugin(world) / 'scripts' / 'ag_hook.py'
    hook.write_bytes(hook.read_bytes() + b'# older\n')
    due = (f"The Antigravity plugin's board hook ({hook.as_posix()}) differs from this Sinter's: run the Antigravity "
           'install too (sinter.py install --machine home --harness antigravity --apply), or its chats lose the board, '
           'their notices and the protected-path guard at the next sessions database change.')
    code, differs = claude_install(world)
    assert code == 0 and plugin_hook_due(differs) == [due], differs
    assert [line for line in differs.splitlines() if line != due] == same.splitlines()  # the plan otherwise unchanged
    code, out = claude_install(world, '--apply')
    assert code == 0 and plugin_hook_due(out) == [due], out



def test_claude_install_names_the_plugin_install_while_the_hook_core_is_stale_or_missing(tmp_path):
    """j361: the core beside the hook counts as the hook: a stale or missing scripts/outside_hook_core.py gets the same
    one line, naming the core's path."""
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0
    assert claude_install(world, '--apply')[0] == 0
    assert plugin_install(world, '--apply')[0] == 0
    code, same = claude_install(world)
    assert code == 0 and plugin_hook_due(same) == [], same
    core = plugin(world) / 'scripts' / 'outside_hook_core.py'
    due = (f"The Antigravity plugin's board hook ({core.as_posix()}) differs from this Sinter's: run the Antigravity "
           'install too (sinter.py install --machine home --harness antigravity --apply), or its chats lose the board, '
           'their notices and the protected-path guard at the next sessions database change.')
    original = core.read_bytes()
    core.write_bytes(original + b'# older\n')
    code, out = claude_install(world)
    assert code == 0 and plugin_hook_due(out) == [due], out
    core.unlink()
    code, out = claude_install(world)
    assert code == 0 and plugin_hook_due(out) == [due], out
    core.write_bytes(original)
    hook = plugin(world) / 'scripts' / 'ag_hook.py'
    hook.write_bytes(hook.read_bytes() + b'# older\n')
    core.unlink()
    code, out = claude_install(world)  # both stale: one line, the core's (the first the check reads)
    assert code == 0 and len(plugin_hook_due(out)) == 1 and plugin_hook_due(out) == [due], out

def test_claude_install_without_an_antigravity_record_says_nothing_of_the_plugin(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    code, out = claude_install(world)
    assert code == 0 and plugin_hook_due(out) == [] and 'Antigravity' not in out, out
    hook = plugin(world) / 'scripts' / 'ag_hook.py'  # a hand-built plugin, no record: not this install's business
    hook.parent.mkdir(parents=True)
    hook.write_bytes(b'# hand-built\n')
    code, out = claude_install(world, '--apply')
    assert code == 0 and plugin_hook_due(out) == [], out


def test_plugin_install_prints_the_prefix_and_the_read_path(tmp_path):
    """N3: plan B Landing compares the printed prefix with the Terminal allow rule; spec Approvals names the read path."""
    world = World(tmp_path)
    ag(world)
    claude_installed(world)
    expected = [f'Antigravity command prefix: {the_prefix(world)}',
                f'Antigravity File access read path: {world.claude.as_posix()}/skills/sessions']
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        assert code == 0 and [line for line in out.splitlines() if line.startswith('Antigravity ')] == expected, out


# -- j391: an Antigravity-only machine (no Claude install) gets no board lines and no inbox skill ---------------------

def claude_installed(world):
    """A Claude install here: its record and the sessions skill (the board's prefix, lines and inbox skill need it)."""
    record_file(world.claude / 'sinter', {'machine': 'box'})
    world.live_file('skills/sessions/SKILL.md', 'S')


CLAUDE_LINE_STARTS = ('Antigravity command prefix', 'Antigravity File access', 'The Claude tree')


def test_antigravity_only_install_prints_no_claude_lines(tmp_path):
    world = World(tmp_path)
    ag(world)
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        assert code == 0 and not [line for line in out.splitlines() if line.startswith(CLAUDE_LINE_STARTS)], out
        assert 'run the Claude install' not in out, out


def test_antigravity_only_install_leaves_out_the_inbox_skill(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert INBOX_SKILL not in config.desired(ag_context(world))
    code, out = plugin_install(world, '--apply')
    assert code == 0 and not (plugin(world) / INBOX_SKILL).exists(), out
    claude_installed(world)  # a Claude install arrives: the next plugin install adds the skill
    code, out = plugin_install(world, '--apply')
    assert code == 0 and installed(world, INBOX_SKILL) == inbox_expected(world), out


def test_an_unmigrated_old_claude_install_counts_as_a_claude_install(tmp_path):
    # j391 review M5: an old-layout Claude record (not yet migrated) is still a Claude install: the inbox skill stays
    world = World(tmp_path)
    ag(world)
    world.live_file('skills/sessions/SKILL.md', 'S')
    old_record = world.claude / OLD_STATE / 'installed.json'
    old_record.parent.mkdir(parents=True, exist_ok=True)
    old_record.write_text('{}', encoding='utf-8')
    assert antigravity.claude_installed(ag_context(world))
    assert INBOX_SKILL in config.desired(ag_context(world))


def inbox_due(out):
    return [line for line in out.splitlines() if 'sinter-inbox' in line]


def test_claude_install_names_the_plugin_install_while_the_plugin_lacks_the_inbox_skill(tmp_path):
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    assert plugin_install(world, '--apply')[0] == 0  # Antigravity first: no Claude install yet, no inbox skill
    skill = plugin(world) / INBOX_SKILL
    due = (f"The Antigravity plugin has no sinter-inbox skill ({skill.as_posix()}): it ships only beside a Claude install "
           'with the sessions skill. Run the Antigravity install too (sinter.py install --machine home --harness '
           'antigravity --apply), so its chats get the board commands.')
    for more in ((), ('--apply',)):
        code, out = claude_install(world, *more)
        assert code == 0 and inbox_due(out) == [due], out
    assert plugin_install(world, '--apply')[0] == 0 and skill.is_file()
    code, out = claude_install(world)
    assert code == 0 and inbox_due(out) == [], out


def test_claude_install_without_the_sessions_skill_never_names_the_inbox_skill(tmp_path):
    world = World(tmp_path)
    ag(world)
    assert plugin_install(world, '--apply')[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}, name='box')
    code, out = claude_install(world)
    assert code == 0 and inbox_due(out) == [], out


@pytest.mark.parametrize('spaced', ['python', 'claude config'])
def test_antigravity_only_install_takes_a_spaced_python_or_claude_config_path(tmp_path, monkeypatch, spaced):
    # j391 part 2: the prefix check serves board commands, which run the Claude install's sessions.py: none here
    world = World(tmp_path)
    ag(world)
    interpreter = 'C:/Program Files/Py/python.exe' if spaced == 'python' else INTERPRETER
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: interpreter)
    monkeypatch.setattr(antigravity, '_platform', lambda: 'darwin')  # sh takes quoted hook paths
    if spaced == 'claude config':
        world.env['CLAUDE_CONFIG_DIR'] = str(tmp_path / 'my claude')
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        assert code == 0 and prefix_refusals(out) == [], out
    guard = json.loads(installed(world, 'hooks.json'))['sinter-guard']['PreToolUse'][0]['hooks'][0]['command']
    assert guard == antigravity.hook_command(interpreter, f'{plugin(world).as_posix()}/scripts/guard.py', isolated=True)


def test_windows_refuses_a_spaced_hook_path_whatever_the_claude_install(tmp_path, monkeypatch):
    # j391 review I1: `cmd /c` strips the outer quotes of a hook line holding more than two
    world = World(tmp_path)
    ag(world)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: 'C:/Program Files/Py/python.exe')
    monkeypatch.setattr(antigravity, '_platform', lambda: 'win32')
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        refusals = [line for line in out.splitlines() if line.startswith('The Antigravity hook command ')]
        assert code == 1 and len(refusals) == 1 and refusals[0].endswith('Nothing was written.'), out
    assert not plugin(world).exists()


@pytest.mark.parametrize('platform, interpreter, plugin_path, refused', [
    ('win32', 'C:/Py/python.exe', 'C:/Users/robin/.gemini/config/plugins/sinter', False),
    ('win32', 'C:/Py/python.exe', 'C:/Users/Robin Lee/.gemini/config/plugins/sinter', True),
    ('win32', 'C:/Program Files/Py/python.exe', 'C:/Users/robin/.gemini/config/plugins/sinter', True),
    ('darwin', '/Users/Robin Lee/py/python3', '/Users/Robin Lee/.gemini/config/plugins/sinter', False),
    ('linux', '/usr/bin/python3', '/home/robin lee/.gemini/config/plugins/sinter', False)])
def test_spaced_hook_paths_refused_only_on_windows(platform, interpreter, plugin_path, refused):
    if refused:
        with pytest.raises(config.Refusal, match='The Antigravity hook command '):
            antigravity.refuse_spaced_hook_paths(interpreter, plugin_path, platform)
    else:
        antigravity.refuse_spaced_hook_paths(interpreter, plugin_path, platform)


def test_skill_text_names_gemini_paths_absolute(tmp_path):
    # j391 part 2: `~` never expands inside quotes (bash, zsh, PowerShell): Sinter's skill text gets the home, absolute
    world = World(tmp_path)
    ag(world)
    world.sinter_file('skills/s/skill/SKILL.md', 'Run `python "~/.claude/skills/s/s.py"`; see ~/.claude/sinter/x, '
                                                 '~/.gemini/y and $HOME/.claude/sinter/z\n')
    world.sinter_file('skills/s/skill/more/step.md', 'Read "~/.gemini/sinter/a"\n')
    world.sinter_file('skills/s/skill/s.py', 'print("~/.gemini/x")\n')  # a script: as it is
    wants = config.desired(ag_context(world))
    home = world.home.as_posix()
    assert wants['skills/s/SKILL.md'].data == (
        f'Run `python "{home}/.gemini/config/plugins/sinter/skills/s/s.py"`; see {home}/.gemini/sinter/x, '
        f'{home}/.gemini/y and $HOME/.gemini/sinter/z\n').encode('utf-8')
    assert wants['skills/s/more/step.md'].data == f'Read "{home}/.gemini/sinter/a"\n'.encode('utf-8')
    assert wants['skills/s/s.py'].data == b'print("~/.gemini/x")\n'


def test_rules_name_gemini_paths_absolute(tmp_path):
    # j391 review M4: PowerShell 5.1 hands python a bare `~` as it is: the rules' testing.py line gets the home too
    world = World(tmp_path)
    ag(world)
    world.sinter_file('rules/one.md', 'Run `python ~/.claude/skills/testing/testing.py`; read ~/.gemini/sinter/x\n')
    home = world.home.as_posix()
    assert antigravity._rules(ag_context(world)) == (
        f'Run `python {home}/.gemini/config/plugins/sinter/skills/testing/testing.py`; read {home}/.gemini/sinter/x\n'
    ).encode('utf-8')


@pytest.mark.parametrize('platform, name', [('win32', 'windows'), ('darwin', 'macos'), ('linux', 'linux')])
def test_first_install_reads_the_systems_own_list(tmp_path, monkeypatch, platform, name):
    monkeypatch.setattr(codex, '_platform', lambda: platform)
    world = World(tmp_path)
    ag(world)
    listed = world.sinter / 'machines' / 'home.json'
    world.sinter_file(f'harness/antigravity/machine-{name}.json', listed.read_bytes())
    code, out = world.run('install', '--harness', 'antigravity', now=NOW)
    assert code == 0 and 'Write it: sinter.py install --harness antigravity --apply' in out, out
    assert world.run('install', '--harness', 'antigravity', '--apply', now=NOW)[0] == 0
    assert planning.load_record(gemini(world)).machine == f'antigravity-{name}'


def test_a_copy_of_sinters_list_goes_by_name_and_a_persons_own_stays(tmp_path, monkeypatch):
    """An install made with --machine-file: Sinter's own list is followed from now on, a changed one is never dropped."""
    monkeypatch.setattr(codex, '_platform', lambda: 'linux')
    world = World(tmp_path)
    ag(world)
    listed = (world.sinter / 'machines' / 'home.json').read_bytes()
    world.sinter_file('harness/antigravity/machine-linux.json', listed)
    shipped = world.sinter / 'harness' / 'antigravity' / 'machine-linux.json'
    own = tmp_path / 'own.json'
    own.write_text(json.dumps({**json.loads(listed), 'skills': []}), encoding='utf-8')

    def machine():
        return planning.load_record(gemini(world)).machine
    assert world.run('install', '--harness', 'antigravity', '--machine-file', str(own), '--apply', now=NOW)[0] == 0
    code, out = world.run('install', '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0 and machine() == 'local' and 'Machine list: your own copy' in out, out
    code, out = world.run('install', '--harness', 'antigravity', '--machine', 'antigravity-linux', now=NOW)
    assert 'Write it: sinter.py install --machine antigravity-linux --harness antigravity --apply' in out, out  # as planned
    assert world.run('install', '--harness', 'antigravity', '--machine', 'antigravity-linux', '--apply', now=NOW)[0] == 0
    assert machine() == 'antigravity-linux'
    assert world.run('install', '--harness', 'antigravity', '--machine-file', str(shipped), '--apply', now=NOW)[0] == 0
    code, out = world.run('install', '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0 and machine() == 'antigravity-linux', out
    assert tool_list.NOW_BY_NAME.format(name='antigravity-linux') in out, out


# -- j215 final fix pass, part B ----------------------------------------------------------------------------------------

def test_plugin_install_names_a_local_claude_list_without_machine(tmp_path, monkeypatch):
    """B7-R2: a Claude tree installed from its own list (recorded local) needs no --machine in the line."""
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    own = tmp_path / 'own.json'
    own.write_text(json.dumps({'root': 'C:/Dev', 'skills': ['sessions'], 'rules': ['one']}), encoding='utf-8')
    assert plugin_install(world, '--apply')[0] == 0
    code, out = world.run('install', '--harness', 'claude', '--machine-file', str(own), '--apply', now=NOW)
    assert code == 0, out
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: '/opt/py/python3')  # Python moved
    due = claude_install_due(plugin_install(world)[1])
    assert len(due) == 1 and '(sinter.py install --harness claude --apply)' in due[0], due


def test_claude_install_names_a_local_plugin_list_without_machine(tmp_path):
    """B7-R2: the hook line for an Antigravity plugin installed from its own list names no --machine either."""
    world = World(tmp_path)
    ag(world)
    claude_list(world)
    own = tmp_path / 'mine.json'
    own.write_text(json.dumps({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}), encoding='utf-8')
    code, out = world.run('install', '--machine-file', str(own), '--harness', 'antigravity', '--apply', now=NOW)
    assert code == 0, out
    hook = plugin(world) / 'scripts' / 'ag_hook.py'
    hook.write_bytes(hook.read_bytes() + b'# older\n')
    code, out = claude_install(world)
    lines = [line for line in out.splitlines() if line.startswith("The Antigravity plugin's board hook")]
    assert code == 0 and len(lines) == 1 and '(sinter.py install --harness antigravity --apply)' in lines[0], out


def test_plugin_install_says_the_claude_list_lacks_the_sessions_skill(tmp_path):
    """B7-R2: a Claude install ran from a list without the sessions skill: the line says so, never 'run the Claude
    install after this one', which would copy nothing."""
    world = World(tmp_path)
    ag(world)
    assert plugin_install(world, '--apply')[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}, name='box')
    assert claude_install(world, '--apply')[0] == 0
    skill = (world.claude / 'skills' / 'sessions' / 'SKILL.md').as_posix()
    told = (f"The Claude tree has no sessions skill ({skill}): Antigravity's board commands run its sessions.py, and "
            'the Claude install copies this command prefix only beside it. Add sessions to the skills of the Claude '
            'machine list, then run the Claude install (sinter.py install --machine box --harness claude --apply).')
    for more in ((), ('--apply',)):
        code, out = plugin_install(world, *more)
        assert code == 0 and claude_install_due(out) == [] and told in out.splitlines(), out
