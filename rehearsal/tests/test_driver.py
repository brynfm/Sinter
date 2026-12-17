"""Install rehearsal driver, Task 14b1: preflight (token, hooks, managed policy, claude, git, name collisions, url),
CLI (store-token, delete-token, remote; no parent override) and the driver's post facts / default snapshot seams.
Every system seam injected: no real home, registry, process list, claude or git."""
import json
import os
import subprocess
import sys
import threading
import warnings
from datetime import datetime
from pathlib import Path

import pytest

import child
import driver_facts
import rehearse_install
from remote import RemoteInfo
from witness import WitnessError

FAKE_TOKEN = 'sk-' + 'ant-oat01-' + 'zorboQuux' * 6
SID = 'S-1-5-21-1111-2222-3333-1001'
NOW = datetime(2026, 12, 7, 10, 15, 0)


@pytest.fixture(autouse=True)
def restore_hooks(monkeypatch):
    """preflight installs redacting hooks process-wide: put the originals back after each test."""
    monkeypatch.setattr(sys, 'excepthook', sys.excepthook)
    monkeypatch.setattr(threading, 'excepthook', threading.excepthook)
    monkeypatch.setattr(sys, 'unraisablehook', sys.unraisablehook)
    monkeypatch.setattr(warnings, 'showwarning', warnings.showwarning)


def make_env(tmp_path: Path, user: str = 'zorbo', machine: str = 'ZORBO-PC') -> dict[str, str]:
    home = tmp_path / 'realhome' / 'zorbohome'
    for folder in (home / 'AppData' / 'Local', home / 'AppData' / 'Roaming', home / 'AppData' / 'Local' / 'Temp'):
        folder.mkdir(parents=True, exist_ok=True)
    temp = str(home / 'AppData' / 'Local' / 'Temp')
    return {'USERPROFILE': str(home), 'HOME': str(home), 'APPDATA': str(home / 'AppData' / 'Roaming'),
            'LOCALAPPDATA': str(home / 'AppData' / 'Local'), 'TEMP': temp, 'TMP': temp, 'SystemRoot': r'C:\Windows',
            'USERNAME': user, 'COMPUTERNAME': machine, 'PATH': ''}


def store_fake_token(env: dict[str, str], data: bytes | None = None) -> Path:
    path = Path(env['LOCALAPPDATA']) / 'sinter-rehearsal' / 'token'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(FAKE_TOKEN.encode('utf-8') if data is None else data)
    return path


class FakeRun:
    """Records (argv, kwargs); whoami answers a csv row, everything else exits 0 with empty output."""

    def __init__(self):
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, argv, **kwargs):
        argv = [str(part) for part in argv]
        self.calls.append((argv, kwargs))
        if argv[0].lower().endswith('whoami.exe'):
            return subprocess.CompletedProcess(argv, 0, f'"zorbo-pc\\zorbo","{SID}"\n', '')
        return subprocess.CompletedProcess(argv, 0, '', '')


class Programs:
    def __init__(self, tmp_path: Path):
        self.claude = tmp_path / 'programs' / 'claude' / 'claude.exe'
        self.git = tmp_path / 'programs' / 'Git' / 'cmd' / 'git.exe'
        for path in (self.claude, self.git):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'')

    def which(self, name):
        return {'claude': str(self.claude), 'git': str(self.git)}.get(name)


def never(*_args, **_kwargs):
    raise AssertionError('called before preflight passed')


def run_driver(tmp_path, env, programs, managed=lambda: [], url=None):
    run_tool = FakeRun()
    parent = tmp_path / 'parent'
    code = rehearse_install.run('install', 'c' * 40, url, programs.claude, 1, False, parent=parent,
                                report_parent=tmp_path / 'reports', spawner=never, env=env, run_tool=run_tool,
                                which=programs.which, processes=never, take_snapshot=never, now=lambda: NOW,
                                managed=managed, remote_maker=never, probe_runner=never, watchdog_factory=never,
                                python=Path(sys.executable))
    return code, run_tool, parent


# --- resolve_claude -------------------------------------------------------------------------------------------

