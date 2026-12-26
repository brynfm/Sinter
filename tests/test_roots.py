"""sinterlib/roots.py and its copies: which folder every Sinter script works from. Temp homes only; the copies' equality
is test_sinter_data_dir.py's."""
import functools
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT
from sinterlib import roots
from sinterlib.config import Refusal
from test_sinter_data_dir import folder_link

SKILLS = ROOT / 'skills'
SESSIONS = SKILLS / 'sessions' / 'skill'
FOLDERS = (SESSIONS, SKILLS / 'testing' / 'skill', SKILLS / 'knowledge' / 'skill')  # siblings the scripts import
RESOLVERS = {  # every copy of config_root
    'sessions_base': SESSIONS / 'sessions_base.py', 'role_identity': SESSIONS / 'role_identity.py',
    'privacy_scan': SESSIONS / 'privacy_scan.py', 'testing': SKILLS / 'testing' / 'skill' / 'testing.py',
    'knowledge_budget_place': SKILLS / 'knowledge' / 'skill' / 'knowledge_budget_place.py',
    'backup': SKILLS / 'backup' / 'skill' / 'backup.py', 'run': ROOT / 'harness' / 'codex' / 'run.py',
    'launcher': ROOT / 'harness' / 'launcher' / 'run.py',
    'stacks': SKILLS / 'stacks' / 'skill' / 'stacks.py', 'outside_hook_core': SESSIONS / 'outside_hook_core.py'}
RECORD = 'installed.json'


@functools.cache
def script(path: Path):
    """The script loaded by path, its siblings importable while it loads; one object per run."""
    name = f'{path.stem}_for_roots'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    kept, sys.modules[name] = list(sys.path), module
    sys.path += [str(folder) for folder in FOLDERS]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = kept
    return module


def sessions_module(name: str):
    return script(SESSIONS / f'{name}.py')


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / 'home'
    folder.mkdir()
    for name in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA'):
        monkeypatch.setenv(name, str(folder))
    for name in ('CLAUDE_CONFIG_DIR', 'CODEX_HOME', *(prefix + suffix for prefix in ('SINTER_', 'CIDE_')
                                                      for suffix in ('ACCOUNTS', 'BACKUP_MACHINE', 'TESTS_DIR'))):
        monkeypatch.delenv(name, raising=False)
    return folder


def record(folder: Path, state: str = 'sinter') -> Path:
    (folder / state).mkdir(parents=True, exist_ok=True)
    (folder / state / RECORD).write_text('{}', encoding='utf-8')
    return folder


def answers(env=None) -> set[Path]:
    """What every resolver says, sinterlib's included; one answer = they agree."""
    env = os.environ if env is None else env
    return {roots.config_root(env), *(script(path).config_root(env) for path in RESOLVERS.values())}


def test_claude_record_wins_byte_equal(home, monkeypatch):
    """Each reader's answer = the expression it replaced, whatever else is on the machine, with no folder listed."""
    record(home / '.sinter')
    record(home / '.claude-work')
    other = home / 'other config'
    monkeypatch.setattr(os, 'listdir', lambda *path: pytest.fail('the home folder is listed on a Claude machine'))
    for state in ('cide', 'sinter'):  # an old install not moved yet, then the new record beside it
        record(home / '.claude', state)
        for env in ({}, {'CLAUDE_CONFIG_DIR': ''}, {'CLAUDE_CONFIG_DIR': str(other)}, {'CLAUDE_CONFIG_DIR': 'relative'}):
            env = {**env, 'HOME': str(home), 'USERPROFILE': str(home)}
            old = Path(env.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
            assert {str(root) for root in answers(env)} == {str(old)}, (state, env)
            assert str(script(RESOLVERS['privacy_scan']).lists_dir(env)) == str(old / 'sinter')
            assert str(sessions_module('sessions_decisions').KNOWLEDGE_CANDIDATES[-1](env)) == str(
                old / 'skills' / 'knowledge' / 'knowledge.py')
        machine_wide = home / '.claude' / state
        assert str(sessions_module('sessions_accounts').accounts_path({})) == str(machine_wide / 'accounts.json')
        assert str(script(RESOLVERS['backup']).machine_record_path({})) == str(machine_wide / 'backup-machine.md')
        assert roots.install_root(os.environ) == (home / '.claude', 'claude')


def test_migrated_then_uninstalled_claude_is_no_record(home):
    """The old record stays after a state move; an uninstall then takes the new one: nothing is installed there."""
    claude = record(home / '.claude', 'cide')
    assert roots.has_record(claude)
    (claude / 'sinter').mkdir()
    assert roots.has_record(claude)
    (claude / 'sinter' / '.migrated').write_text('', encoding='utf-8')
    assert not roots.has_record(claude)
    record(home / '.sinter')
    assert answers() == {home / '.sinter'}


def test_one_account_folder(home):
    record(home / '.sinter')
    work = record(home / '.claude-work')
    (home / '.claude-empty').mkdir()
    (home / '.claude-notes.txt').write_text('a file', encoding='utf-8')
    assert answers() == {home / '.claude'}  # a script never picks an account folder; the install and run.py do
    assert roots.own_root(home) is None
    assert roots.install_root(os.environ) == (work, 'claude')


def test_a_recorded_copy_of_an_uninstalled_claude_moves_no_private_names(home):
    """Uninstall leaves the user's lists in `~/.claude`; a hand copy still holds a record and older lists."""
    for folder, names in ((home / '.claude', 'Robin Example\nNew Name\n'), (home / '.claude-old', 'Robin Example\n')):
        (folder / 'sinter').mkdir(parents=True)
        (folder / 'sinter' / 'private-names.txt').write_text(names, encoding='utf-8')
    record(home / '.claude-old')
    lists = script(RESOLVERS['privacy_scan']).lists_dir(os.environ)
    assert lists == home / '.claude' / 'sinter'
    assert 'New Name' in (lists / 'private-names.txt').read_text(encoding='utf-8')


def test_a_claude_folder_linked_to_a_place_away_is_claudes(home, tmp_path):
    away = record(tmp_path / 'drive')
    folder_link(away, home / '.claude')
    record(home / '.sinter')
    assert answers() == {home / '.claude'}
    away.rename(tmp_path / 'gone')
    assert answers() == {home / '.claude'} and roots.own_root(home) is None
    with pytest.raises(Refusal, match='cannot be reached'):
        roots.install_root(os.environ)


def test_several_account_folders_scripts_as_today_install_refuses(home, monkeypatch):
    record(home / '.sinter')
    second, first = record(home / '.claude-two'), record(home / '.claude-one', 'cide')
    assert answers() == {home / '.claude'}
    assert roots.account_folders(home) == [first, second]
    with pytest.raises(Refusal, match='CLAUDE_CONFIG_DIR') as refused:
        roots.install_root(os.environ)
    assert str(first) in str(refused.value) and str(second) in str(refused.value)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(second))
    assert answers() == {second} and roots.install_root(os.environ) == (second, 'claude')


