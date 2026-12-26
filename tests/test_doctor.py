"""sinter.py doctor --json (j786 D2): a read-only survey before any install. Every probe is injected (runner, which,
drives, clock, Linux roots), so these tests start no program and touch no network."""
import dataclasses
import io
import json
import contextlib
import re
import sys
from pathlib import Path

import pytest

from helpers import World, confined_exists, installer
from sinterlib import config, doctor
from sinterlib.doctor import Probes, Ran


class FakeRunner:
    """Answers by the first key found in the joined command line; no key = the program is missing (None)."""

    def __init__(self, answers=None):
        self.answers = answers or {}
        self.calls = []

    def __call__(self, args, env, timeout):
        self.calls.append((list(args), dict(env) if env is not None else None, timeout))
        line = ' '.join(args)
        for key, ran in self.answers.items():
            if key in line:
                return ran
        return None


class FakeClock:
    def __init__(self, step=0.0):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


def probes(tmp_path, monkeypatch, *, answers=None, which=None, drives=(), platform='win32', step=0.0, env=None,
           linux_roots=()):
    home = tmp_path / 'home'
    home.mkdir(exist_ok=True)
    project = tmp_path / 'project'  # cwd: never this repo, whose .claude/settings*.json the memory key reads
    project.mkdir(exist_ok=True)
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    runner = FakeRunner(answers)
    made = Probes(env={'USERPROFILE': str(home), 'HOME': str(home), **(env or {})}, home=home, platform=platform,
                  network=lambda path: False, temp_roots=(), exists=confined_exists(tmp_path),
                  realpath=lambda text: text, run=runner, which=lambda name: (which or {}).get(name), drives=lambda: list(drives),
                  clock=FakeClock(step), python=('3.12.4', 'C:/Tools/Python312/python.exe'),
                  os_detail='Windows-11-10.0.26100-SP0', linux_roots=tuple(linux_roots), cwd=lambda: project)
    return made, runner


def a_zip(tmp_path, name='Sinter', version=None):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'sinter.py').write_text('', encoding='utf-8')
    if version:
        (folder / 'VERSION').write_text(version, encoding='utf-8')
    return folder


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')


# os, python, git, claude, code