def test_resolve_claude_refuses_extension_binary_and_cmd(tmp_path):
    extension = (tmp_path / '.vscode' / 'extensions' / 'anthropic.claude-code-2.1.0-win32-x64' / 'resources'
                 / 'native-binary' / 'claude.exe')
    npm = tmp_path / 'npm' / 'claude.cmd'
    plain = tmp_path / 'bin' / 'claude.exe'
    for path in (extension, npm, plain):
        path.parent.mkdir(parents=True)
        path.write_bytes(b'')
    with pytest.raises(rehearse_install.CannotRun, match='extension'):
        rehearse_install.resolve_claude(extension, which=never, platform='win32')
    with pytest.raises(rehearse_install.CannotRun, match='extension'):
        rehearse_install.resolve_claude(None, which=lambda name: str(extension), platform='win32')
    with pytest.raises(rehearse_install.CannotRun, match=r'\.exe'):
        rehearse_install.resolve_claude(None, which=lambda name: str(npm), platform='win32')
    with pytest.raises(rehearse_install.CannotRun, match='--claude'):
        rehearse_install.resolve_claude(None, which=lambda name: None, platform='win32')
    with pytest.raises(rehearse_install.CannotRun, match='not found'):
        rehearse_install.resolve_claude(tmp_path / 'missing' / 'claude.exe', which=never, platform='win32')
    assert rehearse_install.resolve_claude(plain, which=never, platform='win32') == plain
    assert rehearse_install.resolve_claude(None, which=lambda name: str(plain), platform='win32') == plain
    assert rehearse_install.resolve_claude(npm, which=never, platform='linux') == npm


# --- preflight through run() ----------------------------------------------------------------------------------

def test_no_token_is_cannot_run(tmp_path, capsys):
    env, programs = make_env(tmp_path), Programs(tmp_path)
    hook = sys.excepthook
    code, run_tool, parent = run_driver(tmp_path, env, programs, managed=never)
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN
    assert 'CANNOT RUN' in err and 'store-token' in err
    assert sys.excepthook is hook  # hooks need the token: none installed yet
    assert not parent.exists() and run_tool.calls == []


def test_unreadable_token_is_cannot_run(tmp_path, capsys):
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env, b'\xff\xfe' + b'zorbo')
    code, run_tool, parent = run_driver(tmp_path, env, programs, managed=never)
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'not UTF-8' in err
    assert not parent.exists() and run_tool.calls == []


def test_managed_hooks_off_is_cannot_run(tmp_path, capsys):
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    managed_file = tmp_path / 'managed' / 'managed-settings.json'
    managed_file.parent.mkdir()
    managed_file.write_text(json.dumps({'disableAllHooks': True}), encoding='utf-8')
    code, run_tool, parent = run_driver(tmp_path, env, programs, managed=lambda: [managed_file])
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN
    assert 'disableAllHooks' in err and FAKE_TOKEN not in err
    assert not parent.exists() and run_tool.calls == []


def test_name_collision_is_cannot_run(tmp_path, capsys):
    env, programs = make_env(tmp_path, user='dev'), Programs(tmp_path)
    store_fake_token(env)
    code, run_tool, parent = run_driver(tmp_path, env, programs)
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN
    line = next(line for line in err.splitlines() if 'CANNOT RUN' in line)
    assert "'dev'" in line
    assert not parent.exists() and run_tool.calls == []


def test_url_other_than_github_repo_is_cannot_run(tmp_path, capsys):
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    code, run_tool, parent = run_driver(tmp_path, env, programs, url='https://gitlab.com/zorbo/sinter')
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'github.com' in capsys.readouterr().err
    assert not parent.exists() and run_tool.calls == []


def test_preflight_passes_and_redacting_hooks_hold_the_token(tmp_path, capsys):
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    checked = rehearse_install.preflight('https://github.com/zorbo/sinter/', None, env=env, which=programs.which,
                                         managed=lambda: [], python=Path(sys.executable))
    assert checked.claude == programs.claude
    assert checked.git == programs.git and checked.git_root == programs.git.parent.parent
    assert checked.web is True
    assert checked.url_allow == ('https://github.com/zorbo/sinter', 'https://raw.githubusercontent.com/zorbo/sinter')
    assert checked.roots.user == 'zorbo' and checked.roots.machine == 'ZORBO-PC'
    assert checked.roots.real_home == env['USERPROFILE'] and checked.roots.stage == ''
    assert checked.roots.programs['<git-dir>'] == str(programs.git.parent.parent)
    assert FAKE_TOKEN not in repr(checked)
    env['USERPROFILE'] = 'changed later'
    assert checked.env['USERPROFILE'] != 'changed later'  # captured before any confinement
    sys.excepthook(ValueError, ValueError('leak ' + FAKE_TOKEN), None)
    err = capsys.readouterr().err
    assert 'ValueError: leak' in err and FAKE_TOKEN not in err


