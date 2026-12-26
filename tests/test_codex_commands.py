"""Bare commands follow the main tool; status, update and sinter-check for Codex. Confined as test_codex_main."""
import json
import subprocess
import sys

import pytest

from helpers import ROOT
from sinterlib import (antigravity, codex, codex_texts, config, main_tool, roots, status, update, update_check,
                       update_move)
from sinterlib.own_command import sinter_command
from test_codex_harness import record
from test_codex_install import NOW, live, snapshot
from test_codex_main import (by_name, claude_install, confined, files_under, own_world,  # noqa: F401
                             through_run)  # confined: autouse
from update_repos import Repos, environment, isolated_git, write_record  # noqa: F401  (isolated_git: autouse)


def value(world, tool, root='.claude'):
    path = world.home / root / 'sinter' / main_tool.MAIN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tool, encoding='utf-8')


def test_bare_commands_mean_the_main_tool(tmp_path):
    world = own_world(tmp_path, small=True)
    assert by_name(world, '--apply')[0] == 0  # Codex the only record
    code, out = world.run('install', now=NOW)
    assert code == 0 and 'Machine "codex-windows"' in out and 'Main tool: Codex.' in out, out
    code, out = world.run('status')
    assert code == 0 and out.startswith('Main tool: Codex.') and out.rstrip().endswith('Check: pass'), out
    assert world.run('install', '--main', 'codex')[0] == 0
    code, out = world.run('install', '--main', 'claude')
    assert code == 1 and 'install --harness claude' in out, out
    assert 'Uninstall Sinter for Codex' in world.run('uninstall', now=NOW)[1]
    record(world.env, 'claude')  # beside Claude Code: first in order until the value says Codex
    assert config.select_harness(None, world.env).name == 'claude'
    for word, tool in (('codex', 'codex'), ('antigravity', 'claude'), ('nonsense', 'claude')):
        value(world, word)
        assert config.select_harness(None, world.env, 'status').name == tool
        assert config.select_harness(None, world.env, 'rollback').name == 'claude'


def test_antigravity_the_only_record(tmp_path):
    world = own_world(tmp_path, small=True)
    record(world.env, 'antigravity')
    assert [config.select_harness(None, world.env, name).name for name in config.MAIN_COMMANDS] == ['antigravity'] * 3
    code, out = world.run('uninstall')
    assert code == 1 and out.strip() == config.UNINSTALL_ANTIGRAVITY


def test_claudes_lines_name_it_where_bare_means_another_tool(tmp_path):
    world = own_world(tmp_path, small=True, claude_record=True)
    said = ['Remove it: sinter.py uninstall --apply (a backup).',
            f'Change: {sinter_command("install --main <tool>")}',
            'sinter.py rollback --apply']
    assert main_tool.addressed(world.env, 'claude', said) == said
    record(world.env, 'codex')
    value(world, 'codex')
    assert main_tool.addressed(world.env, 'claude', said) == [
        'Remove it: sinter.py uninstall --harness claude --apply (a backup).', *said[1:]]


def test_machine_without_the_value_behaves_as_before_and_shows_the_choice(tmp_path):
    world = own_world(tmp_path, small=True, claude_record=True)
    record(world.env, 'codex')
    before = snapshot(world.home)
    code, out = world.run('status')
    assert code == 0 and out.startswith(config.RECORDED_NOTE.format(
        kind='A Codex', path=(world.home / '.codex/sinter/installed.json').as_posix(), tool='codex')), out
    assert f'Main tool: Claude Code. Also here: Codex. Change: {sinter_command("install --main <tool>")}' in out
    assert snapshot(world.home) == before


@pytest.mark.parametrize('argv', [('rollback', '--apply'), ('restore-stores',), ('clear-allow',), ('packs',),
                                  ('copy-plugins',), ('adopt', 'x'), ('keep-local', 'x')])
def test_no_other_command_runs_bare_on_codex(tmp_path, argv):
    world = own_world(tmp_path, small=True)
    record(world.env, 'codex')
    before = snapshot(world.home)
    assert world.run(*argv) == (1, config.NOT_FOR_CODEX.format(what=argv[0]) + '\n')
    assert snapshot(world.home) == before


def test_status_writes_nothing(tmp_path):
    world = own_world(tmp_path, small=True)
    assert by_name(world, '--apply')[0] == 0
    live(world, codex.AGENTS).write_text('mine', encoding='utf-8')
    before = snapshot(world.home)
    code, out = world.run('status')
    assert code == 1 and codex.AGENTS in out and out.rstrip().endswith('Check: FAIL') and 'uninstall' not in out, out
    assert snapshot(world.home) == before


def test_a_level_set_for_codex_holds_at_the_next_bare_install(tmp_path):
    world = own_world(tmp_path, small=True)
    assert by_name(world, '--apply')[0] == 0
    code, out = world.run('profile', '--tier', 'economy', '--apply', now=NOW)
    assert code == 0, out
    assert world.run('install', '--apply', now=NOW)[0] == 0
    data = json.loads(live(world, '.codex/sinter/installed.json').read_text(encoding='utf-8'))
    assert (data['machine'], data['level']) == ('codex-windows', 'economy')


