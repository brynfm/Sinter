"""VS Code extensions (j293): install's step that checks a machine's needed extensions (`vscode_extensions` in
machines/<name>.json) against VS Code's list, installs what is missing, updates Sinter's own, and lists extras, removing
one only when the user names it (`--remove-extension`)."""
import json
import os
import shlex
import subprocess
from pathlib import Path

import pytest

from helpers import ROOT, World
from sinterlib import config, extensions, migrate_plan, placeholders, process, publish_checks
from sinterlib.old_names import NEW_ENV_PREFIX, OLD_EXTENSION, OLD_RETIRED_EXTENSIONS


def test_a_local_list_with_a_bad_vscode_extensions_names_its_own_file(tmp_path):
    from types import SimpleNamespace
    from sinterlib import config
    path = tmp_path / 'machine.local.json'
    ctx = SimpleNamespace(machine={'vscode_extensions': 'oops'}, machine_name=config.LOCAL, machine_path=path,
                          sinter=tmp_path / 'sinter', values={'home': str(tmp_path)})
    with pytest.raises(config.Refusal) as refused:
        extensions.plan(ctx)
    assert path.as_posix() in str(refused.value) and 'machines/' not in str(refused.value)


def machine(world, needed=('anthropic.claude-code', 'mechatroner.rainbow-csv')):
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one'], 'vscode_extensions': list(needed)})


def vscode(world, **installed):
    """VS Code's own list of installed extensions, id -> version."""
    entries = [{'identifier': {'id': name}, 'version': version, 'relativeLocation': f'{name}-{version}'}
               for name, version in installed.items()]
    path = world.home / '.vscode' / 'extensions' / 'extensions.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries), encoding='utf-8')


def board(world, version):
    world.sinter_file('mods/sinter-extension/package.json', json.dumps({'name': 'sinter', 'version': version}))


class Calls:
    """Stands in for VS Code's command line and the board's installer: records each command and its timeout, answers
    `codes`."""
    def __init__(self, codes=None):
        self.commands, self.timeouts, self.codes = [], [], codes or {}

    def __call__(self, command, timeout=None):
        self.commands.append(command)
        self.timeouts.append(timeout)
        return self.codes.get(command[-1], 0)


def fake(monkeypatch, calls):
    monkeypatch.setattr(extensions, 'run_command', calls)
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: 'code')


def test_skip_editor_extensions_is_per_install_and_cannot_prove_a_partial_kit(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world)
    vscode(world)
    from sinterlib import pi_session, proven
    seen = []
    real_pi = pi_session.install_lines

    def pi_step(ctx, items, apply):
        seen.append(apply)
        return real_pi(ctx, items, apply)

    def unexpected(*args, **kwargs):
        pytest.fail('A separate editor install must not consult the editor, change it or move good')

    with monkeypatch.context() as isolated:
        isolated.setattr(extensions, 'plan', unexpected)
        isolated.setattr(extensions, 'apply', unexpected)
        isolated.setattr(proven, 'prove', unexpected)
        isolated.setattr(pi_session, 'install_lines', pi_step)
        args = ('install', '--machine', 'home', '--skip-editor-extensions')
        code, plan = world.run(*args)
        assert code == 0 and 'Write it: sinter.py install --machine home --skip-editor-extensions --apply' in plan
        assert 'Editor extensions left unchanged' in plan
        code, report = world.run(*args, '--apply')
        assert code == 0 and 'Editor extensions left unchanged' in report and 'Check: pass' in report
        assert seen == [False, True]
    code, plan = world.run('install')
    assert code == 0 and 'install  VS Code anthropic.claude-code' in plan
    assert '--skip-editor-extensions' not in plan


def test_skip_editor_extensions_rejects_a_removal_before_writes(tmp_path):
    world = World(tmp_path)
    machine(world)
    vscode(world, **{'ms-python.python': '1.0'})
    code, report = world.run('install', '--machine', 'home', '--skip-editor-extensions', '--apply',
                             '--remove-extension', 'ms-python.python')
    assert code != 0 and 'cannot be combined' in report
    assert not (world.claude / 'sinter' / 'installed.json').exists()


def test_a_machine_with_no_list_has_no_extension_step(tmp_path):
    world = World(tmp_path)
    vscode(world, **{'ms-python.python': '1.0'})
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'VS Code' not in out


def test_the_plan_installs_a_missing_one_and_lists_an_extra_without_removing_it(tmp_path):
    world = World(tmp_path)
    machine(world)
    vscode(world, **{'mechatroner.rainbow-csv': '3.24.1', 'ms-python.python': '2026.10.0'})
    code, out = world.run('install', '--machine', 'home')
    assert code == 0
    assert '  install  VS Code anthropic.claude-code' in out
    assert ('  extra    VS Code ms-python.python: not needed here; remove it on your yes: --apply --remove-extension '
            'ms-python.python') in out
    assert 'rainbow-csv' not in out.replace('1 of 2 VS Code extensions', '')
    assert '  same     1 of 2 VS Code extensions needed here' in out
    assert 'Write it: sinter.py install --machine home --apply' in out  # files the same, an extension to install


def test_ids_match_whatever_their_case(tmp_path):
    world = World(tmp_path)
    machine(world, needed=('Anthropic.Claude-Code',))
    vscode(world, **{'anthropic.claude-code': '2.1.301'})
    out = world.run('install', '--machine', 'home')[1]
    assert 'install  VS Code' not in out and 'extra' not in out
    assert '  same     1 of 1 VS Code extensions needed here' in out


def test_sinters_own_extension_older_than_sinters_is_updated_and_a_newer_one_left(tmp_path):
    world = World(tmp_path)
    machine(world, needed=('sinter.sinter',))
    board(world, '1.0.0')
    vscode(world, **{'sinter.sinter': '0.9.2'})
    assert '  update   VS Code sinter.sinter (0.9.2 here; Sinter has 1.0.0)' in world.run('install', '--machine', 'home')[1]
    vscode(world, **{'sinter.sinter': '1.1.0'})
    assert 'update' not in world.run('install', '--machine', 'home')[1]


def test_no_vscode_here_says_so_and_skips(tmp_path):
    world = World(tmp_path)
    machine(world)
    out = world.run('install', '--machine', 'home')[1]
    assert '  VS Code: no list of installed extensions here' in out and 'install  VS Code' not in out


