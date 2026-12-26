"""CIDE #21: a machine whose Claude Code sandboxes Bash gets rules/sandbox.md in its CLAUDE.md: from its machine list,
a managed settings file that turns the sandbox on, a sandboxed shell, or `install --sandbox` (a policy that lives on
the server, as a Team plan's, leaves no file)."""
import json
from datetime import datetime
from pathlib import Path

from helpers import World
from sinterlib import config

NOW = datetime(2026, 10, 27, 18, 0, 0)
SANDBOX_TEXT = '# Working in a sandboxed Bash\n\nOne plain command per call.\n'


def sandbox_world(tmp_path, monkeypatch, managed=None):
    """A World with rules/sandbox.md, and `managed` ({relative path: data}) as this machine's only managed folder."""
    world = World(tmp_path)
    world.sinter_file('rules/sandbox.md', SANDBOX_TEXT)
    folder = tmp_path / 'managed'
    for relative, data in (managed or {}).items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(config, 'managed_folders', lambda: [folder])
    return world, folder


def test_a_managed_settings_file_that_turns_the_sandbox_on_adds_the_rule(tmp_path, monkeypatch):
    world, folder = sandbox_world(tmp_path, monkeypatch, {'managed-settings.json': {'sandbox': {'enabled': True}}})
    ctx = config.load(world.sinter, world.env, 'home')
    assert ctx.machine['rules'] == ['one', 'sandbox']
    assert ctx.sandbox == (folder / 'managed-settings.json').as_posix()
    assert config.assemble_rules(ctx) == ('# One\n\nText.\n' + SANDBOX_TEXT).encode('utf-8')


def test_a_drop_in_file_counts_too(tmp_path, monkeypatch):
    world, folder = sandbox_world(tmp_path, monkeypatch, {
        'managed-settings.json': {'permissions': {}},
        'managed-settings.d/50-team.json': {'sandbox': {'enabled': True}}})
    assert config.load(world.sinter, world.env, 'home').sandbox == (folder / 'managed-settings.d' / '50-team.json').as_posix()


def test_a_sandboxed_shell_counts_too(tmp_path, monkeypatch):
    world, _ = sandbox_world(tmp_path, monkeypatch)
    ctx = config.load(world.sinter, {**world.env, 'SANDBOX_RUNTIME': '1'}, 'home')
    assert ctx.sandbox == 'SANDBOX_RUNTIME=1' and ctx.machine['rules'] == ['one', 'sandbox']


def test_no_sandbox_turned_on_adds_nothing(tmp_path, monkeypatch):
    world, _ = sandbox_world(tmp_path, monkeypatch, {
        'managed-settings.json': {'sandbox': {'enabled': False}},
        'managed-settings.d/broken.json': '{not json',
        'managed-settings.d/list.json': [1, 2]})
    ctx = config.load(world.sinter, world.env, 'home')
    assert ctx.sandbox is None and ctx.machine['rules'] == ['one']


def test_install_names_a_managed_settings_file_it_cannot_read(tmp_path, monkeypatch):
    """Fault caught: a policy file with a mistake counted as "no policy": the sandbox rule left out, nothing said."""
    world, folder = sandbox_world(tmp_path, monkeypatch, {'managed-settings.json': '{"sandbox": {"enabled": true},}'})
    code, out = world.run('install', '--machine', 'home', now=NOW)
    assert code == 0 and f'Managed settings not read: {(folder / "managed-settings.json").as_posix()} (' in out, out


def test_a_machine_list_that_names_the_rule_keeps_it_once(tmp_path, monkeypatch):
    world, _ = sandbox_world(tmp_path, monkeypatch, {'managed-settings.json': {'sandbox': {'enabled': True}}})
    world.machine({'root': 'C:/Dev', 'rules': ['sandbox', 'one']})
    assert config.load(world.sinter, world.env, 'home').machine['rules'] == ['sandbox', 'one']


def test_install_says_where_it_found_the_sandbox(tmp_path, monkeypatch):
    world, folder = sandbox_world(tmp_path, monkeypatch, {'managed-settings.json': {'sandbox': {'enabled': True}}})
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert (f'Sandboxed Bash ({(folder / "managed-settings.json").as_posix()}): CLAUDE.md takes rules/sandbox.md.'
            in out)
    assert world.live_bytes('CLAUDE.md') == ('# One\n\nText.\n' + SANDBOX_TEXT).encode('utf-8')
    assert json.loads((world.sinter / 'machines' / 'home.json').read_text(encoding='utf-8'))['rules'] == ['one']


def test_install_sandbox_records_the_rule_in_the_machine_list(tmp_path, monkeypatch):
    """A Team plan's policy lives on the server: nothing on disk says so, so the user says it once."""
    world, _ = sandbox_world(tmp_path, monkeypatch)
    code, out = world.run('install', '--machine', 'home', '--sandbox')
    assert code == 0, out
    assert 'Sandboxed Bash (install --sandbox): CLAUDE.md takes rules/sandbox.md.' in out
    assert json.loads((world.sinter / 'machines' / 'home.json').read_text(encoding='utf-8'))['rules'] == ['one']
    code, out = world.run('install', '--machine', 'home', '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    assert json.loads((world.sinter / 'machines' / 'home.json').read_text(encoding='utf-8'))['rules'] == ['one', 'sandbox']
    assert world.live_bytes('CLAUDE.md') == ('# One\n\nText.\n' + SANDBOX_TEXT).encode('utf-8')
    assert 'Sandboxed Bash' not in world.run('install')[1]  # the list names it now: nothing found, nothing to say


def test_a_machine_list_that_cannot_take_the_rule_is_a_cause_after_the_apply(tmp_path, monkeypatch):
    """Final M4: the files are written by then: the apply's lines stay, the failure is a cause, Check: FAIL last."""
    from sinterlib import apply as applying
    world, _ = sandbox_world(tmp_path, monkeypatch)

    def locked(path, data):
        raise OSError('locked')
    monkeypatch.setattr(applying, '_save_json', locked)
    code, out = world.run('install', '--machine', 'home', '--sandbox', '--apply', now=NOW)
    lines = out.splitlines()
    assert code == 1 and lines[-1] == 'Check: FAIL', out
    assert any(line.startswith('Written: ') for line in lines), out
    assert ('The machine list does not name rules/sandbox.md: locked. CLAUDE.md has it now; run install --sandbox '
            '--apply again to record it.') in lines, out
    assert world.live_bytes('CLAUDE.md') == ('# One\n\nText.\n' + SANDBOX_TEXT).encode('utf-8')


def test_the_sandbox_linux_list_takes_the_sandbox_rule_and_the_rule_file_exists():
    """Reads the real repo: a Team plan sandboxes Bash from the server (CIDE #9, #21)."""
    sinter = Path(__file__).resolve().parents[1]
    rules = json.loads((sinter / 'machines' / 'linux-sandbox.json').read_text(encoding='utf-8'))['rules']
    assert 'sandbox' in rules
    assert (sinter / 'rules' / 'sandbox.md').read_text(encoding='utf-8').startswith('# Working in a sandboxed Bash\n')


def test_a_hidden_drop_in_is_ignored_as_claude_code_ignores_it(tmp_path, monkeypatch):
    world, _ = sandbox_world(tmp_path, monkeypatch, {'managed-settings.d/.hidden.json': {'sandbox': {'enabled': True}}})
    assert config.load(world.sinter, world.env, 'home').sandbox is None