def test_nothing_installed_and_nothing_said_asks_which_tool(tmp_path):
    world = own_world(tmp_path, small=True)
    before = snapshot(world.home)
    for more in ((), ('--apply',)):
        assert world.run('install', *more) == (1, main_tool.NOWHERE + '\n')
    assert snapshot(world.home) == before
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'install --machine home' in out, out


def test_a_command_that_ignores_the_main_tool_names_the_tool_it_works_on(tmp_path):
    world = own_world(tmp_path, small=True, claude_record=True)
    record(world.env, 'codex')
    assert not world.run('rollback')[1].startswith('rollback works on')
    value(world, 'codex')
    for name in main_tool.IGNORE_MAIN:
        assert main_tool.acts_on_lines(world.env, 'claude', name) == [
            f"{name} works on Claude Code's install; your main tool here is Codex, which has no {name} yet."]
    assert main_tool.acts_on_lines(world.env, 'claude', 'status') == []
    for argv in (('rollback',), ('adopt', 'x')):
        assert world.run(*argv)[1].startswith(f"{argv[0]} works on Claude Code's install; ")


def test_bare_uninstall_removes_the_main_tool_only(tmp_path):
    world = own_world(tmp_path, small=True)
    assert claude_install(world, '--machine', 'home', '--apply')[0] == 0
    before = snapshot(world.home)
    assert by_name(world, '--main', 'codex', '--apply')[0] == 0
    code, out = world.run('uninstall', now=NOW)
    assert code == 0 and 'Uninstall Sinter for Codex' in out, out
    code, out = world.run('uninstall', '--apply', now=NOW)
    assert code == 0 and out.splitlines()[-1].startswith('Uninstalled Sinter for Codex.'), out
    assert files_under(world.home / '.codex') == [] and not (world.home / '.sinter').exists()
    kept, was = ({name: data for name, data in each.items() if name.startswith('.claude/')
                  and not name.endswith(main_tool.MAIN_FILE)} for each in (snapshot(world.home), before))
    assert kept == was and '.claude/sinter/installed.json' in was


def account_world(tmp_path):
    """Claude Code's Sinter in `~/.claude-work` alone, Codex installed beside it, CLAUDE_CONFIG_DIR unset."""
    world = own_world(tmp_path, small=True)
    folder = world.home / '.claude-work'
    path = folder / 'sinter' / 'installed.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'machine': 'home', 'sinter': world.sinter.as_posix()}), encoding='utf-8')
    record(world.env, 'codex', {'machine': 'codex-windows', 'sinter': world.sinter.as_posix()})
    return world, folder


def test_one_account_folder_counts_and_nothing_goes_beside_it(tmp_path):
    world, folder = account_world(tmp_path)
    assert main_tool.recorded(world.env) == ['codex', 'claude'] and main_tool.bare(world.env) == 'codex'
    value(world, 'claude', '.claude-work')
    assert main_tool.bare(world.env) == 'claude'
    assert main_tool.status_lines(world.env)[0].startswith('Main tool: Claude Code. Also here: Codex. ')
    before = snapshot(world.home)
    for argv in (('install', '--main', 'claude', '--apply'), ('install', '--apply'), ('status',), ('uninstall', '--apply'),
                 ('install', '--harness', 'claude', '--machine', 'home', '--apply')):
        code, out = world.run(*argv, now=NOW)
        assert code == 1 and 'Set CLAUDE_CONFIG_DIR to that folder' in out and folder.as_posix() in out, (argv, out)
        assert 'install --harness claude' not in out, (argv, out)
    with pytest.raises(config.Refusal, match='CLAUDE_CONFIG_DIR'):
        update.harnesses(world.sinter, world.env)
    assert snapshot(world.home) == before and not world.claude.exists()
    value(world, 'codex', '.claude-work')
    assert main_tool.bare(world.env) == 'codex' and roots.work_root(world.env) == folder
    second = world.home / '.claude-two' / 'sinter' / 'installed.json'  # several: install_root's refusal, as before
    second.parent.mkdir(parents=True)
    second.write_text('{}', encoding='utf-8')
    assert main_tool.recorded(world.env) == ['codex']


def test_an_account_folder_never_takes_a_bare_command_from_antigravity(tmp_path):
    world, _ = account_world(tmp_path)
    (world.home / '.codex' / 'sinter' / 'installed.json').unlink()
    record(world.env, 'antigravity', {'machine': 'home', 'sinter': world.sinter.as_posix()})
    assert main_tool.bare(world.env) == config.select_harness(None, world.env).name == 'antigravity'


def test_claudes_chat_line_names_its_tool():
    found = {name: ['x'] if name == status.EDITED_HERE else [] for name in status.LISTS}
    assert status.brief(found).endswith('Run: sinter.py status --harness claude')
    assert status.brief(found, 'codex').endswith('Run: sinter.py status --harness codex')