def test_a_remote_hosts_list_counts_when_vscode_has_none_here(tmp_path):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    path = world.home / '.vscode-server' / 'extensions' / 'extensions.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps([{'identifier': {'id': 'anthropic.claude-code'}, 'version': '2.1.301'}]),
                    encoding='utf-8')
    assert 'install  VS Code' not in world.run('install', '--machine', 'home')[1]


def test_apply_installs_from_the_marketplace_and_sinters_own_through_its_installer(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world)
    calls = Calls()
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    installer = str(world.sinter / 'mods' / 'sinter-extension' / 'install.py')
    assert code == 0
    assert calls.commands == [['code', '--install-extension', 'anthropic.claude-code'],
                              ['python', installer, '--part', 'both', '--retired-done', '--code', 'code']]  # fonts too
    assert 'Installed VS Code anthropic.claude-code' in out and 'Reload each VS Code window' in out


def test_apply_removes_an_extra_only_when_named(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world, **{'anthropic.claude-code': '2.1.301', 'ms-python.python': '1.0', 'ms-vscode.cpptools': '1.0'})
    calls = Calls()
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and calls.commands == []
    code, out = world.run('install', '--machine', 'home', '--apply', '--remove-extension', 'MS-Python.Python')
    assert code == 0 and calls.commands == [['code', '--uninstall-extension', 'ms-python.python']]
    assert 'Removed VS Code ms-python.python' in out


def test_removing_one_that_is_no_extra_is_refused_before_anything_is_written(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world, **{'anthropic.claude-code': '2.1.301'})
    calls = Calls()
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply', '--remove-extension', 'anthropic.claude-code')
    assert code == 1 and 'Not an extra VS Code extension here: anthropic.claude-code' in out
    assert calls.commands == [] and not (world.claude / 'sinter').exists()
    code, out = world.run('install', '--machine', 'home', '--remove-extension', 'ms-python.python')
    assert code == 1 and '--remove-extension goes with --apply.' in out


def test_a_failed_install_of_sinters_own_says_so_and_exits_1(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('sinter.sinter',))
    board(world, '1.0.0')
    vscode(world)
    fake(monkeypatch, Calls(codes={'code': 3}))  # the installer's command ends `--code code`
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 1 and 'VS Code could not install sinter.sinter (exit 3).' in out and 'removed' not in out
    # j172 review M3: an unattended caller reads the last line, so the failed step is a cause of Check: FAIL
    assert out.splitlines()[-2:] == ['Extensions: a step above failed (its line says which).', 'Check: FAIL']


def test_a_marketplace_extension_that_fails_is_a_line_and_exit_0(tmp_path, monkeypatch):
    # j48 spec 2b: Open VSX without it, or egress blocked: an unattended install carries on.
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world)
    fake(monkeypatch, Calls(codes={'anthropic.claude-code': 3}))
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0
    assert ('Could not install anthropic.claude-code in VS Code: install it there by hand (Sinter carries on).'
            in out)


def test_marketplace_installs_use_the_short_timeout(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world)
    real = extensions.run_command
    calls = Calls()
    fake(monkeypatch, calls)
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    assert calls.timeouts == [extensions.MARKETPLACE_TIMEOUT_SECONDS, extensions.INSTALL_TIMEOUT_SECONDS]
    assert extensions.MARKETPLACE_TIMEOUT_SECONDS == 120
    seen = []
    monkeypatch.setattr(extensions, 'run_bounded',
                        lambda command, **kwargs: seen.append(kwargs['timeout']) or process.Ran(0, '', ''))
    assert real(['code'], 120) == 0 and seen == [120]


def test_no_command_line_names_the_commands_to_run_and_exits_0(tmp_path, monkeypatch):
    # j48 spec 2a: no editor command line here (a headless host, VS Code Remote): the plan line, and install carries on.
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world)
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: None)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and "VS Code's command line (`code`) was not found" in out
    assert 'code --install-extension anthropic.claude-code' in out


def test_every_machine_needs_claude_code_and_sinter():
    # spec D6: one package, sinter.sinter, on every machine; the retired two never listed again.
    for path in sorted((ROOT / 'machines').glob('*.json')):
        machine = json.loads(path.read_text(encoding='utf-8'))
        if machine.get('install') == 'files':  # j131 cloud: no VS Code there, so no extension list at all
            assert 'vscode_extensions' not in machine, path.name
            continue
        needed = {name.lower() for name in machine['vscode_extensions']}
        assert {'anthropic.claude-code', 'sinter.sinter'} <= needed, path.name
        assert not needed & {'cide.claude-board', 'cide.cide-look'}, path.name


def test_the_sandbox_linux_list_is_remote_and_reads_the_claude_folder():
    # CIDE #4: no Node for playwright's MCP server; blockReadsOutsideWorkingDirectories there. j104: its projects
    # folder and scratch folder (CIDE #15) are the machine's own: its local list, not the kind list.
    machine = json.loads((ROOT / 'machines' / 'linux-sandbox.json').read_text(encoding='utf-8'))
    assert machine['remote'] is True and 'root' not in machine
    assert machine['settings']['enabledPlugins']['playwright@claude-plugins-official'] is False
    assert machine['settings']['permissions']['additionalDirectories'] == ['{claude}']
    # Security unit 7 F1: {claude} is a working folder, so the Read tool could open the login file.
    assert machine['settings']['permissions']['deny'] == ['Read(~/.claude/.credentials.json)', 'Read(~/.claude/history*)',
                                                          'Read(~/.claude-accounts/*/.credentials*)',
                                                          'Read(~/.claude-accounts/*/history*)',
                                                          'Read(~/.claude-accounts/*/.claude.json*)',
                                                          'Read(~/.claude-accounts/*/backups/**)',
                                                          'Read(~/.claude-*/.credentials*)',
                                                          'Read(~/.claude-*/history*)',
                                                          'Read(~/.claude-*/.claude.json*)',
                                                          'Read(~/.claude-*/backups/**)',
                                                          'Read({pi_state_rule}/private/**)',
                                                          'Read(~/.pi/agent/sessions/**)',
                                                          'Read({handoff_rule}/**)',
                                                          'Edit({high_water_rule}/**)']


CREDENTIAL_DENY = ['Read(~/.claude/.credentials.json)', 'Read(~/.claude/history*)']


