"""T21 templates, OS-backed reader parity and managed defaults. No profile or installed settings reads."""
# testing-select: reads sinterlib/*.py
import json
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import World
from sinterlib import admin_kit, placeholders as p, publish_checks

ROOT = Path(__file__).resolve().parents[1]
# One `*` = one folder level: an account folder's skills, projects and transcripts stay readable (j797, j860).
ACCOUNTS = ['Read(~/.claude-accounts/*/.credentials*)', 'Read(~/.claude-accounts/*/history*)',
            'Read(~/.claude-accounts/*/.claude.json*)', 'Read(~/.claude-accounts/*/backups/**)']
# A second account's own folder, as INSTALL.md makes it (j857 C).
SECOND_FOLDER = [
    'Read(~/.claude-*/.credentials*)',
    'Read(~/.claude-*/history*)',
    'Read(~/.claude-*/.claude.json*)',
    'Read(~/.claude-*/backups/**)',
]
COMMON = ['Read(~/.claude/.credentials.json)', 'Read(~/.claude/history*)', *ACCOUNTS, *SECOND_FOLDER, 'Read({pi_state_rule}/private/**)',
          'Read(~/.pi/agent/sessions/**)', 'Read({handoff_rule}/**)', 'Edit({high_water_rule}/**)']
GUARD_LIST = 'Edit({claude_rule}/sinter/guard-paths.json)'  # the guard paths list: the file tools may not rewrite it (review F2)
# `//**/` = anywhere on disk; a bare `**/` is relative to the session's folder (review F1). The relative pair stays
# beside it until a live check proves `//**/` (review M1). Windows only: plan R18.
MARKER_DENIES = ['Edit(//**/.claude/privacy.json)', 'Edit(//**/.sinter-project)', 'Edit(**/.claude/privacy.json)',
                 'Edit(**/.sinter-project)']
PROPOSALS = 'Edit({claude_rule}/sinter/pi-proposals/**)'  # j299 T7b: Pi proposals, written by code only
# Other tools' logins and records, Claude's account file (j857 A, B, D). Windows only: with the sandbox on, a Read
# deny also stops Codex, Pi and Sinter's own readers started from a Claude chat.
OTHER_TOOLS = [
    'Read(~/.codex/auth.json)',
    'Read(~/.codex/.credentials*)',
    'Read(~/.codex/.sandbox-secrets/**)',
    'Read(~/.pi/agent/auth.json)',
    'Read(~/.gemini/oauth_creds.json)',
    'Read(~/.gemini/*-oauth-tokens.json)',
    'Read(~/.gemini/google_accounts.json)',
    'Read(~/.gemini/**/antigravity-oauth-token*)',
    'Read(~/.gemini/antigravity*/plugin_data/**/token.json)',
    'Read(~/.codex/history.jsonl)',
    'Read(~/.codex/sessions/**)',
    'Read(~/.codex/archived_sessions/**)',
    'Read(~/.codex/*.sqlite*)',
    'Read(~/.pi/agent/pi-debug.log)',
    'Read(~/.gemini/tmp/*/chats/**)',
    'Read(~/.gemini/tmp/*/shell_history)',
    'Read(~/.gemini/antigravity*/conversations/**)',
    'Read(~/.gemini/antigravity*/brain/**)',
    'Read(~/.gemini/antigravity*/conversation_summaries.db*)',
    'Read(~/.claude.json*)',
    'Read(~/.claude/backups/**)',
]
WINDOWS = ['Read({high_water_rule}/**)', GUARD_LIST, *MARKER_DENIES, PROPOSALS, *OTHER_TOOLS]
SANDBOX_ON = ['linux', 'linux-sandbox', 'macos']