def test_variable_naming_an_unrecorded_folder(home, monkeypatch):
    named = home / 'elsewhere'
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(named))
    record(home / '.sinter')
    assert answers() == {named}
    with pytest.raises(Refusal, match='unset it, or install Sinter for Claude Code there'):
        roots.install_root(os.environ)
    record(home / '.claude')
    assert roots.install_root(os.environ) == (named, 'claude')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home / '.sinter'))  # Sinter's own root is no Claude folder
    with pytest.raises(Refusal, match='unset it'):
        roots.install_root(os.environ)


def test_own_record(home):
    own = record(home / '.sinter')
    (home / '.claude').mkdir()  # Claude Code there, Sinter not
    assert answers() == {own}
    assert roots.own_root(home) == own and roots.install_root(os.environ) == (own, 'own')
    assert script(RESOLVERS['privacy_scan']).lists_dir(os.environ) == own / 'sinter'
    level = sessions_module('sessions_level')
    assert not level.several_folders(home, own / 'sinter') and not level.several_folders(home, home / '.claude' / 'x')
    assert level.several_folders(home, home / 'elsewhere' / 'sinter')


def test_no_record_is_claude_folder(home):
    (home / '.sinter' / 'sinter').mkdir(parents=True)
    assert answers() == {home / '.claude'}
    assert roots.own_root(home) is None
    assert roots.install_root(os.environ) == (home / '.sinter', 'own')  # the install then writes the record there


@pytest.mark.parametrize('closed', ['.claude', '.claude-work', 'the home folder'])
def test_an_unreadable_folder_answers_as_today(home, monkeypatch, closed):
    """Never read as "no record there": the root would move away from a live Claude install."""
    record(home / '.sinter')
    (home / '.claude-work').mkdir()
    real_stat, real_listdir = os.stat, os.listdir

    def stat(path, *rest, **options):
        if Path(path).parts[len(home.parts):][:1] == (closed,):
            raise PermissionError(13, 'Permission denied', str(path))
        return real_stat(path, *rest, **options)

    def listdir(path='.'):
        if closed == 'the home folder' and Path(path) == home:
            raise PermissionError(13, 'Permission denied', str(path))
        return real_listdir(path)

    monkeypatch.setattr(os, 'stat', stat)
    monkeypatch.setattr(os, 'listdir', listdir)
    assert answers() == {home / '.claude'}
    assert roots.own_root(home) is None
    with pytest.raises(Refusal, match='Cannot tell'):
        roots.install_root(os.environ)


def test_machine_wide_files_stay_in_claude(home, monkeypatch):
    """accounts.json and backup-machine.md: one per machine whatever the account; Sinter's own root only when alone."""
    accounts, backup = sessions_module('sessions_accounts'), script(RESOLVERS['backup'])

    def places() -> set[Path]:
        return {accounts.accounts_path({}).parent, backup.machine_record_path().parent}

    assert places() == {home / '.claude' / 'sinter'}
    record(home / '.sinter')
    assert places() == {home / '.sinter' / 'sinter'}
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', '')
    assert places() == {home / '.sinter' / 'sinter'}
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(record(home / 'cfg')))  # Claude's, in a folder of any name
    assert places() == {home / '.claude' / 'sinter'}
    monkeypatch.delenv('CLAUDE_CONFIG_DIR')
    record(home / '.claude-work')
    assert places() == {home / '.claude' / 'sinter'}