@pytest.mark.parametrize('path', sorted((ROOT / 'machines').glob('*.json')), ids=lambda path: path.name)
def test_every_machine_list_denies_reading_the_login_file(path):
    # j406 D1/D2: README says setup never reads login or credential files; a new machine list cannot drop the deny.
    # `~` form: the rule follows the default config folder only; a moved CLAUDE_CONFIG_DIR is not covered (j406 M1).
    machine = json.loads(path.read_text(encoding='utf-8'))
    if machine.get('install') == 'files':  # j131 cloud: writes no settings at all; no login file there (env token)
        assert machine['settings'] == {}, path.name
        return
    deny = machine['settings'].get('permissions', {}).get('deny', [])
    assert set(CREDENTIAL_DENY) <= set(deny), path.name


# -- j277 T18: Pi's private run folder (D23). T12's gate refuses every private run until the installed settings
# deny Read on {pi_state}/private; the rule form ({pi_state_rule}) is what Claude Code matches (PF15).

def private_runs():
    return publish_checks._skill_module('sessions_pi_private')  # the T3 loader: one module object


def settings_machines():
    for path in sorted((ROOT / 'machines').glob('*.json')):
        machine = json.loads(path.read_text(encoding='utf-8'))
        if machine.get('install') != 'files':  # j131 cloud writes no settings
            yield path, machine


@pytest.mark.parametrize('path', [path for path, _ in settings_machines()], ids=lambda path: path.name)
def test_every_settings_machine_denies_private_run_folder(path):
    machine = json.loads(path.read_text(encoding='utf-8'))
    assert private_runs().RUN_FOLDER_DENY in machine['settings']['permissions']['deny'], path.name


@pytest.mark.parametrize('outside_home', [False, True], ids=['home-relative', 'outside-home'])
def test_the_installed_deny_line_satisfies_the_private_run_gate(tmp_path, monkeypatch, outside_home):
    world = World(tmp_path)
    if outside_home:
        world.env[NEW_ENV_PREFIX + migrate_plan.PI_STATE_SETTING] = str(tmp_path / 'elsewhere' / 'pi')
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: world.home))  # the gate's home = the install's
    values = config.load(world.sinter, world.env, 'home').values
    state = migrate_plan.pi_state(world.env)
    for path, machine in settings_machines():
        deny = config.expand(machine['settings']['permissions']['deny'], values)
        settings = tmp_path / f'{path.stem}.settings.json'
        settings.write_text(json.dumps({'permissions': {'deny': deny}}), encoding='utf-8')
        assert private_runs().run_folder_denied(settings, state), (path.name, deny)
        assert private_runs().deny_line(state) in deny, path.name


def test_pi_state_rule_placeholder_expands(tmp_path):
    world = World(tmp_path)
    local = world.home / 'local'
    if os.name == 'nt':
        world.env['LOCALAPPDATA'] = str(local)
    else:
        local = world.home / '.local' / 'state'
    values = config.load(world.sinter, world.env, 'home').values
    rule = (local / 'sinter' / 'pi').relative_to(world.home).as_posix()
    assert values['pi_state_rule'] == placeholders.pi_state_rule_value(world.env) == '~/' + rule
    assert config.expand('Read({pi_state_rule}/private/**)', values) == f'Read(~/{rule}/private/**)'
    world.env[NEW_ENV_PREFIX + migrate_plan.PI_STATE_SETTING] = str(tmp_path / 'elsewhere' / 'pi')
    absolute = (tmp_path / 'elsewhere' / 'pi').as_posix()
    expected = '//' + absolute[0].lower() + absolute[2:] if os.name == 'nt' else '/' + absolute
    assert placeholders.pi_state_rule_value(world.env) == expected


RULE_CASES = [('{home}/AppData/Local/sinter/pi', '{home}'), ('{home}', '{home}'), ('{other}/pi', '{home}')]
DRIVE_CASES = [('c:/Users/x/AppData/pi', 'C:/Users/x'), ('C:/Users/x/pi', 'c:/Users/x'), ('D:/pi', 'C:/Users/x'),
               ('d:/Pi/State', 'C:/Users/x'), ('C:/Users/xy/pi', 'C:/Users/x')]


@pytest.mark.parametrize('state, home', RULE_CASES + (DRIVE_CASES if os.name == 'nt' else []))
def test_the_placeholder_rule_agrees_with_the_gates_rule(tmp_path, monkeypatch, state, home):
    # sinterlib may not import skills/ code: two implementations of one rule form, pinned equal here
    fill = {'{home}': (tmp_path / 'home').as_posix(), '{other}': (tmp_path / 'other').as_posix()}
    for name, text in fill.items():
        state, home = state.replace(name, text), home.replace(name, text)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: Path(home)))
    assert placeholders.rule_form(Path(state), Path(home)) == private_runs().pi_state_rule(Path(state))


def test_config_reexports_placeholders():
    assert config.expand is placeholders.expand and config.unexpand is placeholders.unexpand
    assert config.PATH_PLACEHOLDERS is placeholders.PATH_PLACEHOLDERS


def test_unexpand_never_writes_the_rule_placeholder():
    # expand-only: a rule form is no path, and a pi state at the home folder itself would be `~`
    assert 'pi_state_rule' not in placeholders.PATH_PLACEHOLDERS
    values = {'home': 'C:/Users/x', 'pi_state_rule': '~'}
    assert config.unexpand('Read(~/.claude/x)', values) == 'Read(~/.claude/x)'


def test_unexpand_maps_the_expanded_run_folder_line_back_whole_items_only():
    # T18 review M2: adopt of permissions.deny writes the machine line, never this machine's expanded folder
    values = {'home': 'C:/Users/x', 'pi_state_rule': '~/AppData/Local/sinter/pi'}
    line = config.expand(placeholders.RUN_FOLDER_DENY, values)
    deny = ['Read(~/.claude/.credentials.json)', line, line + ' ', 'X' + line]
    assert config.unexpand(deny, values) == ['Read(~/.claude/.credentials.json)', placeholders.RUN_FOLDER_DENY,
                                             line + ' ', 'X' + line]
    assert placeholders.RUN_FOLDER_DENY == private_runs().RUN_FOLDER_DENY


def test_the_settings_legend_explains_the_rule_placeholder():
    # T18 review M3
    text = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
    assert '`{pi_state_rule}`' in text.split('| Key | Value | Lists | Why |')[0].rsplit('### Settings', 1)[1]