@pytest.mark.parametrize('system', ['windows', 'linux', 'linux-sandbox', 'macos', 'cloud'])
def test_machine_denies_exact_strings(system):
    kind = json.loads((ROOT / 'machines' / f'{system}.json').read_text(encoding='utf-8'))
    if system == 'cloud':
        assert kind['install'] == 'files' and not kind['settings']
        return
    lines = kind['settings']['permissions']['deny']
    assert lines == COMMON + (WINDOWS if system == 'windows' else [])
    values = {'pi_state_rule': '~/pi', 'handoff_rule': '//other/handoffs', 'high_water_rule': '~/high',
              'claude_rule': '//d/config'}
    assert p.unexpand(p.expand(lines, values), values) == lines
    assert not set(p.PATH_PLACEHOLDERS).intersection(values)


@pytest.mark.parametrize('system', ['windows', 'linux', 'macos'])
def test_kit_defaults(system):
    result = admin_kit._kit_deny(COMMON, system)
    root = '~/AppData/Local' if system == 'windows' else '~/.local/state'
    assert f'Edit({root}/sinter/high-water/**)' in result
    assert (f'Read({root}/sinter/high-water/**)' in result) == (system == 'windows')
    assert 'Read(~/.claude/sinter/pi-handoffs/**)' in result
    assert ('Edit(~/.claude/sinter/guard-paths.json)' in result) == (system == 'windows')
    assert ('Edit(~/.claude/sinter/pi-proposals/**)' in result) == (system == 'windows')
    for line in MARKER_DENIES:
        assert (line in result) == (system == 'windows')
    assert not any('{' in line for line in result)


def test_guard_list_deny_follows_a_moved_config_folder(tmp_path):
    kind = json.loads((ROOT / 'machines' / 'windows.json').read_text(encoding='utf-8'))
    home, claude = tmp_path / 'home', tmp_path / 'elsewhere' / 'config'
    values = p.rule_values(kind, claude, {'HOME': str(home), 'USERPROFILE': str(home)})
    expected = f"Edit({p.rule_form(claude, home)}/sinter/guard-paths.json)"
    assert expected in p.expand(kind['settings']['permissions']['deny'], values)
    assert not expected.startswith('Edit(~')


def test_adopt_keeps_a_lists_literal_config_denies(tmp_path):
    """Default install: {claude_rule} = ~/.claude, so the literal ~/.claude lines expand alike; adopt keeps the
    list's own spelling, never rewrites them into {claude_rule} forms (final review M1)."""
    world = World(tmp_path)
    deny = [*COMMON[:2], GUARD_LIST]
    world.machine({'system': 'windows', 'root': '{home}/dev', 'python': 'python', 'skills': [], 'third_party': [],
                   'rules': ['one'], 'settings': {'permissions': {'deny': deny}}})
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    code, out = world.run('adopt', 'settings:permissions.deny')
    assert code == 0, out
    kind = json.loads((world.sinter / 'machines' / 'home.json').read_text(encoding='utf-8'))
    assert kind['settings']['permissions']['deny'] == deny


def test_guard_list_deny_in_the_default_config_folder(tmp_path):
    kind = json.loads((ROOT / 'machines' / 'windows.json').read_text(encoding='utf-8'))
    home = tmp_path / 'home'
    values = p.rule_values(kind, home / '.claude', {'HOME': str(home), 'USERPROFILE': str(home)})
    assert 'Edit(~/.claude/sinter/guard-paths.json)' in p.expand(kind['settings']['permissions']['deny'], values)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_high_water_rule_matches_reader(platform, tmp_path, monkeypatch):
    reader = publish_checks._skill_module('outside_hook_high_water')
    for module in (p, reader):
        monkeypatch.setattr(module, 'PROFILE_DIR', lambda: tmp_path / 'profile')
        monkeypatch.setattr(module, 'PASSWD_HOME', lambda: tmp_path / 'passwd')
    home = tmp_path / 'different'
    expected = reader.high_water_root(platform)
    with monkeypatch.context() as scope:
        scope.setattr(p.sys, 'platform', platform)
        assert p.high_water_rule_value({'HOME': str(home)}) == p.rule_form(expected, home)


@pytest.mark.parametrize('platform,expected', [('win32', '~/AppData/Local/sinter/high-water'),
                                               ('linux', '~/.local/state/sinter/high-water')])
