"""cide.py doctor --json (j786 D2): a read-only survey before any install. Every probe is injected (runner, which,
drives, clock, Linux roots), so these tests start no program and touch no network."""
import dataclasses
import io
import json
import contextlib
from pathlib import Path

import pytest

from helpers import World
from cidelib import config, doctor
from cidelib.doctor import Probes, Ran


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
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    runner = FakeRunner(answers)
    made = Probes(env={'USERPROFILE': str(home), 'HOME': str(home), **(env or {})}, home=home, platform=platform,
                  run=runner, which=lambda name: (which or {}).get(name), drives=lambda: list(drives),
                  clock=FakeClock(step), python=('3.12.4', 'C:/Tools/Python312/python.exe'),
                  os_detail='Windows-11-10.0.26100-SP0', linux_roots=tuple(linux_roots))
    return made, runner


def a_zip(tmp_path, name='CIDE', version=None):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'cide.py').write_text('', encoding='utf-8')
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


# cide


def clone(tmp_path):
    folder = a_zip(tmp_path)
    (folder / '.git').mkdir(exist_ok=True)
    return folder


CLONE_ANSWERS = {'log -1': Ran(0, '0123456789abcdef0123456789abcdef01234567 2026-10-29\n', ''),
                 'remote get-url origin': Ran(0, 'https://example.com/team/CIDE.git\n', '')}


def test_a_clone_reports_its_commit_remote_and_reachable_remote(tmp_path, monkeypatch):
    made, runner = probes(tmp_path, monkeypatch, answers={**CLONE_ANSWERS, 'ls-remote': Ran(0, 'abc\tHEAD\n', '')})
    folder = clone(tmp_path)
    found = doctor.survey(folder, made)['cide']
    assert found == {'folder': folder.as_posix(), 'kind': 'clone',
                     'version': '0123456789abcdef0123456789abcdef01234567 2026-10-29',
                     'remote': 'https://example.com/team/CIDE.git', 'remote_reachable': True}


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
    assert doctor.survey(clone(tmp_path), made)['cide']['remote_reachable'] is False
    proxy = Ran(128, '', 'fatal: unable to access: Received HTTP code 407 from proxy after CONNECT\n')
    made, _ = probes(tmp_path, monkeypatch, answers={**CLONE_ANSWERS, 'ls-remote': proxy})
    assert doctor.survey(clone(tmp_path), made)['cide']['remote_reachable'] == 'unknown'
    made, _ = probes(tmp_path, monkeypatch, answers=CLONE_ANSWERS)  # ls-remote timed out or git is gone
    assert doctor.survey(clone(tmp_path), made)['cide']['remote_reachable'] == 'unknown'


def test_a_zip_reads_version_and_tries_no_remote(tmp_path, monkeypatch):
    made, runner = probes(tmp_path, monkeypatch)
    folder = a_zip(tmp_path / 'My Files', version='0123456789abcdef0123456789abcdef01234567 2026-10-30\n')
    found = doctor.survey(folder, made)['cide']
    assert found == {'folder': folder.as_posix(), 'kind': 'zip',
                     'version': '0123456789abcdef0123456789abcdef01234567 2026-10-30',
                     'remote': None, 'remote_reachable': 'unknown'}
    assert not [call for call in runner.calls if 'ls-remote' in call[0]]
    assert doctor.survey(a_zip(tmp_path / 'GitHub zip'), made)['cide']['version'] is None


# claude_dir