def test_linux_machine_list_is_the_sandbox_list_without_the_sandbox():
    # j48 spec 1: a headless Linux host (Coder, Remote-SSH, WSL) with the sandbox opt-in (install --sandbox).
    linux = json.loads((ROOT / 'machines' / 'linux.json').read_text(encoding='utf-8'))
    expected = json.loads((ROOT / 'machines' / 'linux-sandbox.json').read_text(encoding='utf-8'))
    expected['rules'].remove('sandbox')
    expected['skills'].remove('redesign-page')  # review A-F11: one project's Dash GUI skill
    assert set(linux['settings'].pop('hooks')) == {'WorktreeCreate', 'WorktreeRemove'}  # j188: not on the sandbox list
    assert linux == expected
    assert linux['vscode_extensions'] == ['anthropic.claude-code', 'sinter.sinter']


# -- CIDE j397: on a remote host (VS Code Remote) the look goes on the computer whose window you look at, and an
# install there never put it anywhere or said so: the theme never showed

def remote_host(world, marked=True, needed=('anthropic.claude-code', 'sinter.sinter')):
    """A remote host's machine list (`"remote": true` unless `marked` is False) and VS Code Server's list there."""
    world.machine({'root': '/data', 'skills': [], 'rules': ['one'], 'vscode_extensions': list(needed),
                   **({'remote': True} if marked else {})})
    path = world.home / '.vscode-server' / 'extensions' / 'extensions.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps([{'identifier': {'id': 'anthropic.claude-code'}, 'version': '2.1.301'}]),
                    encoding='utf-8')


def test_a_remote_hosts_plan_says_where_the_look_goes(tmp_path):
    world = World(tmp_path)
    remote_host(world)
    out = world.run('install', '--machine', 'home')[1]
    assert f'  look     {extensions.LOOK_ELSEWHERE}' in out
    assert 'python mods/sinter-extension/install.py' in extensions.LOOK_ELSEWHERE
    assert 'whose VS Code window you look at' in extensions.LOOK_ELSEWHERE
    assert 'Reload Window' in extensions.LOOK_ELSEWHERE


def test_a_host_with_only_vscode_servers_list_is_remote_unmarked(tmp_path):
    world = World(tmp_path)
    remote_host(world, marked=False)
    assert extensions.LOOK_ELSEWHERE in world.run('install', '--machine', 'home')[1]


def test_a_marked_remote_host_with_no_list_yet_still_says_where_the_look_goes(tmp_path):
    world = World(tmp_path)
    world.machine({'root': '/data', 'skills': [], 'rules': ['one'], 'remote': True,
                   'vscode_extensions': ['anthropic.claude-code']})
    out = world.run('install', '--machine', 'home')[1]
    assert '  VS Code: no list of installed extensions here' in out and extensions.LOOK_ELSEWHERE in out


def test_a_machine_with_vscode_here_says_nothing_of_the_look_elsewhere(tmp_path):
    world = World(tmp_path)
    machine(world)
    vscode(world, **{'anthropic.claude-code': '2.1.301', 'mechatroner.rainbow-csv': '3.24.1'})
    assert extensions.LOOK_ELSEWHERE not in world.run('install', '--machine', 'home')[1]


def test_apply_on_a_remote_host_ends_with_where_the_look_goes(tmp_path, monkeypatch):
    world = World(tmp_path)
    remote_host(world)
    board(world, '1.0.0')
    calls = Calls()
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and 'Installed VS Code sinter.sinter' in out
    assert calls.commands[-1][2:4] == ['--part', 'board']  # a remote host: no fonts there
    assert out.rstrip().splitlines()[-2:] == [extensions.LOOK_ELSEWHERE, 'Check: pass']  # j172 D1: check line last


# -- j48 spec 3: each editor's list with its own command line: VS Code (`.vscode`, or VS Code Server's `.vscode-server`)
# through `code`, code-server (`.local/share/code-server`) through `code-server`

def code_server(world, **installed):
    """code-server's list of installed extensions, id -> version."""
    entries = [{'identifier': {'id': name}, 'version': version} for name, version in installed.items()]
    path = world.home / '.local' / 'share' / 'code-server' / 'extensions' / 'extensions.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries), encoding='utf-8')


def clis(monkeypatch, calls, code='code', server='code-server'):
    monkeypatch.setattr(extensions, 'run_command', calls)
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: code)
    monkeypatch.setattr(extensions, 'code_server_command', lambda **kwargs: server)


class Stat:
    """Stands in for os.lstat and os.path.realpath on the /tmp code-server: path -> (owner uid, mode); a path not listed
    is missing; `links` maps a path to where it resolves (default: itself)."""
    def __init__(self, changed=None, links=None):
        self.entries = {extensions.TMP_CODE_SERVER: (1000, 0o100755), '/tmp/code-server/bin': (1000, 0o040755),
                        '/tmp/code-server': (1000, 0o040755), **(changed or {})}
        self.links = links or {}

    def __call__(self, path):
        if str(path) not in self.entries:
            raise FileNotFoundError(path)
        uid, mode = self.entries[str(path)]
        return type('Stat', (), {'st_uid': uid, 'st_mode': mode})

    def realpath(self, path):
        return self.links.get(str(path), str(path))


CODER = {'CODER': 'true'}


def trusted(stat, env=None, uid=1000) -> bool:
    return extensions.safe_tmp_binary(extensions.TMP_CODE_SERVER, CODER if env is None else env, stat=stat, uid=uid,
                                      realpath=stat.realpath)


def test_code_server_list_installs_through_code_server(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('mechatroner.rainbow-csv', 'sinter.sinter'))
    board(world, '1.0.0')
    code_server(world)
    calls = Calls()
    clis(monkeypatch, calls)
    out = world.run('install', '--machine', 'home')[1]
    assert '  install  code-server mechatroner.rainbow-csv' in out
    assert '  same     0 of 2 code-server extensions needed here' in out and 'VS Code' not in out
    code, out = world.run('install', '--machine', 'home', '--apply')
    installer = str(world.sinter / 'mods' / 'sinter-extension' / 'install.py')
    assert code == 0
    assert calls.commands == [['code-server', '--install-extension', 'mechatroner.rainbow-csv'],
                              ['python', installer, '--part', 'board', '--retired-done', '--code', 'code-server']]
    assert 'Installed code-server mechatroner.rainbow-csv' in out and 'Installed code-server sinter.sinter' in out
    assert 'Reload each code-server window to start or stop them.' in out