def test_preflight_without_url_has_no_web(tmp_path):
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    checked = rehearse_install.preflight(None, programs.claude, env=env, which=programs.which, managed=lambda: [],
                                         python=Path(sys.executable))
    assert checked.web is False and checked.url_allow == ()


def test_git_root_walks_up_to_the_git_for_windows_folder(tmp_path):
    cmd_layout = tmp_path / 'a' / 'Git' / 'cmd' / 'git.exe'
    mingw = tmp_path / 'b' / 'Git' / 'mingw64' / 'bin' / 'git.exe'
    lone = tmp_path / 'c' / 'tools' / 'git.exe'
    (tmp_path / 'b' / 'Git' / 'usr' / 'bin').mkdir(parents=True)
    for path in (cmd_layout, mingw, lone):
        path.parent.mkdir(parents=True)
        path.write_bytes(b'')
    assert rehearse_install.git_root_of(cmd_layout) == tmp_path / 'a' / 'Git'
    assert rehearse_install.git_root_of(mingw) == tmp_path / 'b' / 'Git'
    with pytest.raises(rehearse_install.CannotRun, match='Git for Windows'):
        rehearse_install.git_root_of(lone)
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    which = {'claude': str(programs.claude), 'git': str(mingw)}.get
    checked = rehearse_install.preflight(None, None, env=env, which=which, managed=lambda: [],
                                         python=Path(sys.executable))
    assert checked.git == mingw and checked.git_root == tmp_path / 'b' / 'Git'
    assert checked.roots.programs['<git-dir>'] == str(tmp_path / 'b' / 'Git')


@pytest.mark.parametrize('url', ['http://github.com/zorbo/sinter', 'https://github.com/zorbo',
                                 'https://github.com/zorbo/sinter.git', 'https://github.com/zorbo/sinter/tree/main',
                                 'https://github.com.evil/zorbo/sinter', 'https://github.com/zorbo/..'])
def test_github_url_allow_refuses_other_forms(url):
    with pytest.raises(rehearse_install.CannotRun, match='github.com'):
        rehearse_install.github_url_allow(url)


def test_hooks_off_by_policy(tmp_path):
    def settings(name, value):
        path = tmp_path / name
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf-8')
        return path

    assert rehearse_install.hooks_off_by_policy([settings('a.json', {'disableAllHooks': True})])
    assert rehearse_install.hooks_off_by_policy([settings('b.json', {'allowManagedHooksOnly': True})])
    assert not rehearse_install.hooks_off_by_policy([settings('c.json', {'disableAllHooks': False}),
                                                     settings('d.json', '{not json'), settings('e.json', '[1]'),
                                                     tmp_path / 'missing.json'])
    folder = tmp_path / 'unreadable.json'
    folder.mkdir()
    assert rehearse_install.hooks_off_by_policy([folder])  # cannot read = cannot prove hooks on


# --- CLI --------------------------------------------------------------------------------------------------------

def _subparsers(parser):
    return next(action for action in parser._actions if hasattr(action, 'choices') and action.choices).choices


def test_cli_has_no_parent_override():
    parser = rehearse_install.build_parser()
    commands = _subparsers(parser)
    assert set(commands) == {'store-token', 'delete-token', 'remote', 'probe', 'run'}
    for sub in commands.values():
        options = {option for action in sub._actions for option in action.option_strings}
        assert not {option for option in options if 'parent' in option}
    with pytest.raises(SystemExit):
        parser.parse_args(['run', '--variant', 'install', '--good', 'c', '--parent', 'x'])