def test_quiet_hook_line_survives_a_missing_launcher(tmp_path):
    """Through the system's shell, as Codex starts it: gone -> silence and exit 0; there -> the launcher's own answer."""
    folder = tmp_path / 'guard'
    folder.mkdir()
    script = folder / 'codex_hook.py'
    line = codex.quiet_command(antigravity.hook_command(
        sys.executable.replace('\\', '/'), script.as_posix(), isolated=True))

    def said(event, **more):
        payload = json.dumps({'hook_event_name': event, 'cwd': str(tmp_path), **more}).encode('utf-8')
        done = subprocess.run(line, shell=True, input=payload, capture_output=True, timeout=60)
        return done.returncode, done.stdout, done.stderr
    for event in codex.QUIET_EVENTS:
        assert said(event) == (0, b'', b'')
    script.write_bytes((ROOT / 'harness/codex/codex_hook.py').read_bytes())
    for event in codex.QUIET_EVENTS:
        assert said(event) == (0, b'', b'')
    code, out, _ = said('SessionStart')
    assert code == 0 and out.startswith(b'Sinter')
    code, out, _ = said('PreToolUse', tool_input={'cmd': 'ls'})  # its folder found through __file__: no guard there
    assert code == 0 and b'codex_guard.py could not run' in out
    script.write_text('import sys\nprint(sys.argv, __name__, __file__)\nsys.exit(3)\n', encoding='utf-8')
    code, out, _ = said('Stop')
    assert code == 3 and out.decode().split() == [repr([script.as_posix()]), '__main__', script.as_posix()]


@pytest.fixture
def repos(tmp_path):
    (tmp_path / 'repos').mkdir()
    return Repos(tmp_path / 'repos')


def updated(clone, codes=None):
    ran = []

    def install(folder, harness, env):
        ran.append(harness)
        return (codes or {}).get(harness, 0)
    return update_move.apply(clone, environment(), run_install=install, now=lambda: NOW), ran


def test_update_reinstalls_codex(repos, tmp_path, capsys):
    clone = repos.clone()
    write_record(clone)
    write_record(clone, config.CODEX)
    assert updated(clone) == (0, ['claude', 'codex'])
    (tmp_path / 'home' / '.claude' / 'sinter' / main_tool.MAIN_FILE).write_text('codex', encoding='utf-8')
    assert updated(clone, {'codex': 3}) == (1, ['claude', 'codex'])  # Codex runs Claude Code's scripts
    assert update.INSTALL_FAILED.format(
        name='Codex', command=sinter_command('install --harness codex --apply')) in capsys.readouterr().out


def test_update_makes_no_claude_folder(repos, tmp_path, capsys):
    clone = repos.clone()
    write_record(clone, config.CODEX)
    record(environment() | {'USERPROFILE': str(tmp_path / 'home')}, config.CODEX,
           {'machine': 'x', 'sinter': clone.as_posix()})
    own = tmp_path / 'home' / '.sinter' / 'sinter'
    own.mkdir(parents=True)
    (own / 'installed.json').write_text('{}', encoding='utf-8')
    repos.commit('second')
    assert updated(clone) == (0, ['codex'])
    assert update_check.check(clone, environment(), NOW) == 0 and (own / 'update-check.json').is_file()
    assert not (tmp_path / 'home' / '.claude').exists()


def test_update_refuses_another_clone(repos, tmp_path, capsys):
    record(environment(), config.CODEX, {'machine': 'x', 'sinter': (tmp_path / 'elsewhere').as_posix()})
    assert updated(repos.clone()) == (1, []) and 'Sinter for Codex here was installed from' in capsys.readouterr().out


def test_check_names_what_is_missing(tmp_path):
    world = own_world(tmp_path, small=True)

    def check():
        done = through_run(world, tmp_path, codex_texts.BUILT_IN_CHECK)
        return done.returncode, done.stdout
    alone = live(world, codex.RUN_ID)
    alone.parent.mkdir(parents=True)
    alone.write_bytes((ROOT / 'harness/codex/run.py').read_bytes())
    code, out = check()
    assert code == 1 and 'No install record' in out and out.rstrip().endswith('Files: FAILED'), out
    assert ' sinter.py install --harness codex (then' in out  # no record, so no clone to name
    alone.unlink()
    assert by_name(world, '--apply')[0] == 0
    before = snapshot(world.home)
    code, out = check()
    assert code == 0 and out.rstrip().endswith('Files: pass') and snapshot(world.home) == before, out
    live(world, codex.AGENTS).write_text('mine', encoding='utf-8')
    live(world, '.sinter/skills/knowledge/knowledge.py').unlink()
    code, out = check()
    assert code == 1 and f'Changed since the install: ~/{codex.AGENTS}' in out and 'Missing script: ' in out, out
    assert f'"{world.sinter.as_posix()}/sinter.py" install --harness codex (then' in out, out
    live(world, '.codex/sinter/installed.json').write_text('{', encoding='utf-8')
    code, out = check()
    assert code == 1 and 'Cannot read the install record' in out, out