def test_both_lists_each_use_their_own_cli(tmp_path, monkeypatch):
    # Review focus 2: VS Code Server's list and code-server's on one host: each installs through its own command line.
    world = World(tmp_path)
    remote_host(world, needed=('anthropic.claude-code', 'mechatroner.rainbow-csv'))  # its list holds claude-code
    code_server(world, **{'mechatroner.rainbow-csv': '3.24.1'})
    calls = Calls()
    clis(monkeypatch, calls, code='/remote/code', server='/coder/code-server')
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0
    assert calls.commands == [['/remote/code', '--install-extension', 'mechatroner.rainbow-csv'],
                              ['/coder/code-server', '--install-extension', 'anthropic.claude-code@2.1.319']]
    assert 'Installed VS Code mechatroner.rainbow-csv' in out and 'Installed code-server anthropic.claude-code' in out


def test_fresh_code_server_without_a_list_still_gets_extensions(tmp_path, monkeypatch):
    # Coder's first start: code-server writes its list only once an extension is in.
    world = World(tmp_path)
    machine(world, needed=('mechatroner.rainbow-csv',))
    calls = Calls()
    clis(monkeypatch, calls)
    out = world.run('install', '--machine', 'home')[1]
    assert '  install  code-server mechatroner.rainbow-csv' in out
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and calls.commands == [['code-server', '--install-extension', 'mechatroner.rainbow-csv']]


def test_code_server_is_found_on_path_then_local_bin_then_tmp(tmp_path, monkeypatch):
    home, on_path = tmp_path / 'home', tmp_path / 'bin'
    on_path.mkdir()
    monkeypatch.setattr(extensions, 'safe_tmp_binary', lambda path, env, **kwargs: 'CODER' in env)
    assert extensions.code_server_command(env={'PATH': str(on_path)}, home=home) is None
    assert extensions.code_server_command(env={'PATH': str(on_path), **CODER}, home=home) == extensions.TMP_CODE_SERVER
    local = home / '.local' / 'bin' / 'code-server'
    local.parent.mkdir(parents=True)
    local.write_text('', encoding='utf-8')
    assert extensions.code_server_command(env={'PATH': str(on_path), **CODER}, home=home) == str(local)
    monkeypatch.setattr(extensions.shutil, 'which', lambda name, path=None: str(on_path / name)
                        if path == str(on_path) and name == 'code-server' else None)
    found = extensions.code_server_command(env={'PATH': str(on_path), **CODER}, home=home)
    assert found == str(on_path / 'code-server')


def test_tmp_code_server_needs_coder_env():
    # Review focus 3: /tmp is anyone's; only inside a Coder workspace is a code-server there the workspace's own.
    assert trusted(Stat()) is True
    assert trusted(Stat(), env={}) is False
    assert trusted(Stat(), uid=None) is False  # Windows


def test_tmp_code_server_refused_when_world_or_group_writable():
    tmp = extensions.TMP_CODE_SERVER
    for changed in ({tmp: (1000, 0o100777)}, {tmp: (1000, 0o100775)}, {tmp: (1000, 0o100757)},
                    {'/tmp/code-server': (1000, 0o040777)}, {'/tmp/code-server/bin': (1000, 0o040775)},
                    {'/tmp/code-server/bin': (1000, 0o040757)}):
        assert trusted(Stat(changed)) is False, changed


def test_tmp_code_server_refused_when_another_user_owns_it():
    tmp = extensions.TMP_CODE_SERVER
    for changed in ({tmp: (0, 0o100755)}, {'/tmp/code-server': (1001, 0o040755)},
                    {'/tmp/code-server/bin': (0, 0o040755)}):
        assert trusted(Stat(changed)) is False, changed
    missing = Stat()
    del missing.entries[tmp]
    assert trusted(missing) is False
    assert trusted(Stat({tmp: (1000, 0o040755)})) is False  # a folder


def test_tmp_code_server_follows_its_symlink_and_checks_the_real_folders():
    # Ledger T2-M1: the standalone install's bin/code-server is a symlink into lib/; each real folder up to
    # /tmp/code-server is checked too, and a target outside /tmp/code-server is refused.
    tmp, real = extensions.TMP_CODE_SERVER, '/tmp/code-server/lib/code-server-4.0.0/bin/code-server'
    tree = {tmp: (1000, 0o120777), real: (1000, 0o100755),
            '/tmp/code-server/lib/code-server-4.0.0/bin': (1000, 0o040755),
            '/tmp/code-server/lib/code-server-4.0.0': (1000, 0o040755), '/tmp/code-server/lib': (1000, 0o040755)}
    assert trusted(Stat(tree, links={tmp: real})) is True
    assert trusted(Stat({**tree, '/tmp/code-server/lib': (1000, 0o040777)}, links={tmp: real})) is False
    assert trusted(Stat({**tree, '/tmp/code-server/lib/code-server-4.0.0': (0, 0o040755)}, links={tmp: real})) is False
    assert trusted(Stat({**tree, '/tmp/evil/code-server': (1000, 0o100755), '/tmp/evil': (1000, 0o040755)},
                        links={tmp: '/tmp/evil/code-server'})) is False
    assert trusted(Stat({'/tmp/code-server/bin': (1000, 0o120777)})) is False  # a folder on the way is a symlink