def test_os_and_python_name_the_system_and_the_python_running_doctor(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    found = doctor.survey(a_zip(tmp_path), made)
    assert found['os'] == {'system': 'windows', 'detail': 'Windows-11-10.0.26100-SP0'}
    assert found['python'] == {'version': '3.12.4', 'command': 'C:/Tools/Python312/python.exe'}


def test_git_present_gives_its_version(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, answers={'git --version': Ran(0, 'git version 2.47.1.windows.1\n', '')})
    assert doctor.survey(a_zip(tmp_path), made)['git'] == {'present': True, 'version': '2.47.1.windows.1'}


def test_a_missing_tool_gives_null_never_a_failure(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)  # the runner starts nothing, which finds nothing
    found = doctor.survey(a_zip(tmp_path), made)
    assert found['git'] == {'present': False, 'version': None}
    assert found['claude'] == {'present': False, 'path': None, 'source': None, 'version': None}
    assert found['code'] == {'present': False, 'path': None}


def test_claude_on_path_wins_and_reports_its_version(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, which={'claude': 'C:/Tools/claude.exe', 'code': 'C:/Tools/code.cmd'},
                     answers={'claude.exe --version': Ran(0, '2.0.30 (Claude Code)\n', '')})
    found = doctor.survey(a_zip(tmp_path), made)
    assert found['claude'] == {'present': True, 'path': 'C:/Tools/claude.exe', 'source': 'path',
                               'version': '2.0.30'}
    assert found['code'] == {'present': True, 'path': 'C:/Tools/code.cmd'}


def extension(home: Path, folder: str, binary: str):
    path = home / folder / 'resources' / 'native-binary' / binary
    path.parent.mkdir(parents=True)
    path.write_bytes(b'')
    return path


def test_windows_without_a_cli_takes_the_newest_vscode_extension_binary(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    extensions = made.home / '.vscode' / 'extensions'
    extension(extensions, 'anthropic.claude-code-2.0.9-win32-x64', 'claude.exe')
    newest = extension(extensions, 'anthropic.claude-code-2.0.30-win32-x64', 'claude.exe')  # 30 > 9 as numbers
    found = doctor.survey(a_zip(tmp_path), made)['claude']
    assert found == {'present': True, 'path': newest.as_posix(), 'source': 'vscode-extension', 'version': '2.0.30'}


def test_windows_finds_the_extension_binary_under_vscode_insiders(tmp_path, monkeypatch):
    # j786 final review I2: win32 searched .vscode only; Insiders, with no claude on PATH, read as no Claude Code
    made, _ = probes(tmp_path, monkeypatch, answers={'claude.exe --version': Ran(0, '2.0.32 (Claude Code)\n', '')})
    binary = extension(made.home / '.vscode-insiders' / 'extensions', 'anthropic.claude-code-2.0.32-win32-x64',
                       'claude.exe')
    found = doctor.survey(a_zip(tmp_path), made)['claude']
    assert found == {'present': True, 'path': binary.as_posix(), 'source': 'vscode-extension', 'version': '2.0.32'}


def test_linux_finds_the_extension_binary_under_any_vscode_folder(tmp_path, monkeypatch):
    made, runner = probes(tmp_path, monkeypatch, platform='linux',
                          answers={'claude --version': Ran(0, '2.0.31 (Claude Code)\n', '')})
    binary = extension(made.home / '.vscode-server' / 'extensions', 'anthropic.claude-code-2.0.31-linux-x64', 'claude')
    found = doctor.survey(a_zip(tmp_path), made)['claude']
    assert found == {'present': True, 'path': binary.as_posix(), 'source': 'vscode-extension', 'version': '2.0.31'}


def test_doctor_finds_a_native_claude_in_local_bin(tmp_path, monkeypatch):
    # j48 spec 8: the native install puts claude in ~/.local/bin, often not on a headless host's PATH; it wins over an
    # extension binary, and PATH still wins over it.
    made, _ = probes(tmp_path, monkeypatch, platform='linux',
                     answers={'claude --version': Ran(0, '2.0.40 (Claude Code)\n', '')})
    native = made.home / '.local' / 'bin' / 'claude'
    native.parent.mkdir(parents=True)
    native.write_bytes(b'')
    extension(made.home / '.vscode-server' / 'extensions', 'anthropic.claude-code-2.0.31-linux-x64', 'claude')
    found = doctor.survey(a_zip(tmp_path), made)['claude']
    assert found == {'present': True, 'path': native.as_posix(), 'source': 'local-bin', 'version': '2.0.40'}
    windows, _ = probes(tmp_path, monkeypatch)
    (windows.home / '.local' / 'bin' / 'claude.exe').write_bytes(b'')
    assert doctor.survey(a_zip(tmp_path), windows)['claude']['path'] == native.with_name('claude.exe').as_posix()
    on_path, _ = probes(tmp_path, monkeypatch, which={'claude': 'C:/Tools/claude.exe'})
    assert doctor.survey(a_zip(tmp_path), on_path)['claude']['source'] == 'path'


def test_sandbox_is_config_sandbox_source(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, env={'SANDBOX_RUNTIME': '1'})
    assert doctor.survey(a_zip(tmp_path), made)['sandbox'] == 'SANDBOX_RUNTIME=1'
    made, _ = probes(tmp_path, monkeypatch)
    assert doctor.survey(a_zip(tmp_path), made)['sandbox'] is None


def test_marketplace_policy_is_the_managed_strict_known_marketplaces(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    assert doctor.survey(a_zip(tmp_path), made)['marketplace_policy'] is None
    policy = [{'source': 'github', 'repo': 'example-org/plugins'}]
    write_json(tmp_path / 'managed' / 'managed-settings.json', {'strictKnownMarketplaces': []})
    write_json(tmp_path / 'managed' / 'managed-settings.d' / '50-team.json', {'strictKnownMarketplaces': policy})
    assert doctor.survey(a_zip(tmp_path), made)['marketplace_policy'] == policy  # a drop-in overrides the base


def test_marketplace_policy_skips_a_hidden_drop_in(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    write_json(tmp_path / 'managed' / 'managed-settings.d' / '.hidden.json', {'strictKnownMarketplaces': []})
    assert doctor.survey(a_zip(tmp_path), made)['marketplace_policy'] is None


# sinter


def clone(tmp_path):
    folder = a_zip(tmp_path)
    (folder / '.git').mkdir(exist_ok=True)
    return folder


CLONE_ANSWERS = {'log -1': Ran(0, '0123456789abcdef0123456789abcdef01234567 2026-10-29\n', ''),
                 'remote get-url origin': Ran(0, 'https://example.com/team/Sinter.git\n', '')}


def test_a_clone_reports_its_commit_remote_and_reachable_remote(tmp_path, monkeypatch):
    made, runner = probes(tmp_path, monkeypatch, answers={**CLONE_ANSWERS, 'ls-remote': Ran(0, 'abc\tHEAD\n', '')})
    folder = clone(tmp_path)
    found = doctor.survey(folder, made)['sinter']
    assert found == {'folder': folder.as_posix(), 'kind': 'clone',
                     'version': '0123456789abcdef0123456789abcdef01234567 2026-10-29',
                     'remote': 'https://example.com/team/Sinter.git', 'remote_reachable': True,
                     'location': [], 'default_folder': (made.home / 'sinter').as_posix()}


def test_ls_remote_can_never_open_a_credential_prompt_and_has_a_ten_second_timeout(tmp_path, monkeypatch):
    made, runner = probes(tmp_path, monkeypatch, answers={**CLONE_ANSWERS, 'ls-remote': Ran(0, '', '')})
    doctor.survey(clone(tmp_path), made)
    [(args, env, timeout)] = [call for call in runner.calls if 'ls-remote' in call[0]]
    assert args[0] == 'git' and args[args.index('-c') + 1] == 'credential.interactive=false'
    assert env['GIT_TERMINAL_PROMPT'] == '0' and env['GCM_INTERACTIVE'] == 'never'
    assert timeout == 10


def test_ls_remote_refused_is_false_and_no_answer_is_unknown(tmp_path, monkeypatch):
    refused = Ran(128, '', 'remote: Repository not found.\nfatal: repository not found\n')
    made, _ = probes(tmp_path, monkeypatch, answers={**CLONE_ANSWERS, 'ls-remote': refused})
    assert doctor.survey(clone(tmp_path), made)['sinter']['remote_reachable'] is False
    proxy = Ran(128, '', 'fatal: unable to access: Received HTTP code 407 from proxy after CONNECT\n')
    made, _ = probes(tmp_path, monkeypatch, answers={**CLONE_ANSWERS, 'ls-remote': proxy})
    assert doctor.survey(clone(tmp_path), made)['sinter']['remote_reachable'] == 'unknown'
    made, _ = probes(tmp_path, monkeypatch, answers=CLONE_ANSWERS)  # ls-remote timed out or git is gone
    assert doctor.survey(clone(tmp_path), made)['sinter']['remote_reachable'] == 'unknown'


def test_a_zip_reads_version_and_tries_no_remote(tmp_path, monkeypatch):
    made, runner = probes(tmp_path, monkeypatch)
    folder = a_zip(tmp_path / 'My Files', version='0123456789abcdef0123456789abcdef01234567 2026-10-30\n')
    found = doctor.survey(folder, made)['sinter']
    assert found == {'folder': folder.as_posix(), 'kind': 'zip',
                     'version': '0123456789abcdef0123456789abcdef01234567 2026-10-30',
                     'remote': None, 'remote_reachable': 'unknown',
                     'location': [], 'default_folder': (made.home / 'sinter').as_posix()}
    assert not [call for call in runner.calls if 'ls-remote' in call[0]]
    assert doctor.survey(a_zip(tmp_path / 'GitHub zip'), made)['sinter']['version'] is None


# location

def test_sinter_block_carries_location_and_default_folder(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, platform=sys.platform)
    found = doctor.survey(a_zip(tmp_path), made)['sinter']
    assert found['location'] == []
    assert found['default_folder'] == (made.home / 'sinter').as_posix()


def test_location_lists_code_and_level(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, platform=sys.platform)
    cleaned = doctor.survey(a_zip(made.home / 'Downloads'), made)['sinter']
    assert cleaned['location'] == [{'code': 'cleaned', 'level': 'warn'}]
    (tmp_path / 'work' / '.git').mkdir(parents=True)
    inside = doctor.survey(a_zip(tmp_path / 'work'), made)['sinter']
    assert inside['location'] == [{'code': 'inside_repo', 'level': 'refuse'}]


def test_the_network_probe_runs_once_per_survey(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, platform=sys.platform)
    asked = []
    made = dataclasses.replace(made, network=lambda path: asked.append(path) or False)
    doctor.survey(a_zip(tmp_path), made)
    assert len(asked) == 1


# claude_dir

def test_claude_dir_reports_settings_record_plugins_and_unrecorded_parts(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    claude = made.home / '.claude'
    write_json(claude / 'settings.json', {})
    write_json(claude / 'sinter' / 'installed.json', {
        'machine': 'work', 'files': {'skills/ours/SKILL.md': 'x', 'hooks/ours.py': 'x', 'agents/ours.md': 'x'},
        'keep_local': ['skills/kept']})
    write_json(claude / 'plugins' / 'installed_plugins.json', {'version': 2, 'plugins': {
        'superpowers@claude-plugins-official': [{}], 'guard@team-mods': [{}]}})
    for rel in ('skills/ours/SKILL.md', 'skills/theirs/SKILL.md', 'skills/kept/SKILL.md', 'skills/synced/x.md',
                'hooks/ours.py', 'hooks/theirs.ps1', 'hooks/notes.txt', 'agents/ours.md', 'agents/theirs.md',
                'agents/other.md'):
        (claude / rel).parent.mkdir(parents=True, exist_ok=True)
        (claude / rel).write_text('', encoding='utf-8')
    found = doctor.survey(a_zip(tmp_path), made)['claude_dir']
    assert found == {'path': claude.as_posix(), 'exists': True, 'settings_json': True, 'record_machine': 'work',
                     'plugins': ['guard@team-mods', 'superpowers@claude-plugins-official'],
                     'unrecorded': {'skills': 1, 'agents': 2, 'hooks': 1}}


def test_an_empty_config_dir_gives_nulls_and_zeros(tmp_path, monkeypatch):
    empty = tmp_path / 'empty config'
    empty.mkdir()
    made, _ = probes(tmp_path, monkeypatch, env={'CLAUDE_CONFIG_DIR': str(empty)})
    found = doctor.survey(a_zip(tmp_path), made)['claude_dir']
    assert found == {'path': empty.as_posix(), 'exists': True, 'settings_json': False, 'record_machine': None,
                     'plugins': None, 'unrecorded': {'skills': 0, 'agents': 0, 'hooks': 0}}



def test_graphify_footprint_lists_what_upstreams_installer_left_and_is_empty_when_clean(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    claude, project = tmp_path / 'home' / '.claude', tmp_path / 'project'
    (project / 'CLAUDE.md').write_text('# Rules\n### graphify\nCode graph: graph.py callers first\n', encoding='utf-8')
    assert doctor.survey(a_zip(tmp_path), made)['graphify_footprint'] == []
    (claude / 'skills' / 'graphify').mkdir(parents=True)
    (claude / 'CLAUDE.md').write_text('mine\n\n# graphify\n- text\n', encoding='utf-8')
    (project / 'AGENTS.md').write_text('## graphify\n', encoding='utf-8')
    write_json(project / '.claude' / 'settings.json', {'hooks': {'PreToolUse': [{'hooks': [
        {'type': 'command', 'command': 'C:\\bin\\graphify.exe hook-guard read'}]}]}})
    write_json(project / '.codex' / 'hooks.json', {'hooks': {'PreToolUse': [{'matcher': 'Bash', 'hooks': [
        {'type': 'command', 'command': '"C:\\my bin\\graphify.exe" hook-check'}]}]}})
    assert doctor.survey(a_zip(tmp_path), made)['graphify_footprint'] == [config.posix(path) for path in (
        claude / 'CLAUDE.md', project / 'AGENTS.md', project / '.claude' / 'settings.json',
        project / '.codex' / 'hooks.json', claude / 'skills' / 'graphify')]


def test_a_relative_config_dir_is_reported_not_raised(tmp_path, monkeypatch):
    # j462: doctor reads any machine; a relative CLAUDE_CONFIG_DIR is a finding the setup skill reads
    made, _ = probes(tmp_path, monkeypatch, env={'CLAUDE_CONFIG_DIR': '~/.claude'})
    found = doctor.survey(a_zip(tmp_path), made)
    assert 'not an absolute path' in found['claude_config_problem']
    made, _ = probes(tmp_path, monkeypatch)
    assert 'claude_config_problem' not in doctor.survey(a_zip(tmp_path), made)


# folders

def entry(found, path: Path):
    [match] = [one for one in found['folders'] if one['path'] == path.as_posix()]
    return match


def test_named_home_children_are_candidates_in_any_case_with_their_repos(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    github = made.home / 'GitHub'
    for name, git in (('alpha', 'dir'), ('beta', 'file'), ('notes', None)):
        (github / name).mkdir(parents=True)
        if git == 'dir':
            (github / name / '.git').mkdir()
        elif git == 'file':
            (github / name / '.git').write_text('gitdir: elsewhere\n', encoding='utf-8')
    (made.home / 'dev').mkdir()
    (made.home / 'Music').mkdir()
    found = doctor.survey(a_zip(tmp_path), made)
    assert entry(found, github) == {'path': github.as_posix(), 'why': 'in home', 'repos': {
        'count': 2, 'names': ['alpha', 'beta']}, 'entries': 3, 'empty': False, 'partial': False, 'error': None}
    assert entry(found, made.home / 'dev')['empty'] is True
    assert (made.home / 'Music').as_posix() not in [one['path'] for one in found['folders']]


def test_the_sinter_folders_parent_is_a_candidate_unless_it_is_home(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    parent = tmp_path / 'Team Work'
    found = doctor.survey(a_zip(parent), made)
    assert entry(found, parent)['why'] == "the Sinter folder's parent"
    in_home = doctor.survey(a_zip(made.home), made)
    assert made.home.as_posix() not in [one['path'] for one in in_home['folders']]


def test_survey_leaves_out_the_sinter_folder(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    parent = tmp_path / 'Team Work'
    for name in ('one', 'two'):
        (parent / name / '.git').mkdir(parents=True)
    clone_folder = clone(parent)
    found = entry(doctor.survey(clone_folder, made), parent)
    assert found['repos']['count'] == 2 and found['entries'] == 2
    assert clone_folder.name not in found['repos']['names']


def test_a_parent_holding_only_the_clone_reads_empty(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    parent = tmp_path / 'Team Work'
    found = entry(doctor.survey(clone(parent), made), parent)
    assert found['empty'] is True and found['entries'] == 0 and found['repos']['count'] == 0


def session_probes(tmp_path, monkeypatch, session: Path):
    made, _ = probes(tmp_path, monkeypatch)
    return dataclasses.replace(made, cwd=lambda: session)


def a_repo(path: Path) -> Path:
    (path / '.git').mkdir(parents=True)
    return path


def test_session_folder_parent_is_a_candidate_when_it_is_a_repo(tmp_path, monkeypatch):
    session = a_repo(tmp_path / 'Elsewhere' / 'my-project')
    made = session_probes(tmp_path, monkeypatch, session)
    found = doctor.survey(a_zip(tmp_path / 'Team Work'), made)
    assert entry(found, session.parent)['why'] == "the session folder's parent"
    assert entry(found, session.parent)['repos'] == {'count': 1, 'names': ['my-project']}


def test_session_folder_parent_skips_home_and_drive_root(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    in_home = dataclasses.replace(made, cwd=lambda: a_repo(made.home / 'my-project'))
    found = doctor.survey(a_zip(tmp_path / 'Team Work'), in_home)
    assert made.home.as_posix() not in [one['path'] for one in found['folders']]
    anchor = Path(tmp_path.anchor)
    rooted = dataclasses.replace(made, cwd=lambda: anchor)  # parent of the anchor is itself
    assert anchor.as_posix() not in [one['path'] for one in doctor.survey(a_zip(tmp_path / 'Other'), rooted)['folders']]
    assert not doctor._is_candidate_parent(anchor, made)  # the survey half alone passes with no rule at all
    assert not doctor._is_candidate_parent(made.home, made)
    assert doctor._is_candidate_parent(tmp_path, made)


def test_session_folder_that_is_the_sinter_folder_adds_no_candidate(tmp_path, monkeypatch):
    folder = clone(tmp_path / 'Team Work')
    made = session_probes(tmp_path, monkeypatch, folder)
    found = doctor.survey(folder, made)
    assert [one['why'] for one in found['folders']] == ["the Sinter folder's parent"]


def test_session_folder_not_a_repo_adds_no_candidate(tmp_path, monkeypatch):
    session = tmp_path / 'Elsewhere' / 'plain'
    session.mkdir(parents=True)
    made = session_probes(tmp_path, monkeypatch, session)
    found = doctor.survey(a_zip(tmp_path / 'Team Work'), made)
    assert session.parent.as_posix() not in [one['path'] for one in found['folders']]


def test_a_session_folder_that_cannot_be_read_adds_no_candidate(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)

    def gone():
        raise FileNotFoundError('cwd deleted')
    found = doctor.survey(a_zip(tmp_path / 'Team Work'), dataclasses.replace(made, cwd=gone))
    assert [one['why'] for one in found['folders']] == ["the Sinter folder's parent"]


def test_a_drive_root_parent_is_no_candidate(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    anchor = Path(tmp_path.anchor)
    found = doctor.survey(anchor / 'Sinter-not-here', made)
    assert anchor.as_posix() not in [one['path'] for one in found['folders']]


def test_a_parent_that_is_also_a_named_home_child_is_one_entry_with_both_reasons(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    found = doctor.survey(a_zip(made.home / 'github'), made)
    assert entry(found, made.home / 'github')['why'] == "the Sinter folder's parent; in home"


def test_windows_takes_the_names_at_each_fixed_drive_root(tmp_path, monkeypatch):
    drive = tmp_path / 'D'
    (drive / 'Source').mkdir(parents=True)
    (drive / 'Games').mkdir()
    made, _ = probes(tmp_path, monkeypatch, drives=[drive])
    found = doctor.survey(a_zip(tmp_path), made)
    assert entry(found, drive / 'Source')['why'] == 'at a drive root'
    assert (drive / 'Games').as_posix() not in [one['path'] for one in found['folders']]


def test_linux_takes_its_shared_roots(tmp_path, monkeypatch):
    srv = tmp_path / 'srv'
    srv.mkdir()
    made, _ = probes(tmp_path, monkeypatch, platform='linux', linux_roots=[srv, tmp_path / 'absent'],
                     drives=[tmp_path])
    found = doctor.survey(a_zip(tmp_path / 'x'), made)
    assert entry(found, srv)['why'] == 'a shared Linux folder'
    assert (tmp_path / 'absent').as_posix() not in [one['path'] for one in found['folders']]


def test_the_recorded_root_is_a_candidate(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    root = tmp_path / 'projects-two'
    root.mkdir()
    write_json(made.home / '.claude' / 'sinter' / 'installed.json', {'machine': 'work', 'root': root.as_posix()})
    assert entry(doctor.survey(a_zip(tmp_path / 'x'), made), root)['why'] == 'the recorded root'


def test_the_recorded_machine_lists_root_counts_when_the_record_has_none(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    folder = a_zip(tmp_path / 'x')
    write_json(folder / 'machines' / 'work.json', {'root': '{home}/src'})
    (made.home / 'src').mkdir()
    write_json(made.home / '.claude' / 'sinter' / 'installed.json', {'machine': 'work'})
    assert entry(doctor.survey(folder, made), made.home / 'src')['why'] == 'the recorded root; in home'


def test_the_recorded_projects_folder_counts_when_the_list_file_is_gone(tmp_path, monkeypatch):
    # j104 review M1: a machine recorded under an old name, its root in the local list
    made, _ = probes(tmp_path, monkeypatch)
    (made.home / 'src').mkdir()
    write_json(made.home / '.claude' / 'sinter' / 'installed.json', {'machine': 'home', 'projects_folder': '{home}/src'})
    assert entry(doctor.survey(a_zip(tmp_path / 'x'), made), made.home / 'src')['why'] == 'the recorded root; in home'


def test_entries_stop_counting_at_1000(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    big = made.home / 'data'
    big.mkdir()
    for index in range(1001):
        (big / f'file{index}.txt').write_bytes(b'')
    assert entry(doctor.survey(a_zip(tmp_path), made), big)['entries'] == '1000+'
    (big / 'file0.txt').unlink()
    assert entry(doctor.survey(a_zip(tmp_path), made), big)['entries'] == 1000


def count_scandir(monkeypatch, folder: Path) -> list:
    """Patches os.scandir (pathlib's too): the returned list grows by each name pulled from `folder`'s listing."""
    pulled: list = []
    real = doctor.os.scandir

    class Counting:  # a context manager that yields entries, as os.scandir's result is
        def __init__(self, path='.'):
            self.path, self.listing = path, real(path)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.listing.close()

        def __iter__(self):
            for one in self.listing:
                if Path(self.path) == folder:
                    pulled.append(one.name)
                yield one

        def close(self):
            self.listing.close()

    monkeypatch.setattr(doctor.os, 'scandir', Counting)
    return pulled


def test_a_huge_home_is_never_read_whole_for_its_named_children(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, step=0.01)  # 3 s of budget = 300 clock reads
    for index in range(1100):
        (made.home / f'file{index}.txt').write_bytes(b'')
    pulled = count_scandir(monkeypatch, made.home)
    doctor.survey(a_zip(tmp_path / 'x'), made)
    assert len(pulled) < 1100


def test_a_candidate_past_the_budget_gets_no_folder_check(tmp_path, monkeypatch):
    """A recorded root on a dead network share: even is_dir can hang, so past the budget it is not checked."""
    made, _ = probes(tmp_path, monkeypatch, step=2.0)  # the budget is spent by the first candidate's check
    dead = tmp_path / 'dead-share' / 'projects'
    write_json(made.home / '.claude' / 'sinter' / 'installed.json', {'machine': 'work', 'root': dead.as_posix()})
    checked = []
    real = doctor.os.path.isdir
    monkeypatch.setattr(doctor.os.path, 'isdir', lambda path: checked.append(Path(path)) or real(path))
    found = entry(doctor.survey(a_zip(tmp_path / 'x'), made), dead)
    assert found['partial'] is True and found['why'] == 'the recorded root'
    assert dead not in checked


def test_a_folder_check_that_hangs_is_partial_and_the_survey_goes_on(tmp_path, monkeypatch):
    """j786 final review M7: isdir on a dead NFS or autofs mount has no timeout of its own (every Linux machine
    checks /data, /srv, /opt)."""
    import threading
    import time
    dead, srv = tmp_path / 'dead-nfs', tmp_path / 'srv'
    dead.mkdir()
    srv.mkdir()
    made, _ = probes(tmp_path, monkeypatch, platform='linux', linux_roots=[dead, srv])
    # The fake clock stands still: each folder is waited on for the whole budget in real time. The dead one costs it
    # all; the live one must finish inside it, and 0.2 s flaked on a loaded CI runner (j155).
    monkeypatch.setattr(doctor, 'FOLDER_BUDGET_S', 3.0)
    release = threading.Event()
    real = doctor.os.path.isdir

    def hanging(path):
        if Path(path) == dead:
            release.wait(10)
        return real(path)

    monkeypatch.setattr(doctor.os.path, 'isdir', hanging)
    started = time.monotonic()
    try:
        found = doctor.survey(a_zip(tmp_path / 'x'), made)
    finally:
        release.set()
    assert time.monotonic() - started < 15  # a hang: the 10 s release wait
    assert entry(found, dead) == {'path': dead.as_posix(), 'why': 'a shared Linux folder', 'repos': None,
                                  'entries': None, 'empty': None, 'partial': True, 'error': None}
    assert entry(found, srv)['partial'] is False


def test_a_huge_folder_is_never_read_whole(tmp_path, monkeypatch):
    """A listing that reads every name before the first (Path.iterdir: os.listdir) spends the budget on one folder."""
    made, _ = probes(tmp_path, monkeypatch)
    big = made.home / 'work'
    big.mkdir()
    for index in range(1100):
        (big / f'file{index}.txt').write_bytes(b'')
    pulled = count_scandir(monkeypatch, big)
    assert entry(doctor.survey(a_zip(tmp_path), made), big)['entries'] == '1000+'
    assert 1000 < len(pulled) <= 1001


def test_repos_are_counted_whole_and_named_up_to_50(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    big = made.home / 'repos'
    for index in range(51):
        (big / f'repo{index:02}' / '.git').mkdir(parents=True)
    found = entry(doctor.survey(a_zip(tmp_path), made), big)
    assert found['repos']['count'] == 51 and found['repos']['names'] == [f'repo{index:02}' for index in range(50)]


def test_past_the_three_second_budget_the_rest_is_partial(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    for name in ('code', 'dev', 'projects', 'repos', 'src', 'work'):
        (made.home / name).mkdir()
    real = doctor.os.scandir

    def slow(path='.'):  # a slow filesystem: each listing opened costs one second
        made.clock.now += 1.0
        return real(path)

    monkeypatch.setattr(doctor.os, 'scandir', slow)
    found = doctor.survey(a_zip(tmp_path / 'x'), made)['folders']
    late = [one for one in found if one['partial']]
    assert late and late[-1] == {'path': late[-1]['path'], 'why': 'in home', 'repos': None, 'entries': None,
                                 'empty': None, 'partial': True, 'error': None}
    assert not found[0]['partial']


# the bounded runner (review I1): a timeout holds even when a grandchild keeps the output pipe open

HOLDER = ('import subprocess, sys, time; '
          'subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"], stdout=sys.stdout, '
          'stderr=sys.stderr); time.sleep(8)')


def test_ls_remote_returns_within_its_timeout_when_a_grandchild_holds_the_pipe(tmp_path, monkeypatch):
    import sys
    import time
    monkeypatch.setattr(doctor, 'LS_REMOTE_TIMEOUT_S', 1)

    def runner(args, env, timeout):  # git log and remote answer at once; ls-remote is a real hung process tree
        if 'ls-remote' in args:
            return doctor.run_tool([sys.executable, '-c', HOLDER], env, timeout)
        return FakeRunner(CLONE_ANSWERS)(args, env, timeout)

    made, _ = probes(tmp_path, monkeypatch)
    made = dataclasses.replace(made, run=runner)
    started = time.monotonic()
    found = doctor.survey(clone(tmp_path), made)['sinter']
    assert time.monotonic() - started < 4  # 1 s timeout + the tree kill; the holder sleeps 8 s
    assert found['remote_reachable'] == 'unknown'


# through sinter.py

def run_doctor(world: World, monkeypatch):
    sinter = installer()
    real = doctor.default_probes
    project = world.home.parent / 'project'  # cwd: never this repo's settings
    project.mkdir(exist_ok=True)
    monkeypatch.setattr(doctor, 'default_probes', lambda env: dataclasses.replace(
        real(env), run=FakeRunner(), which=lambda name: None, drives=lambda: [], linux_roots=(),
        cwd=lambda: project, network=lambda path: False, temp_roots=(), exists=confined_exists(world.home.parent),
        realpath=lambda text: text))
    monkeypatch.setattr(sinter, '_context', lambda *args: (_ for _ in ()).throw(AssertionError('doctor used _context')))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = sinter.main(['doctor', '--json'], env=world.env, sinter_dir=world.sinter)
    return code, out.getvalue()


def test_an_unexpected_error_is_one_plain_line_and_exit_1(tmp_path, monkeypatch):
    world = World(tmp_path)
    monkeypatch.setattr(doctor, 'survey', lambda sinter, probes: {}['no such key'])
    code, out = run_doctor(world, monkeypatch)
    assert code == 1
    assert len(out.splitlines()) == 1 and out.startswith('doctor could not finish: ') and 'Traceback' not in out


def test_doctor_on_an_empty_config_dir_exits_0_and_prints_one_object(tmp_path, monkeypatch):
    world = World(tmp_path)
    empty = tmp_path / 'fresh'
    world.env['CLAUDE_CONFIG_DIR'] = str(empty)  # not even made yet
    monkeypatch.setattr(config, 'managed_folders', lambda: [])
    code, out = run_doctor(world, monkeypatch)
    assert code == 0
    found = json.loads(out)
    assert found['claude_dir']['exists'] is False and found['claude_dir']['record_machine'] is None
    assert set(found) == {'os', 'python', 'git', 'claude', 'code', 'surface', 'sandbox', 'marketplace_policy',
                          'sinter', 'claude_dir', 'folders', 'memory', 'graphify_footprint', 'antigravity'}


# antigravity block (j56 D5)

def gemini_plugin(home: Path) -> Path:
    return home / '.gemini' / 'config' / 'plugins' / 'sinter'


def installed_antigravity(tmp_path, monkeypatch):
    """A World with one real Antigravity apply under it (interpreter and agy stubbed); returns the World."""
    from sinterlib import antigravity
    from helpers import ROOT
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: '/usr/bin/python3')
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])
    world = World(tmp_path)
    for name in ('guard.py', 'guard_windows.py', 'guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py',
                 'guard_requests.py', 'guard_lexer.py', 'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py',
                 'guard_git_refs.py', 'guard_git.py', 'ag_hook.py', 'hooks.json', 'skills/sinter-inbox/SKILL.md'):
        world.sinter_file(f'harness/antigravity/{name}', (ROOT / 'harness' / 'antigravity' / name).read_bytes())
    for core in ('skills/sessions/skill/outside_hook_core.py',  # the board hook's core, shipped beside it (j361)
                 'skills/sessions/skill/outside_hook_paths.py',
                 'skills/sessions/skill/pi/pi_budget_start.py'):  # and its start-line spawn (rule budget)
        world.sinter_file(core, (ROOT / core).read_bytes())
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one'], 'harness': 'antigravity'})
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0, out
    return world


def test_doctor_old_keys_unchanged(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    before = doctor.survey(a_zip(tmp_path), made)
    assert list(before)[-1] == 'antigravity'
    assert set(before) == {'os', 'python', 'git', 'claude', 'code', 'surface', 'sandbox', 'marketplace_policy',
                           'sinter', 'claude_dir', 'folders', 'memory', 'graphify_footprint', 'antigravity'}
    (made.home / '.gemini' / 'config' / 'plugins' / 'sinter').mkdir(parents=True)
    (made.home / '.gemini' / 'sinter').mkdir(parents=True)
    (made.home / '.gemini' / 'sinter' / 'installed.json').write_text('{"machine": "m"}', encoding='utf-8')
    after = doctor.survey(a_zip(tmp_path), made)
    assert after['claude_dir'] == before['claude_dir']
    assert {key: after[key] for key in before if key != 'antigravity'} == \
        {key: before[key] for key in before if key != 'antigravity'}


def test_doctor_antigravity_bad_record_json(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    (made.home / '.gemini' / 'sinter').mkdir(parents=True)
    (made.home / '.gemini' / 'sinter' / 'installed.json').write_text('not json', encoding='utf-8')
    found = doctor.survey(a_zip(tmp_path), made)['antigravity']
    assert found['record'] is None and found['plugin'] == 'missing' and found['plugin_differing'] == 0
    write_json(made.home / '.gemini' / 'sinter' / 'installed.json', {'machine': 'm', 'files': {'a\u0000b': 'x'}})
    found = doctor.survey(a_zip(tmp_path), made)['antigravity']  # a NUL in a path: ValueError, never a failure
    assert found['record'] == {'machine': 'm', 'commit': None} and found['plugin_differing'] == 1


def test_doctor_antigravity_block_missing(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, which={'agy': '/opt/agy'})
    found = doctor.survey(a_zip(tmp_path), made)['antigravity']
    assert found == {'config_dir': {'path': (made.home / '.gemini' / 'config').as_posix(), 'exists': False},
                     'agy': '/opt/agy', 'record': None, 'plugin': 'missing', 'plugin_differing': 0,
                     'rules_bytes': None, 'rules_limit': 23000, 'guard': None}
    assert doctor.survey(a_zip(tmp_path), probes(tmp_path, monkeypatch)[0])['antigravity']['agy'] is None


def test_doctor_antigravity_block_installed(tmp_path, monkeypatch):
    world = installed_antigravity(tmp_path, monkeypatch)
    made, _ = probes(tmp_path, monkeypatch)
    found = doctor.survey(a_zip(tmp_path), made)['antigravity']
    root = gemini_plugin(world.home)
    assert found['config_dir']['exists'] is True
    assert found['plugin'] == 'installed' and found['plugin_differing'] == 0
    assert found['record'] == {'machine': 'home', 'commit': found['record']['commit']}
    assert found['guard'] == 'configured, unverified live'
    assert found['rules_bytes'] == len((root / 'rules' / 'AGENTS.md').read_bytes())
    (root / 'skills' / 's' / 'SKILL.md').write_bytes(b'edited')
    assert doctor.survey(a_zip(tmp_path), made)['antigravity']['plugin_differing'] == 1
    (root / 'skills' / 's' / 'SKILL.md').unlink()
    assert doctor.survey(a_zip(tmp_path), made)['antigravity']['plugin_differing'] == 1


def test_doctor_json_carries_the_antigravity_block(tmp_path, monkeypatch):
    world = World(tmp_path)
    code, out = run_doctor(world, monkeypatch)
    assert code == 0 and json.loads(out)['antigravity']['plugin'] == 'missing'


@pytest.mark.parametrize('record', ['not json', json.dumps({'machine': 'm', 'files': {'a\u0000b': 'x'}})])
def test_doctor_json_exits_0_with_a_bad_antigravity_record(tmp_path, monkeypatch, record):
    world = World(tmp_path)
    (world.home / '.gemini' / 'sinter').mkdir(parents=True)
    (world.home / '.gemini' / 'sinter' / 'installed.json').write_text(record, encoding='utf-8')
    code, out = run_doctor(world, monkeypatch)
    assert code == 0 and 'plugin_differing' in json.loads(out)['antigravity'], out


# memory key (j194 D6): auto memory on or off for the working project, why, and its folder; read only

KNOWN_LIMIT = 'note: memory is off in background sessions and in sessions another session started'


def memory_world(tmp_path, monkeypatch, env=None):
    """Probes with a made config dir and a git project as cwd; returns (probes, config dir, project)."""
    made, _ = probes(tmp_path, monkeypatch, env=env)
    claude = config.config_dir(made.env)
    claude.mkdir(parents=True, exist_ok=True)
    project = made.cwd()
    (project / '.git').mkdir(exist_ok=True)
    return made, claude, project


def memory_of(made):
    from sinterlib import doctor_memory
    return doctor_memory.memory_state(made, config.config_dir(made.env))


def test_memory_default_is_on(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    found = memory_of(made)
    assert found['enabled'] is True
    assert found['why'] == f'default on; {KNOWN_LIMIT}'
    assert set(found) == {'enabled', 'why', 'folder', 'writable'}


def test_memory_user_settings_false_turns_it_off(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(claude / 'settings.json', {'autoMemoryEnabled': False})
    found = memory_of(made)
    assert found['enabled'] is False
    assert found['why'] == f'user settings autoMemoryEnabled false; {KNOWN_LIMIT}'


def test_memory_project_settings_beat_user_settings(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(claude / 'settings.json', {'autoMemoryEnabled': True})
    write_json(project / '.claude' / 'settings.json', {'autoMemoryEnabled': False})
    found = memory_of(made)
    assert found['enabled'] is False and found['why'].startswith('project settings autoMemoryEnabled false; ')


def test_memory_project_local_settings_beat_project_settings(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(project / '.claude' / 'settings.json', {'autoMemoryEnabled': True})
    write_json(project / '.claude' / 'settings.local.json', {'autoMemoryEnabled': False})
    found = memory_of(made)
    assert found['enabled'] is False and found['why'].startswith('project local settings autoMemoryEnabled false; ')


def test_memory_managed_settings_beat_project_local_and_the_last_drop_in_wins(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(project / '.claude' / 'settings.local.json', {'autoMemoryEnabled': True})
    write_json(tmp_path / 'managed' / 'managed-settings.json', {'autoMemoryEnabled': True})
    write_json(tmp_path / 'managed' / 'managed-settings.d' / '10-a.json', {'autoMemoryEnabled': False})
    found = memory_of(made)
    assert found['enabled'] is False and found['why'].startswith('managed settings autoMemoryEnabled false (')
    assert '10-a.json' in found['why']
    write_json(tmp_path / 'managed' / 'managed-settings.d' / '20-b.json', {'autoMemoryEnabled': True})
    assert memory_of(made)['enabled'] is True


def test_memory_disable_claude_mds_turns_it_off_over_settings(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch, env={'CLAUDE_CODE_DISABLE_CLAUDE_MDS': '1'})
    write_json(tmp_path / 'managed' / 'managed-settings.json', {'autoMemoryEnabled': True})
    found = memory_of(made)
    assert found['enabled'] is False
    assert found['why'] == f'env CLAUDE_CODE_DISABLE_CLAUDE_MDS=1 (no CLAUDE.md or memory loaded); {KNOWN_LIMIT}'


def test_memory_env_disable_1_turns_it_off(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch, env={'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1'})
    write_json(claude / 'settings.json', {'autoMemoryEnabled': True})
    found = memory_of(made)
    assert found['enabled'] is False
    assert found['why'] == f'env CLAUDE_CODE_DISABLE_AUTO_MEMORY=1; {KNOWN_LIMIT}'


def test_memory_env_disable_0_forces_it_on_over_everything(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch, env={'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '0',
                                                                     'CLAUDE_CODE_DISABLE_CLAUDE_MDS': '1'})
    write_json(claude / 'settings.json', {'autoMemoryEnabled': False})
    write_json(tmp_path / 'managed' / 'managed-settings.json', {'autoMemoryEnabled': False})
    found = memory_of(made)
    assert found['enabled'] is True and found['why'].startswith('env CLAUDE_CODE_DISABLE_AUTO_MEMORY=0 (forced on); ')


def test_memory_settings_file_that_does_not_parse_is_skipped_and_named(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(claude / 'settings.json', {'autoMemoryEnabled': False})
    (project / '.claude').mkdir()
    (project / '.claude' / 'settings.json').write_text('{not json', encoding='utf-8')
    found = memory_of(made)
    assert found['enabled'] is False
    assert found['why'].startswith('user settings autoMemoryEnabled false; skipped unreadable ')
    assert 'project/.claude/settings.json' in found['why'] and found['why'].endswith(KNOWN_LIMIT)


def test_memory_folder_is_the_config_projects_key_memory_and_honours_the_git_root(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch, env={'CLAUDE_CONFIG_DIR': str(tmp_path / 'cfg')})
    claude = config.config_dir(made.env)
    deeper = project / 'src' / 'part'
    deeper.mkdir(parents=True)
    made = dataclasses.replace(made, cwd=lambda: deeper)
    key = re.sub(r'[^A-Za-z0-9]', '-', str(project))
    found = memory_of(made)
    assert found['folder'] == config.posix(claude / 'projects' / key / 'memory')
    assert found['writable'] is True  # nearest existing parent: the config dir


def test_memory_folder_of_a_linked_worktree_is_its_main_trees(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    admin = project / '.git' / 'worktrees' / 'side'
    admin.mkdir(parents=True)
    (admin / 'commondir').write_text('../..', encoding='utf-8')
    side = tmp_path / 'side'
    side.mkdir()
    (side / '.git').write_text(f'gitdir: {admin}', encoding='utf-8')
    made = dataclasses.replace(made, cwd=lambda: side)
    key = re.sub(r'[^A-Za-z0-9]', '-', str(project))
    assert memory_of(made)['folder'] == config.posix(claude / 'projects' / key / 'memory')


def test_memory_folder_honours_auto_memory_directory_and_project_dir_name(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch, env={'CLAUDE_CODE_PROJECT_DIR_NAME': 'named'})
    assert memory_of(made)['folder'] == config.posix(claude / 'projects' / 'named' / 'memory')
    write_json(project / '.claude' / 'settings.json', {'autoMemoryDirectory': str(tmp_path / 'shared')})
    assert memory_of(made)['folder'] == config.posix(claude / 'projects' / 'named' / 'memory')  # shared: ignored
    write_json(claude / 'settings.json', {'autoMemoryDirectory': str(tmp_path / 'user')})
    assert memory_of(made)['folder'] == config.posix(tmp_path / 'user')
    write_json(project / '.claude' / 'settings.local.json', {'autoMemoryDirectory': '~/mem'})
    assert memory_of(made)['folder'] == config.posix(made.home / 'mem')
    write_json(tmp_path / 'managed' / 'managed-settings.json', {'autoMemoryDirectory': str(tmp_path / 'policy')})
    assert memory_of(made)['folder'] == config.posix(tmp_path / 'policy')


def test_unwritable_folder_is_writable_false(tmp_path, monkeypatch):
    import os
    made, claude, project = memory_world(tmp_path, monkeypatch, env={'CLAUDE_CODE_PROJECT_DIR_NAME': 'p'})
    folder = claude / 'projects' / 'p' / 'memory'
    folder.mkdir(parents=True)
    real = os.access
    monkeypatch.setattr(os, 'access', lambda path, mode: False if Path(path) == folder else real(path, mode))
    found = memory_of(made)
    assert found['enabled'] is True and found['writable'] is False


def test_writable_is_null_when_no_folder_or_parent_exists(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(claude / 'settings.json', {'autoMemoryDirectory': 'Q:/no/such/drive/memory'})
    from sinterlib import doctor_memory
    monkeypatch.setattr(doctor_memory, '_nearest_existing', lambda path: None)
    assert memory_of(made)['writable'] is None


def test_absent_config_dir_is_not_checked_here(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch, env={'CLAUDE_CONFIG_DIR': str(tmp_path / 'absent')})
    found = memory_of(made)
    assert found == {'enabled': None, 'why': f'not checked here; {KNOWN_LIMIT}', 'folder': None, 'writable': None}
    assert not (tmp_path / 'absent').exists()


def test_read_only_config_dir_is_not_checked_here(tmp_path, monkeypatch):
    import os
    made, claude, project = memory_world(tmp_path, monkeypatch)
    real = os.access
    monkeypatch.setattr(os, 'access', lambda path, mode: False if Path(path) == claude else real(path, mode))
    found = memory_of(made)
    assert found['enabled'] is None and found['why'].startswith('not checked here')


def tree(root: Path) -> dict:
    return {config.posix(path.relative_to(root)): (path.is_dir(), path.read_bytes() if path.is_file() else None)
            for path in sorted(root.rglob('*'))}


def test_memory_check_writes_nothing(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(claude / 'settings.json', {'autoMemoryEnabled': True, 'autoMemoryDirectory': str(tmp_path / 'm')})
    write_json(project / '.claude' / 'settings.local.json', {'autoMemoryEnabled': False})
    (project / '.claude' / 'settings.json').write_text('{bad', encoding='utf-8')
    write_json(tmp_path / 'managed' / 'managed-settings.d' / 'a.json', {'other': 1})
    sinter = a_zip(tmp_path)
    before = tree(tmp_path)
    memory_of(made)
    doctor.survey(sinter, made)
    assert tree(tmp_path) == before


def test_survey_carries_the_memory_key_after_folders(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    found = doctor.survey(a_zip(tmp_path), made)
    keys = list(found)
    assert keys.index('memory') == keys.index('folders') + 1 and keys[-1] == 'antigravity'
    assert found['memory']['enabled'] is True


def _sessions_project_key_of():
    """sessions' own project_key_of, compiled from its source: sinterlib never imports sessions code, nor does this."""
    import ast
    from pathlib import PurePath
    from helpers import ROOT
    source = (ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_tokens_jobs.py').read_text(encoding='utf-8')
    node = next(item for item in ast.parse(source).body
                if isinstance(item, ast.FunctionDef) and item.name == 'project_key_of')
    space = {'re': re, 'PurePath': PurePath}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'project_key_of', 'exec'), space)
    return space['project_key_of']


def test_memory_folder_key_matches_sessions_project_key_of():
    from pathlib import PurePosixPath, PureWindowsPath
    from sinterlib import doctor_memory
    theirs = _sessions_project_key_of()
    for sample in (PureWindowsPath('C:/Dev/Sinter'), PureWindowsPath('D:/a b/c_d.e'), PurePosixPath('/home/u/my.repo'),
                   PurePosixPath('/srv/x-y/Z9')):
        assert doctor_memory.project_key(sample) == theirs(sample)


def test_memory_cwd_without_git_is_its_own_project(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    loose = tmp_path / 'loose' / 'folder'
    loose.mkdir(parents=True)
    made = dataclasses.replace(made, cwd=lambda: loose)
    key = re.sub(r'[^A-Za-z0-9]', '-', str(loose))
    assert memory_of(made)['folder'] == config.posix(claude / 'projects' / key / 'memory')


def test_memory_cwd_that_raises_is_not_checked_and_never_raises(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)

    def deleted():
        raise FileNotFoundError(2, 'working folder deleted')

    found = memory_of(dataclasses.replace(made, cwd=deleted))
    assert found['enabled'] is None and found['folder'] is None and found['writable'] is None
    assert found['why'] == f'not checked here: working folder unreadable; {KNOWN_LIMIT}'


def test_memory_walk_that_meets_a_permission_error_never_raises(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    real = Path.exists

    def exists(self, *args, **kwargs):
        if self.name == '.git':
            raise PermissionError(13, 'no search permission', str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'exists', exists)
    found = memory_of(made)  # no .git readable: cwd is its own project
    assert found['enabled'] is True
    assert found['folder'] == config.posix(claude / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', str(project)) / 'memory')


def test_writable_is_null_on_a_drive_that_does_not_exist(tmp_path, monkeypatch):
    import os
    import string
    absent = next((letter for letter in reversed(string.ascii_uppercase) if not os.path.exists(f'{letter}:/')), None)
    if os.name != 'nt' or absent is None:
        pytest.skip('needs a Windows drive letter with no drive')
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(claude / 'settings.json', {'autoMemoryDirectory': f'{absent}:/no/such/memory'})
    found = memory_of(made)  # the real nearest-parent walk: not even the drive root exists
    assert found['folder'] == f'{absent}:/no/such/memory' and found['writable'] is None


def test_memory_unparsable_managed_file_is_skipped_and_named(tmp_path, monkeypatch):
    made, claude, project = memory_world(tmp_path, monkeypatch)
    write_json(claude / 'settings.json', {'autoMemoryEnabled': False})
    (tmp_path / 'managed').mkdir()
    (tmp_path / 'managed' / 'managed-settings.json').write_text('{bad', encoding='utf-8')
    found = memory_of(made)
    assert found['enabled'] is False
    assert found['why'].startswith('user settings autoMemoryEnabled false; skipped unreadable ')
    assert 'managed/managed-settings.json' in found['why']


def _sessions_main_tree():
    """sessions' own main_tree, compiled from its source, as _sessions_project_key_of does."""
    import ast
    import os
    from helpers import ROOT
    source = (ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_tokens_jobs.py').read_text(encoding='utf-8')
    node = next(item for item in ast.parse(source).body
                if isinstance(item, ast.FunctionDef) and item.name == 'main_tree')
    space = {'os': os, 'Path': Path}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'main_tree', 'exec'), space)
    return space['main_tree']


def test_memory_main_tree_matches_sessions_main_tree(tmp_path):
    from sinterlib import doctor_memory
    theirs = _sessions_main_tree()
    main = tmp_path / 'main'
    admin = main / '.git' / 'worktrees' / 'side'
    admin.mkdir(parents=True)
    (admin / 'commondir').write_text('../..', encoding='utf-8')
    absolute, relative, no_commondir, not_gitdir, plain = (tmp_path / name for name in
                                                           ('absolute', 'relative', 'nocommon', 'notgitdir', 'plain'))
    for folder in (absolute, relative, no_commondir, not_gitdir, plain):
        folder.mkdir()
    (absolute / '.git').write_text(f'gitdir: {admin}', encoding='utf-8')
    (relative / '.git').write_text('gitdir: ../main/.git/worktrees/side', encoding='utf-8')
    (no_commondir / '.git').write_text(f'gitdir: {tmp_path / "missing"}', encoding='utf-8')
    (not_gitdir / '.git').write_text('something else', encoding='utf-8')
    for folder in (main, absolute, relative, no_commondir, not_gitdir, plain):
        assert doctor_memory.main_tree(folder) == theirs(folder), folder.name
    assert doctor_memory.main_tree(absolute) == main


# surface (j387 5b): CLAUDE_CODE_ENTRYPOINT as-is, plus a plain name where known

@pytest.mark.parametrize('value, name', [('cli', 'CLI'), ('vscode', 'VS Code'), ('claude-vscode', 'VS Code'),
                                         ('desktop', 'Desktop Code tab'), ('claude-desktop', 'Desktop Code tab'),
                                         ('sdk-py', 'Agent SDK'), ('sdk-ts', 'Agent SDK'),
                                         ('something-new', 'unknown (something-new)')])
def test_surface_shows_the_entrypoint_and_its_plain_name(tmp_path, monkeypatch, value, name):
    made, _ = probes(tmp_path, monkeypatch, env={'CLAUDE_CODE_ENTRYPOINT': value})
    assert doctor.survey(a_zip(tmp_path), made)['surface'] == {'entrypoint': value, 'name': name}


def test_surface_unset_is_not_in_a_claude_session(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    found = doctor.survey(a_zip(tmp_path), made)
    assert found['surface'] == {'entrypoint': None, 'name': 'not in a Claude session'}
    keys = list(found)
    assert keys.index('surface') == keys.index('code') + 1