def test_main_run_maps_arguments(monkeypatch):
    seen = {}

    def fake_run(variant, good, url, claude, wall_minutes, keep, **kwargs):
        seen.update(variant=variant, good=good, url=url, claude=claude, wall=wall_minutes, keep=keep, extra=kwargs)
        return rehearse_install.EXIT_UNPROVEN

    monkeypatch.setattr(rehearse_install, 'run', fake_run)
    code = rehearse_install.main(['run', '--variant', 'url-only', '--good', 'abc', '--url',
                                  'https://github.com/zorbo/sinter', '--claude', 'zorbo.exe', '--keep', '--feature'])
    assert code == rehearse_install.EXIT_UNPROVEN
    assert seen == dict(variant='url-only', good='abc', url='https://github.com/zorbo/sinter',
                        claude=Path('zorbo.exe'), wall=rehearse_install.WALL_MINUTES, keep=True, extra={'feature': True})


def test_main_exception_line_is_redacted(monkeypatch, capsys):
    def boom(*_args, **_kwargs):
        raise ValueError('boom ' + FAKE_TOKEN)

    monkeypatch.setattr(rehearse_install, 'run', boom)
    argv = ['run', '--variant', 'install', '--good', 'abc']
    assert rehearse_install.main(argv) == rehearse_install.EXIT_CANNOT_RUN
    assert capsys.readouterr().err.strip() == 'ValueError'  # no token readable: type name alone
    store_fake_token(dict(os.environ))  # conftest confines LOCALAPPDATA to tmp
    assert rehearse_install.main(argv) == rehearse_install.EXIT_CANNOT_RUN
    err = capsys.readouterr().err
    assert 'ValueError: boom' in err and FAKE_TOKEN not in err


def test_store_token_without_console_says_powershell_or_cmd(tmp_path, capsys):
    env = make_env(tmp_path)
    code = rehearse_install.store_token_command(env=env, read_secret=never, run=FakeRun(), isatty=lambda: False)
    assert code == rehearse_install.EXIT_CANNOT_RUN
    assert 'PowerShell or cmd' in capsys.readouterr().err
    assert not (Path(env['LOCALAPPDATA']) / 'sinter-rehearsal').exists()


def test_store_and_delete_token_commands(tmp_path, capsys):
    env = make_env(tmp_path)
    code = rehearse_install.store_token_command(env=env, read_secret=lambda prompt: FAKE_TOKEN, run=FakeRun(),
                                                isatty=lambda: True)
    out = capsys.readouterr().out
    token_file = Path(env['LOCALAPPDATA']) / 'sinter-rehearsal' / 'token'
    assert code == rehearse_install.EXIT_PASS and token_file.is_file() and FAKE_TOKEN not in out
    assert rehearse_install.delete_token_command(env=env) == rehearse_install.EXIT_PASS
    assert 'deleted' in capsys.readouterr().out and not token_file.exists()
    assert rehearse_install.delete_token_command(env=env) == rehearse_install.EXIT_PASS
    assert 'no token' in capsys.readouterr().out


def test_remote_command_prints_commit_and_tree_and_removes_the_stage(tmp_path, capsys):
    env, parent, made = make_env(tmp_path), tmp_path / 'parent', []

    def remote_maker(repo, good, remote_dir):
        made.append((repo, good, remote_dir, remote_dir.parent.is_dir()))
        return RemoteInfo('c' * 40, 'e' * 40, 'file:///zorbo')

    code = rehearse_install.remote_command('abc', parent=parent, env=env, run_tool=FakeRun(),
                                           remote_maker=remote_maker, now=lambda: NOW)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_PASS
    assert f'commit {"c" * 40}' in out and f'tree {"e" * 40}' in out
    (repo, good, remote_dir, existed), = made
    assert repo == rehearse_install.REPO_ROOT and good == 'abc' and existed
    assert remote_dir.name == rehearse_install.REMOTE_NAME and remote_dir.parent.name == 'remote'
    assert parent.is_dir() and list(parent.iterdir()) == []  # stage and its guard removed


def test_remote_command_removes_the_stage_when_the_remote_fails(tmp_path, capsys):
    env, parent = make_env(tmp_path), tmp_path / 'parent'

    def remote_maker(repo, good, remote_dir):
        raise rehearse_install.RemoteRefused('good commit zorbo not found')

    code = rehearse_install.remote_command('zorbo', parent=parent, env=env, run_tool=FakeRun(),
                                           remote_maker=remote_maker, now=lambda: NOW)
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'zorbo not found' in capsys.readouterr().err
    assert list(parent.iterdir()) == []