def test_claude_code_on_code_server_is_pinned(tmp_path, monkeypatch):
    # Open VSX: exact id under the verified Anthropic namespace, the version in one place.
    assert extensions.CLAUDE_CODE_OPEN_VSX_VERSION == '2.1.319'
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    code_server(world)
    calls = Calls()
    clis(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and calls.commands == [['code-server', '--install-extension', 'anthropic.claude-code@2.1.319']]
    assert calls.timeouts == [extensions.MARKETPLACE_TIMEOUT_SECONDS]
    assert 'Installed code-server anthropic.claude-code' in out
    calls.codes = {'anthropic.claude-code@2.1.319': 3}
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0
    assert ('Could not install anthropic.claude-code in code-server: install it there by hand (Sinter carries on).'
            in out)


def test_remove_extension_removes_from_every_editor(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world, **{'anthropic.claude-code': '2.1.301', 'ms-python.python': '1.0'})
    code_server(world, **{'anthropic.claude-code': '2.1.319', 'ms-python.python': '1.0', 'redhat.java': '1.0'})
    calls = Calls()
    clis(monkeypatch, calls)
    out = world.run('install', '--machine', 'home')[1]
    assert ('  extra    code-server redhat.java: not needed here; remove it on your yes: --apply --remove-extension '
            'redhat.java') in out
    code, out = world.run('install', '--machine', 'home', '--apply', '--remove-extension', 'ms-python.python')
    assert code == 0 and calls.commands == [['code', '--uninstall-extension', 'ms-python.python'],
                                            ['code-server', '--uninstall-extension', 'ms-python.python']]
    assert 'Removed VS Code ms-python.python' in out and 'Removed code-server ms-python.python' in out
    calls.commands.clear()
    code, out = world.run('install', '--machine', 'home', '--apply', '--remove-extension', 'redhat.java')
    assert code == 0 and calls.commands == [['code-server', '--uninstall-extension', 'redhat.java']]


def test_no_editor_at_all_says_extensions_skipped(tmp_path, monkeypatch):
    # j48 spec 2a: Coder's first start before code-server is in: install carries on.
    world = World(tmp_path)
    machine(world)
    calls = Calls()
    clis(monkeypatch, calls, server=None)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and calls.commands == []
    assert 'No VS Code or code-server here: extensions skipped.' in out


# -- j48 final fix pass (ledger T1-M2, T1-M4 = T2-M5, T2-M3, T2-M4)

def test_a_named_removal_that_fails_says_so_and_exits_1(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world, **{'anthropic.claude-code': '2.1.301', 'ms-python.python': '1.0'})
    fake(monkeypatch, Calls(codes={'ms-python.python': 2}))
    code, out = world.run('install', '--machine', 'home', '--apply', '--remove-extension', 'ms-python.python')
    assert code == 1 and 'VS Code could not remove ms-python.python (exit 2).' in out
    assert 'Reload' not in out  # nothing changed in VS Code


def test_a_named_removal_with_no_command_line_names_the_uninstall_and_exits_0(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world, **{'anthropic.claude-code': '2.1.301', 'ms-python.python': '1.0'})
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: None)
    code, out = world.run('install', '--machine', 'home', '--apply', '--remove-extension', 'ms-python.python')
    assert code == 0 and "VS Code's command line (`code`) was not found" in out
    assert 'code --uninstall-extension ms-python.python' in out


def test_code_server_without_a_command_line_names_its_own_commands_and_exits_0(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    code_server(world, **{'redhat.java': '1.0'})
    calls = Calls()
    clis(monkeypatch, calls, server=None)
    code, out = world.run('install', '--machine', 'home', '--apply', '--remove-extension', 'redhat.java')
    assert code == 0 and calls.commands == []
    assert "code-server's command line was not found" in out
    assert 'code-server --install-extension anthropic.claude-code@2.1.319' in out
    assert 'python mods/sinter-extension/install.py --part board --code code-server' in out
    assert 'code-server --uninstall-extension redhat.java' in out
    assert 'Reload' not in out


def test_reload_is_said_only_for_an_editor_where_something_changed(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'mechatroner.rainbow-csv'))
    vscode(world, **{'mechatroner.rainbow-csv': '3.24.1'})
    code_server(world, **{'anthropic.claude-code': '2.1.319'})
    calls = Calls(codes={'anthropic.claude-code': 3})  # VS Code's one fails; code-server's rainbow-csv installs
    clis(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and 'Installed code-server mechatroner.rainbow-csv' in out
    assert 'Reload each code-server window to start or stop them.' in out
    assert 'Reload each VS Code' not in out
    calls.codes = {'anthropic.claude-code': 3, 'mechatroner.rainbow-csv': 3}
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and 'Reload' not in out


def test_a_code_server_only_host_says_nothing_of_the_look_elsewhere(tmp_path, monkeypatch):
    # Ledger T2-M4: linux.json is marked remote; with code-server the only editor there is no VS Code window elsewhere.
    world = World(tmp_path)
    world.machine({'root': '/data', 'skills': [], 'rules': ['one'], 'remote': True,
                   'vscode_extensions': ['anthropic.claude-code', 'sinter.sinter']})
    board(world, '1.0.0')
    code_server(world)
    clis(monkeypatch, Calls())
    assert extensions.LOOK_ELSEWHERE not in world.run('install', '--machine', 'home')[1]
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and 'Installed code-server sinter.sinter' in out
    assert extensions.LOOK_ELSEWHERE not in out


# -- spec D6: sinter.sinter replaces cide.claude-board and cide.cide-look; an install removes the two once, unnamed

INSTALLED_OLD = {'cide.claude-board': '0.10.0', 'cide.cide-look': '0.5.0', 'anthropic.claude-code': '2.1.301'}


def test_apply_retires_the_old_ids_before_installing_sinter(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **INSTALLED_OLD)
    calls = Calls()
    fake(monkeypatch, calls)
    out = world.run('install', '--machine', 'home')[1]
    assert '  retire   VS Code cide.claude-board: replaced by sinter.sinter' in out
    assert '  retire   VS Code cide.cide-look: replaced by sinter.sinter' in out
    assert 'extra    VS Code cide.claude-board' not in out and 'Write it: sinter.py install --machine home --apply' in out
    code, out = world.run('install', '--machine', 'home', '--apply')
    installer = str(world.sinter / 'mods' / 'sinter-extension' / 'install.py')
    assert code == 0
    assert calls.commands == [['code', '--uninstall-extension', 'cide.claude-board'],
                              ['code', '--uninstall-extension', 'cide.cide-look'],
                              ['python', installer, '--part', 'both', '--retired-done', '--code', 'code']]
    assert 'Removed VS Code cide.claude-board (replaced by sinter.sinter)' in out


def test_a_leftover_look_alone_is_removed_once(tmp_path, monkeypatch):
    # Review I4: a machine already on sinter.sinter with the old look still there gets its removal, nothing else.
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **{'sinter.sinter': '1.0.0', 'cide.cide-look': '0.5.0', 'anthropic.claude-code': '2.1.301'})
    calls = Calls()
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and calls.commands == [['code', '--uninstall-extension', 'cide.cide-look']]
    assert 'Reload each VS Code window' in out


def test_a_failed_board_retirement_skips_sinter_in_that_editor_and_exits_1(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **INSTALLED_OLD)
    calls = Calls(codes={'cide.claude-board': 3})
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 1 and not [command for command in calls.commands if '--part' in command]
    assert ('VS Code could not remove cide.claude-board (exit 3); remove it by hand: code --uninstall-extension '
            'cide.claude-board') in out