def test_claude_dir_reports_settings_record_plugins_and_unrecorded_parts(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    claude = made.home / '.claude'
    write_json(claude / 'settings.json', {})
    write_json(claude / 'cide' / 'installed.json', {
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


def test_the_cide_folders_parent_is_a_candidate_unless_it_is_home(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    parent = tmp_path / 'Team Work'
    found = doctor.survey(a_zip(parent), made)
    assert entry(found, parent)['why'] == "the CIDE folder's parent"
    in_home = doctor.survey(a_zip(made.home), made)
    assert made.home.as_posix() not in [one['path'] for one in in_home['folders']]


def test_a_drive_root_parent_is_no_candidate(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    anchor = Path(tmp_path.anchor)
    found = doctor.survey(anchor / 'CIDE-not-here', made)
    assert anchor.as_posix() not in [one['path'] for one in found['folders']]


def test_a_parent_that_is_also_a_named_home_child_is_one_entry_with_both_reasons(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    found = doctor.survey(a_zip(made.home / 'github'), made)
    assert entry(found, made.home / 'github')['why'] == "the CIDE folder's parent; in home"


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
    write_json(made.home / '.claude' / 'cide' / 'installed.json', {'machine': 'work', 'root': root.as_posix()})
    assert entry(doctor.survey(a_zip(tmp_path / 'x'), made), root)['why'] == 'the recorded root'


def test_the_recorded_machine_lists_root_counts_when_the_record_has_none(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    folder = a_zip(tmp_path / 'x')
    write_json(folder / 'machines' / 'work.json', {'root': '{home}/src'})
    (made.home / 'src').mkdir()
    write_json(made.home / '.claude' / 'cide' / 'installed.json', {'machine': 'work'})
    assert entry(doctor.survey(folder, made), made.home / 'src')['why'] == 'the recorded root; in home'


def test_the_recorded_projects_folder_counts_when_the_list_file_is_gone(tmp_path, monkeypatch):
    # j104 review M1: a machine recorded under an old name, its root in the local list
    made, _ = probes(tmp_path, monkeypatch)
    (made.home / 'src').mkdir()
    write_json(made.home / '.claude' / 'cide' / 'installed.json', {'machine': 'home', 'projects_folder': '{home}/src'})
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
    write_json(made.home / '.claude' / 'cide' / 'installed.json', {'machine': 'work', 'root': dead.as_posix()})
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
    found = doctor.survey(clone(tmp_path), made)['cide']
    assert time.monotonic() - started < 4  # 1 s timeout + the tree kill; the holder sleeps 8 s
    assert found['remote_reachable'] == 'unknown'


# through cide.py

def run_doctor(world: World, monkeypatch):
    import cide
    real = doctor.default_probes
    monkeypatch.setattr(doctor, 'default_probes', lambda env: dataclasses.replace(
        real(env), run=FakeRunner(), which=lambda name: None, drives=lambda: [], linux_roots=()))
    monkeypatch.setattr(cide, '_context', lambda *args: (_ for _ in ()).throw(AssertionError('doctor used _context')))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cide.main(['doctor', '--json'], env=world.env, cide_dir=world.cide)
    return code, out.getvalue()


def test_an_unexpected_error_is_one_plain_line_and_exit_1(tmp_path, monkeypatch):
    world = World(tmp_path)
    monkeypatch.setattr(doctor, 'survey', lambda cide, probes: {}['no such key'])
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
    assert set(found) == {'os', 'python', 'git', 'claude', 'code', 'sandbox', 'marketplace_policy', 'cide',
                          'claude_dir', 'folders', 'antigravity'}


# antigravity block (j56 D5)

def gemini_plugin(home: Path) -> Path:
    return home / '.gemini' / 'config' / 'plugins' / 'cide'


def installed_antigravity(tmp_path, monkeypatch):
    """A World with one real Antigravity apply under it (interpreter and agy stubbed); returns the World."""
    from cidelib import antigravity
    from helpers import ROOT
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: '/usr/bin/python3')
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])
    world = World(tmp_path)
    for name in ('guard.py', 'hooks.json', 'skills/cide-inbox/SKILL.md'):
        world.cide_file(f'harness/antigravity/{name}', (ROOT / 'harness' / 'antigravity' / name).read_bytes())
    world.cide_file('skills/s/skill/SKILL.md', 'S')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one'], 'harness': 'antigravity'})
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 0, out
    return world


def test_doctor_old_keys_unchanged(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    before = doctor.survey(a_zip(tmp_path), made)
    assert list(before)[-1] == 'antigravity'
    assert set(before) == {'os', 'python', 'git', 'claude', 'code', 'sandbox', 'marketplace_policy', 'cide',
                           'claude_dir', 'folders', 'antigravity'}
    (made.home / '.gemini' / 'config' / 'plugins' / 'cide').mkdir(parents=True)
    (made.home / '.gemini' / 'cide').mkdir(parents=True)
    (made.home / '.gemini' / 'cide' / 'installed.json').write_text('{"machine": "m"}', encoding='utf-8')
    after = doctor.survey(a_zip(tmp_path), made)
    assert after['claude_dir'] == before['claude_dir']
    assert {key: after[key] for key in before if key != 'antigravity'} == \
        {key: before[key] for key in before if key != 'antigravity'}


def test_doctor_antigravity_bad_record_json(tmp_path, monkeypatch):
    made, _ = probes(tmp_path, monkeypatch)
    (made.home / '.gemini' / 'cide').mkdir(parents=True)
    (made.home / '.gemini' / 'cide' / 'installed.json').write_text('not json', encoding='utf-8')
    found = doctor.survey(a_zip(tmp_path), made)['antigravity']
    assert found['record'] is None and found['plugin'] == 'missing' and found['plugin_differing'] == 0
    write_json(made.home / '.gemini' / 'cide' / 'installed.json', {'machine': 'm', 'files': {'a\u0000b': 'x'}})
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
    (world.home / '.gemini' / 'cide').mkdir(parents=True)
    (world.home / '.gemini' / 'cide' / 'installed.json').write_text(record, encoding='utf-8')
    code, out = run_doctor(world, monkeypatch)
    assert code == 0 and 'plugin_differing' in json.loads(out)['antigravity'], out