def test_stage_refusal_for_another_owner_names_the_fix():
    text = rehearse_install.stage_refusal_text(rehearse_install.StageRefused('parent owned by another account: X'))
    assert 'non-elevated' in text


# --- driver facts seams -----------------------------------------------------------------------------------------

def _token_free(kwargs) -> bool:
    env = kwargs.get('env') or {}
    return (all(name.upper() != child.TOKEN_VARIABLE for name in env)
            and not any(FAKE_TOKEN in value for value in env.values()))


def test_post_fact_commands_get_no_token(tmp_path):
    home = tmp_path / 'stage' / 'home'
    project, clone = home / 'dev' / 'some-project', home / 'sinter'
    for folder in (project, clone, home / '.claude'):
        folder.mkdir(parents=True)
    (clone / 'sinter.py').write_text('', encoding='utf-8')
    child_env = {'HOME': str(home), 'USERPROFILE': str(home), child.TOKEN_VARIABLE: FAKE_TOKEN,
                 child.TOKEN_VARIABLE.lower(): FAKE_TOKEN, 'CLAUDE_CONFIG_DIR': str(home / '.claude')}
    run_tool = FakeRun()
    facts = driver_facts.post_facts(python=Path(sys.executable), git=tmp_path / 'git.exe', home=home,
                                    project=project, clone=clone, env=child_env, run_tool=run_tool)
    commands = [' '.join(argv[1:]) for argv, _ in run_tool.calls]
    assert any(command.endswith('doctor --json') for command in commands)
    assert any(command.endswith('sinter.py status') for command in commands)
    assert sum(command.endswith('status --porcelain') for command in commands) == 2
    assert any(command.endswith('rev-parse HEAD') for command in commands)
    for _argv, kwargs in run_tool.calls:
        assert _token_free(kwargs)
        assert kwargs['stdin'] == subprocess.DEVNULL and kwargs['timeout'] and kwargs['capture_output']
    assert facts.project_clean is True
    assert child_env[child.TOKEN_VARIABLE] == FAKE_TOKEN  # the caller's env untouched

    real_env = {**make_env(tmp_path), child.TOKEN_VARIABLE: FAKE_TOKEN}
    repo = tmp_path / 'projects' / 'repo'
    repo.mkdir(parents=True)
    snapshot_run = FakeRun()
    take = driver_facts.default_snapshot(real_env, tmp_path / 'git.exe', repo, run_tool=snapshot_run,
                                         registry=lambda key: {}, tasks=lambda: [], managed=lambda: [])
    take()
    assert snapshot_run.calls and all(_token_free(kwargs) for _argv, kwargs in snapshot_run.calls)


def test_default_snapshot_has_sessions_db_key(tmp_path):
    env = make_env(tmp_path)
    repo = tmp_path / 'projects' / 'repo'
    database = repo / '.claude' / 'session-roles' / 'sessions.db'
    database.parent.mkdir(parents=True)
    database.write_bytes(b'zorbo')
    take = driver_facts.default_snapshot(env, tmp_path / 'git.exe', repo, run_tool=FakeRun(),
                                         registry=lambda key: {}, tasks=lambda: [], managed=lambda: [])
    env['USERPROFILE'] = env['HOME'] = str(tmp_path / 'confined')  # later confinement never reaches the witness
    keys = take()
    assert f'sessions-db:{database.as_posix()}' in keys
    assert driver_facts.PROJECTS_ROOT_KEY in keys and driver_facts.REPO_STATUS_KEY in keys
    assert not any('confined' in key for key in keys)


def test_default_snapshot_git_failure_is_witness_error(tmp_path):
    repo = tmp_path / 'projects' / 'repo'
    repo.mkdir(parents=True)

    def failing(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 128, b'', b'fatal')

    take = driver_facts.default_snapshot(make_env(tmp_path), tmp_path / 'git.exe', repo, run_tool=failing,
                                         registry=lambda key: {}, tasks=lambda: [], managed=lambda: [])
    with pytest.raises(WitnessError, match='128'):
        take()