def test_a_failed_look_retirement_still_installs_sinter(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **INSTALLED_OLD)
    calls = Calls(codes={'cide.cide-look': 3})
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 1 and [command for command in calls.commands if '--part' in command]
    assert 'code --uninstall-extension cide.cide-look' in out


class Installer(Calls):
    """As the real path: install.py without --retired-done lists again and fails on a cide.cide-look still there."""
    def __call__(self, command, timeout=None):
        if '--part' in command:
            self.commands.append(command)
            self.timeouts.append(timeout)
            return 0 if '--retired-done' in command else 1
        return super().__call__(command, timeout)


def test_a_failed_look_retirement_installs_sinter_once_and_keeps_the_reload_line(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **INSTALLED_OLD)
    calls = Installer(codes={'cide.cide-look': 3})
    fake(monkeypatch, calls)
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 1 and 'Installed VS Code sinter.sinter' in out and 'could not install sinter.sinter' not in out
    assert 'Reload each VS Code window' in out


def test_near_miss_ids_are_never_retired(tmp_path, monkeypatch):
    near_look = 'acme.' + extensions.RETIRED[1].partition('.')[2]  # the retired look id under another publisher
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **{'cide.claude-board-dev': '1.0', near_look: '1.0', 'sinter.sinter': '1.0.0',
                     'anthropic.claude-code': '2.1.301'})
    calls = Calls()
    fake(monkeypatch, calls)
    out = world.run('install', '--machine', 'home')[1]
    assert 'retire' not in out
    assert '  extra    VS Code cide.claude-board-dev' in out and f'  extra    VS Code {near_look}' in out
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0 and calls.commands == []


def test_retirements_done_then_a_failed_install_says_to_run_it_again(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **INSTALLED_OLD)
    fake(monkeypatch, Calls(codes={'code': 3}))  # the installer's command ends `--code code`
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 1
    assert ('VS Code could not install sinter.sinter (exit 3); the old extensions are removed; run the install again.'
            in out)


@pytest.mark.parametrize('cli, found, windows, expected', [
    ('code', None, True, 'code'),  # the bare name ran: PATH finds it
    ('/usr/bin/code', '/usr/bin/code', False, 'code'),  # the one on PATH, found by its full path
    ('/home/u/.local/bin/code-server', '/home/u/.local/bin/code-server', False, 'code-server'),
    ('/home/u/.local/bin/code-server', None, False, '/home/u/.local/bin/code-server'),
    ('/opt/VS Code/bin/code', None, False, "'/opt/VS Code/bin/code'"),
    ('C:/Apps/Microsoft VS Code/bin/code.cmd', None, True, '& "C:/Apps/Microsoft VS Code/bin/code.cmd"'),
    ('C:/Apps/Microsoft VS Code/bin/code.cmd', 'C:/Apps/Microsoft VS Code/bin/code.cmd', True, 'code'),
])
def test_a_hand_run_command_line_pastes_into_this_systems_shell(cli, found, windows, expected):
    assert extensions._shown(cli, which=lambda name: found, windows=windows) == expected


def test_a_failed_retirement_quotes_a_command_line_with_spaces(tmp_path, monkeypatch):
    cli = 'C:/Apps/Microsoft VS Code/bin/code.cmd'
    shown = f'& "{cli}"' if os.name == 'nt' else shlex.quote(cli)  # PowerShell runs a quoted path only after `&`
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **INSTALLED_OLD)
    monkeypatch.setattr(extensions, 'run_command', Calls(codes={'cide.cide-look': 3}))
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: cli)
    out = world.run('install', '--machine', 'home', '--apply')[1]
    assert f'remove it by hand: {shown} --uninstall-extension cide.cide-look' in out


def test_without_a_command_line_the_retirements_come_first(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(world, '1.0.0')
    vscode(world, **INSTALLED_OLD)
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: None)
    out = world.run('install', '--machine', 'home', '--apply')[1]
    assert ("VS Code's command line (`code`) was not found; run these where it is: code --uninstall-extension "
            'cide.claude-board; code --uninstall-extension cide.cide-look; python mods/sinter-extension/install.py '
            '--part both') in out.splitlines()
    server = World(tmp_path / 'server')
    machine(server, needed=('anthropic.claude-code', 'sinter.sinter'))
    board(server, '1.0.0')
    code_server(server, **{'cide.claude-board': '0.10.0', 'anthropic.claude-code': '2.1.319'})
    clis(monkeypatch, Calls(), server=None)
    out = server.run('install', '--machine', 'home', '--apply')[1]
    line = next(each for each in out.splitlines() if each.startswith("code-server's command line was not found"))
    assert line.endswith('run these where it is: code-server --uninstall-extension cide.claude-board; python '
                         'mods/sinter-extension/install.py --part board --code code-server')


def test_an_old_id_in_a_list_means_sinter_sinter(tmp_path):
    world = World(tmp_path)
    machine(world, needed=('cide.claude-board', 'cide.cide-look'))
    board(world, '1.0.0')
    vscode(world)
    out = world.run('install', '--machine', 'home')[1]
    lines = out.splitlines()
    assert lines.count('  install  VS Code sinter.sinter') == 1 and 'install  VS Code cide.claude-board' not in out
    assert '  same     0 of 1 VS Code extensions needed here' in out


def test_old_ids_stay_extras_when_sinter_is_not_needed(tmp_path):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code',))
    vscode(world, **{'cide.claude-board': '0.10.0', 'anthropic.claude-code': '2.1.301'})
    out = world.run('install', '--machine', 'home')[1]
    assert '  extra    VS Code cide.claude-board' in out and 'retire' not in out