# Every file reading CLAUDE_CONFIG_DIR or joining `.claude` to the home folder, by verdict.
RAW_READERS = {
    'the resolver and its copies': {
        'sinterlib/roots.py', *(path.relative_to(ROOT).as_posix() for path in RESOLVERS.values())},
    'machine-wide or a comparison, beside the resolver': {
        'skills/sessions/skill/sessions_accounts.py', 'skills/sessions/skill/sessions_level.py',
        'skills/sessions/skill/sessions_privacy_paths.py', 'skills/sessions/skill/sessions_launch.py',
        'skills/sessions/skill/sessions_restore.py', 'sinterlib/main_tool.py', 'sinterlib/store_move.py',
        'harness/codex/codex_hook.py',
        # every Claude folder of the account's home, never the one the caller names: it decides who gets the seat
        'skills/sessions/skill/sessions_seat_backup.py'},
    'the resolver when its skill or tool ships without Claude': {
        'skills/design-systems/skill/design_system_core.py', 'skills/sessions/skill/outside_hook_paths.py',
        'mods/sinter-extension/board.ts', 'mods/sinter-extension/sinterLevel.ts',
        'mods/sinter-extension/sinterUpdate.ts', 'mods/sinter-extension/openrequests.ts'},
    'runs inside Claude Code only': {
        'hooks/compact-handoff.py', 'hooks/knowledge-nudge.py', 'hooks/sinter-notice.py',
        'skills/token-audit/skill/audit.py', 'mods/coordinator/hooks/run.ts',
        'mods/coordinator/hooks/screenshareflag.ts', 'mods/screen-share/hooks/screenshareflag.ts',
        'mods/guard/hooks/ownload.ts', 'mods/guard/hooks/worktrees.ts'},
    "Claude's own folder: its install, its windows, rehearsals and probes": {
        'sinterlib/config.py', 'sinterlib/migrate_plan.py', 'sinterlib/migrate_quiet.py', 'project_backup.py',
        'rehearsal/child.py', 'rehearsal/driver_facts.py', 'rehearsal/pass_check.py',
        'rehearsal/probe.py',
        'rehearsal/stage.py', 'rehearsal/witness.py', 'harness/antigravity/probe/install_probe.py',
        'harness/antigravity/probe/sandbox_probe.py'},
}
PYTHON_READ = re.compile(r"""(?:get\(|\[|_ENV\s*=|_env_get\(\w+,)\s*['"]CLAUDE_CONFIG_DIR['"]"""
                         r"""|(?:home|HOME)\w*(?:\([^()]*\))?\)*\s*/\s*['"]\.claude['"]"""
                         r"""|join\([^\n]*(?:home|HOME|expanduser)[^\n]*,\s*['"]\.claude['"]|joinpath\(\s*['"]\.claude['"]"""
                         r"""|(?:expanduser|Path)\(\s*f?['"](?:~|\{\w*home\w*\})/\.claude['"/]"""
                         r"""|f['"]\{\w*home\w*\}/\.claude['"/]""")
SCRIPT_READ = re.compile(r"""env(?:\.get\(|\[)['"]CLAUDE_CONFIG_DIR['"]|env\.CLAUDE_CONFIG_DIR"""
                         r"""|join\(home\w*(?:\(\))?,\s*['"]\.claude['"]""")
NOT_SHIPPED = re.compile(r'(?:^|/)(?:tests?|docs|temp|probes|third-party)/|\.test\.')


@pytest.mark.parametrize('line', [
    "os.path.join(home, '.claude')", "os.path.join(os.path.expanduser('~'), '.claude', 'skills')",
    "Path.home().joinpath('.claude')", "os.path.expanduser('~/.claude')", "Path('~/.claude/skills').expanduser()",
    "f'{home}/.claude'", "Path.home() / '.claude'", "env.get('CLAUDE_CONFIG_DIR')"])
def test_every_spelling_of_a_raw_read_is_seen(line):
    assert PYTHON_READ.search(line)


def test_no_new_raw_reader():
    """A new reader of Claude's folder calls the resolver, or gets a verdict above."""
    listed = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '*.py', '*.ts'],
                            cwd=ROOT, capture_output=True, check=True).stdout.decode('utf-8').split('\0')
    found = set()
    for name in filter(None, listed):
        if NOT_SHIPPED.search(name) or not (ROOT / name).is_file():
            continue
        pattern = PYTHON_READ if name.endswith('.py') else SCRIPT_READ
        if pattern.search((ROOT / name).read_text(encoding='utf-8')):
            found.add(name)
    allowed = set().union(*RAW_READERS.values())
    assert found - allowed == set(), 'read the folder through config_root (sinterlib/roots.py names its copies)'
    assert allowed - found == set(), 'no raw read left: drop the entry'