def test_high_water_rule_in_the_profile_is_the_literal_home_form(platform, expected, tmp_path, monkeypatch):
    """The spelling Claude Code receives when the install home is the OS profile (final review M4)."""
    profile = tmp_path / 'profile'
    monkeypatch.setattr(p, 'PROFILE_DIR', lambda: profile)
    monkeypatch.setattr(p, 'PASSWD_HOME', lambda: profile)
    with monkeypatch.context() as scope:
        scope.setattr(p.sys, 'platform', platform)
        assert p.high_water_rule_value({'HOME': str(profile), 'USERPROFILE': str(profile)}) == expected


def test_profile_lookup_failure_refusal_names_cause_and_remedy(monkeypatch):
    """A uid with no passwd entry (a container run as `--user N`): install refuses, saying why and what to do."""
    from sinterlib import config

    def missing():
        raise OSError('no passwd entry for uid 1000')
    monkeypatch.setattr(p, 'PROFILE_DIR', missing)
    monkeypatch.setattr(p, 'PASSWD_HOME', missing)
    with pytest.raises(config.Refusal) as refused:
        p.high_water_rule_value({'HOME': '/home/x'})
    text = str(refused.value)
    assert 'no OS profile entry' in text and 'passwd' in text and 'install as a user that has one' in text


@pytest.mark.parametrize('replace', [True, False])
def test_an_ordinary_update_never_drops_a_recorded_extra_denial(tmp_path, replace):
    world = World(tmp_path)
    first = ['Read(~/example/**)', 'Edit(~/retained/**)']
    world.shared({'permissions': {'deny': first}})
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    world.shared({'permissions': {'deny': [first[0], 'Read(~/new/**)']}} if replace else {})
    code, plan = world.run('install')
    assert 'would remove a permission denial' in plan
    assert world.run('install', '--apply')[0] != 0
    assert world.settings()['permissions']['deny'] == first
    world.shared({'permissions': {'deny': [*first, 'Read(~/new/**)']}})
    assert world.run('install', '--apply')[0] == 0
    assert world.settings()['permissions']['deny'] == [*first, 'Read(~/new/**)']


def test_installed_notice_imports_its_own_high_water_reader(tmp_path):
    world = World(tmp_path)
    for module in (ROOT / 'sinterlib').glob('*.py'):
        world.sinter_file('sinterlib/' + module.name, module.read_bytes())
    names = ('outside_hook_high_water.py', 'outside_hook_core.py', 'outside_hook_paths.py', 'outside_hook_privacy.py')
    for name in names:
        path = 'skills/sessions/skill/' + name
        world.sinter_file(path, (ROOT / path).read_bytes())
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    notice = world.claude / 'sinter/notice'
    program = """
import sys
from pathlib import Path
notice = Path.cwd()
sys.path.insert(0, str(notice))
from sinterlib import placeholders as p, publish_checks
reader = publish_checks._skill_module('outside_hook_high_water')
for name in ('outside_hook_high_water', 'outside_hook_core', 'outside_hook_paths', 'outside_hook_privacy'):
    assert Path(sys.modules[name].__file__).parent == notice / 'skills/sessions/skill'
reader.PROFILE_DIR = reader.PASSWD_HOME = lambda: notice / 'sample'
assert p.PROFILE_DIR() == p.PASSWD_HOME() == notice / 'sample'
"""
    subprocess.run([sys.executable, '-I', '-S', '-B', '-c', program], cwd=notice, check=True)


@pytest.mark.parametrize('system', SANDBOX_ON)
def test_sandbox_machines_carry_no_guard_list_deny(system):
    # R18: a sandbox-on machine merges Edit denies into the sandbox's write deny, which would stop a sandboxed
    # `privacy mark` refreshing the list; G12's file-tool check covers these machines instead.
    kind = json.loads((ROOT / 'machines' / f'{system}.json').read_text(encoding='utf-8'))
    assert not any('guard-paths.json' in line or 'pi-proposals' in line
                   for line in kind['settings']['permissions']['deny'])