def test_install_py_and_sinterlib_retire_the_same_ids():
    import importlib.util
    spec = importlib.util.spec_from_file_location('sinter_extension_installer', ROOT / extensions.INSTALLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.RETIRED == extensions.RETIRED and module.CLASHING == extensions.CLASHING
    assert module.CODE_TIMEOUT_SECONDS == extensions.INSTALL_TIMEOUT_SECONDS
    main_ts = (ROOT / 'mods/sinter-extension/main.ts').read_text(encoding='utf-8')
    assert f"const OLD_BOARD = '{extensions.CLASHING}'" in main_ts  # third copy: the extension's old-board guard


HOLDER = ('import subprocess, sys, time\n'
          "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], stdout=sys.stdout, stderr=sys.stderr)\n"
          'time.sleep(20)\n')


def test_an_extension_install_behind_a_blocked_proxy_stops_at_its_timeout(tmp_path):
    # E-F5: code.cmd's child holding the output pipe kept subprocess.run waiting past its timeout.
    import sys
    import time
    holder = tmp_path / 'holder.py'
    holder.write_text(HOLDER, encoding='utf-8')
    started = time.monotonic()
    code = extensions.run_command([sys.executable, str(holder)], timeout=1)
    assert time.monotonic() - started < 10 and code != 0


def test_run_command_returns_the_exit_code(tmp_path):
    import sys
    assert extensions.run_command([sys.executable, '-c', 'raise SystemExit(3)'], timeout=30) == 3


# -- T12b (spec R5, I6): the id the product had before the rename is retired too, and a list holding it reads as today's

def test_retired_ids_skip_old_equal_to_current():
    assert extensions.retired_ids('same.id', 'same.id', ('a.one', 'a.two')) == ('a.one', 'a.two')
    assert extensions.retired_ids('new.id', 'old.id', ('a.one',)) == ('a.one', 'old.id')
    assert extensions.RETIRED == extensions.retired_ids(
        extensions.SINTER_EXTENSION, OLD_EXTENSION, OLD_RETIRED_EXTENSIONS)
    assert extensions.RENAMED_EXTENSIONS == {OLD_EXTENSION: extensions.SINTER_EXTENSION}


def test_renamed_extension_removed_then_new_installed(tmp_path, monkeypatch):
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', extensions.SINTER_EXTENSION))
    board(world, '1.0.0')
    vscode(world, **{OLD_EXTENSION: '0.9.0', 'anthropic.claude-code': '2.1.301'})
    calls = Calls()
    fake(monkeypatch, calls)
    out = world.run('install', '--machine', 'home')[1]
    assert f'  retire   VS Code {OLD_EXTENSION}: replaced by sinter.sinter' in out
    code, out = world.run('install', '--machine', 'home', '--apply')
    installer = str(world.sinter / 'mods' / 'sinter-extension' / 'install.py')
    assert code == 0
    assert calls.commands == [['code', '--uninstall-extension', OLD_EXTENSION],
                              ['python', installer, '--part', 'both', '--retired-done', '--code', 'code']]


@pytest.mark.parametrize('listed', [[OLD_EXTENSION, 'sinter.sinter'], ['sinter.sinter', OLD_EXTENSION]])
def test_a_list_holding_the_old_and_the_current_id_plans_the_current_one_once(tmp_path, listed):
    """Carry 1 (T1 review): machine_tokens reads the old id as today's, so the loaded list holds it twice; plan keeps the
    first position and drops the second."""
    from sinterlib import config
    world = World(tmp_path)
    machine(world, needed=('anthropic.claude-code', *listed))
    needed = extensions.plan(config.load(world.sinter, world.env, 'home')).needed
    expected = ('anthropic.claude-code', extensions.SINTER_EXTENSION)
    assert needed == expected


OTHER_FILES = ('In the Sinter folder: python mods/sinter-extension/install.py --part board (VS Code sinter.sinter 1.2.3 '
               'here: same version, other files than Sinter has)')


def sealed(world, sinter='a', installed=None, version='1.2.3', place=None):
    """Sinter's extension at 1.2.3 and an installed copy, each with a packed.json of that sha256 (None: no file)."""
    machine(world, needed=(extensions.SINTER_EXTENSION,))
    board(world, '1.2.3')
    vscode(world, **{extensions.SINTER_EXTENSION: version})
    folder = world.home / '.vscode' / 'extensions'
    if place is not None:
        entries = json.loads((folder / 'extensions.json').read_text(encoding='utf-8'))
        entries[0]['relativeLocation'] = place
        (folder / 'extensions.json').write_text(json.dumps(entries), encoding='utf-8')
    if sinter is not None:
        world.sinter_file('mods/sinter-extension/packed.json', json.dumps({'version': '1.2.3', 'sha256': sinter}))
    target = folder / (place if place == 'elsewhere' else f'sinter.sinter-{version}')
    target.mkdir(parents=True)
    if installed is not None:
        (target / 'packed.json').write_text(installed if installed.startswith('{') else json.dumps(
            {'version': version, 'sha256': installed}), encoding='utf-8')


@pytest.mark.parametrize('copies, said', [
    ({'installed': 'b'}, True), ({'installed': None}, True), ({'installed': 'a'}, False),
    ({'installed': 'a', 'place': 'elsewhere'}, False), ({'installed': 'b', 'place': 'elsewhere'}, True),
    ({'installed': 'a', 'place': '../elsewhere'}, False),  # not a plain name: <id>-<version> is read
    ({'sinter': None}, False), ({'installed': 'b', 'version': '1.2.4'}, False), ({'installed': '{broken'}, False)])
def test_the_same_version_with_other_files_is_said_and_stays_no_pending_work(tmp_path, copies, said):
    world = World(tmp_path)
    sealed(world, **copies)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and (f'  note     {OTHER_FILES}' in out.splitlines()) == said
    assert 'other files than Sinter' not in out.replace(OTHER_FILES, '')
    planned = extensions.plan(config.load(world.sinter, world.env, 'home'))
    assert not extensions.pending(planned)
    assert extensions.other_files_lines(world.sinter, world.home) == ([OTHER_FILES] if said else [])


def test_other_files_in_code_server_name_its_command_as_found(tmp_path, monkeypatch):
    world = World(tmp_path)
    sealed(world, installed='b')
    folder = world.home / extensions.CODE_SERVER.list_folder
    folder.parent.mkdir(parents=True)
    (world.home / '.vscode').rename(folder)
    found = str(tmp_path / 'my tools' / 'code-server')
    monkeypatch.setattr(extensions, 'code_server_command', lambda env=None, home=None: found)
    quoted = f'"{found}"' if os.name == 'nt' else shlex.quote(found)
    line, = extensions.other_files_lines(world.sinter, world.home)
    assert f'install.py --part board --code {quoted} (code-server sinter.sinter 1.2.3 here' in line
    planned = extensions.plan(config.load(world.sinter, world.env, 'home'))
    assert [each.note for each in planned.editors] == [line]


def test_status_says_the_same_line(tmp_path):
    world = World(tmp_path)
    sealed(world, installed='b')
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    code, out = world.run('status')
    assert code == 0 and OTHER_FILES in out.splitlines()
    (world.home / '.vscode' / 'extensions' / 'extensions.json').write_text('{broken', encoding='utf-8')
    code, out = world.run('status')
    assert code == 0 and 'same version' not in out
