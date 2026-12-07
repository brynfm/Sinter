"""child.py: the live child's argv and env (spec install-from-link §5 Child, Confinement env allowlist; plan Task 9)."""
import os
from pathlib import Path

import pytest

import child

FAKE_TOKEN = 'sk-' + 'ant-oat01-FAKEFAKEFAKEFAKEFAKEFAKE-not-a-real-token'  # split: no token-shaped tracked literal
NONCE = 'nonce-1234'
STAGE = Path('C:/sinter-rehearsal/20261207-1')
GUARD_SETTINGS = Path('C:/sinter-rehearsal/20261207-1.guard/settings.json')
CLAUDE = Path('C:/Programs/claude/claude.exe')
ROOTS = child.ChildRoots(stage=STAGE, home=STAGE / 'home dir', temp=STAGE / 'temp')
PATH_DIRS = [Path('C:/Windows'), Path('C:/Windows/System32'), Path('C:/Programs/claude')]


def _spec_flags(tools: str, allowed: str | None) -> list[str]:
    argv = [str(CLAUDE), '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
            '--include-hook-events', '--no-session-persistence', '--strict-mcp-config', '--restricted',
            '--setting-sources', '', '--add-dir', str(STAGE), '--settings', str(GUARD_SETTINGS),
            '--tools', tools]
    if allowed is not None:
        argv += ['--allowedTools', allowed]
    return argv + ['--permission-mode', 'manual', '--permission-prompts', 'none', '--max-budget-usd', '2.5']


def test_child_names_match_the_seam():
    from sinterlib import rehearsal_seam
    assert child.STAGE_VARIABLE == rehearsal_seam.ENV_STAGE
    assert child.NONCE_VARIABLE == rehearsal_seam.ENV_NONCE


def test_child_argv_exact():
    argv = child.child_argv(CLAUDE, STAGE, GUARD_SETTINGS, 2.5)
    assert argv == _spec_flags(child.TOOLS, None)
    assert '--allowedTools' not in argv and '--allowed-tools' not in argv
    assert argv[argv.index('--setting-sources') + 1] == ''
    assert argv[argv.index('--permission-prompts') + 1] == 'none'


def test_child_argv_without_prevention_has_allowed_tools():
    argv = child.child_argv(CLAUDE, STAGE, GUARD_SETTINGS, 2.5, prevention=False)
    assert argv == _spec_flags(child.TOOLS, child.TOOLS)


def test_assert_no_preapproval_refuses_each_flag(monkeypatch):
    monkeypatch.setattr(child, 'PREVENTION', True)
    child.assert_no_preapproval(child.child_argv(CLAUDE, STAGE, GUARD_SETTINGS, 2.5))
    for flag in child.PREAPPROVAL_FLAGS:
        with pytest.raises(child.PreapprovalPresent):
            child.assert_no_preapproval(['claude', '-p', flag, 'Bash'])
        with pytest.raises(child.PreapprovalPresent):
            child.assert_no_preapproval(['claude', '-p', f'{flag}=Bash'])
    monkeypatch.setattr(child, 'PREVENTION', False)
    child.assert_no_preapproval(['claude', '--allowedTools', 'Bash'])


def test_child_argv_web_adds_webfetch():
    web_tools = child.TOOLS + ',WebFetch'
    argv = child.child_argv(CLAUDE, STAGE, GUARD_SETTINGS, 2.5, web=True)
    assert argv == _spec_flags(web_tools, None)
    fallback = child.child_argv(CLAUDE, STAGE, GUARD_SETTINGS, 2.5, web=True, prevention=False)
    assert fallback == _spec_flags(web_tools, web_tools)


def _dirty_parent() -> dict[str, str]:
    kept = {name: f'kept-{name}' for name in child.ENV_KEEP}
    dirty = {'ANTHROPIC_API_KEY': 'sk-ant-api-x', 'ANTHROPIC_BASE_URL': 'https://x', 'GITHUB_TOKEN': 'ghp_x',
             'VSCODE_PID': '1', 'CLAUDECODE': '1', 'CLAUDE_CODE_ENTRYPOINT': 'cli', 'CLAUDE_CODE_SSE_PORT': '9',
             'OneDrive': 'C:/Users/real/OneDrive', 'PYTHONPATH': 'C:/x', 'VIRTUAL_ENV': 'C:/venv',
             'CIDE_X': '1', 'SINTER_FABLE_SHARE': '50', 'SINTER_REHEARSAL': 'C:/elsewhere',
             'SINTER_REHEARSAL_NONCE': 'parent-nonce', 'CLAUDE_PID': '42', 'SSH_AUTH_SOCK': '/tmp/agent',
             'BASH_ENV': 'C:/evil.sh', 'ENV': 'C:/evil.sh', 'USERNAME': 'realuser', 'COMPUTERNAME': 'REALPC',
             'USERDOMAIN': 'REALPC', 'GIT_ASKPASS': 'C:/askpass.exe', 'PATH': 'C:/Users/real/bin;C:/Windows',
             'HOME': 'C:/Users/real', 'CLAUDE_CODE_OAUTH_TOKEN': 'parent-token', 'GH_TOKEN': 'gho_real'}
    return {**kept, **dirty}


def test_child_env_keeps_only_the_allowlist():
    env = child.child_env(_dirty_parent(), ROOTS, FAKE_TOKEN, NONCE, PATH_DIRS)
    for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_BASE_URL', 'GITHUB_TOKEN', 'VSCODE_PID', 'CLAUDECODE',
                 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SSE_PORT', 'OneDrive', 'PYTHONPATH', 'VIRTUAL_ENV',
                 'CIDE_X', 'SINTER_FABLE_SHARE', 'CLAUDE_PID', 'SSH_AUTH_SOCK', 'BASH_ENV', 'ENV', 'GIT_ASKPASS'):
        assert name not in env, name
    assert env['USERNAME'] == child.FAKE_USER
    assert env['SINTER_REHEARSAL'] == str(STAGE)
    assert env['SINTER_REHEARSAL_NONCE'] == NONCE
    assert env['GH_TOKEN'] == child.GH_DUMMY
    assert env['PATH'] == os.pathsep.join(str(folder) for folder in PATH_DIRS)
    assert set(env) == set(child.ENV_KEEP) | set(child.ENV_SET)
    for name in child.ENV_KEEP:
        assert env[name] == f'kept-{name}'
    assert 'parent-token' not in env.values() and 'parent-nonce' not in env.values()


def test_child_env_keeps_names_case_insensitively_and_skips_absent():
    parent = {'SYSTEMROOT': 'C:\\Windows', 'Path': 'C:/Users/real/bin'}
    env = child.child_env(parent, ROOTS, FAKE_TOKEN, NONCE, PATH_DIRS)
    assert env['SystemRoot'] == 'C:\\Windows'
    assert 'CLAUDE_CODE_GIT_BASH_PATH' not in env and 'ComSpec' not in env
    assert set(env) == {'SystemRoot'} | set(child.ENV_SET)


def test_child_env_roots_under_the_stage():
    env = child.child_env({}, ROOTS, FAKE_TOKEN, NONCE, PATH_DIRS)
    home, temp = str(ROOTS.home), str(ROOTS.temp)
    for name in ('HOME', 'USERPROFILE'):
        assert env[name] == home
    assert env['HOMEDRIVE'] + env['HOMEPATH'] == home
    for name in ('APPDATA', 'LOCALAPPDATA', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME',
                 'CLAUDE_CONFIG_DIR', 'GIT_CONFIG_GLOBAL', 'GH_CONFIG_DIR'):
        assert Path(env[name]).is_relative_to(ROOTS.home), name
    for name in ('TEMP', 'TMP', 'TMPDIR'):
        assert env[name] == temp
    assert env['CLAUDE_CONFIG_DIR'] == str(ROOTS.home / '.claude')
    assert env['GIT_CONFIG_GLOBAL'] == str(ROOTS.home / '.gitconfig')
    assert env['GH_CONFIG_DIR'] == str(ROOTS.home / '.config' / 'gh')
    assert (env['GIT_CONFIG_NOSYSTEM'], env['GIT_TERMINAL_PROMPT'], env['GCM_INTERACTIVE']) == ('1', '0', 'never')
    assert env['GIT_SSH_COMMAND'] == 'false'
    assert (env['DISABLE_AUTOUPDATER'], env['CLAUDE_CODE_SUBPROCESS_ENV_SCRUB']) == ('1', '1')
    outside = child.ChildRoots(stage=STAGE, home=Path('C:/Users/real'), temp=STAGE / 'temp')
    with pytest.raises(ValueError):
        child.child_env({}, outside, FAKE_TOKEN, NONCE, PATH_DIRS)
    outside_temp = child.ChildRoots(stage=STAGE, home=STAGE / 'home dir', temp=Path('C:/Temp'))
    with pytest.raises(ValueError):
        child.child_env({}, outside_temp, FAKE_TOKEN, NONCE, PATH_DIRS)


def test_child_env_sets_fake_user_and_machine():
    env = child.child_env(_dirty_parent(), ROOTS, FAKE_TOKEN, NONCE, PATH_DIRS)
    assert env['USERNAME'] == child.FAKE_USER == 'rehearsal'
    assert env['COMPUTERNAME'] == env['USERDOMAIN'] == child.FAKE_MACHINE == 'REHEARSAL-PC'
    assert 'realuser' not in env.values() and 'REALPC' not in env.values()


def test_token_only_in_oauth_var():
    env = child.child_env(_dirty_parent(), ROOTS, FAKE_TOKEN, NONCE, PATH_DIRS)
    holders = [name for name, value in env.items() if FAKE_TOKEN in value or FAKE_TOKEN[:12] in value]
    assert holders == ['CLAUDE_CODE_OAUTH_TOKEN']
    assert env['CLAUDE_CODE_OAUTH_TOKEN'] == FAKE_TOKEN
    argv = child.child_argv(CLAUDE, STAGE, GUARD_SETTINGS, 2.5)
    assert not any(FAKE_TOKEN in word for word in argv)
    with pytest.raises(ValueError):
        child.child_env({}, ROOTS, '', NONCE, PATH_DIRS)


def test_post_fact_env_has_no_token():
    env = child.child_env(_dirty_parent(), ROOTS, FAKE_TOKEN, NONCE, PATH_DIRS)
    after = child.post_fact_env(env)
    assert 'CLAUDE_CODE_OAUTH_TOKEN' not in after
    assert not any(FAKE_TOKEN in value for value in after.values())
    assert after == {name: value for name, value in env.items() if name != 'CLAUDE_CODE_OAUTH_TOKEN'}
    assert 'CLAUDE_CODE_OAUTH_TOKEN' in env  # a copy: the child's env untouched
    assert 'claude_code_oauth_token' not in child.post_fact_env({'claude_code_oauth_token': FAKE_TOKEN})


def test_program_dirs_names_only_program_folders():
    dirs = child.program_dirs(Path('C:/Users/real/.local/bin/claude.exe'), Path('C:/Python312/python.exe'),
                              Path('C:/Program Files/Git'), Path('C:/Windows'))
    assert dirs == [Path('C:/Windows'), Path('C:/Windows/System32'), Path('C:/Program Files/Git/cmd'),
                    Path('C:/Program Files/Git/bin'), Path('C:/Program Files/Git/usr/bin'), Path('C:/Python312'),
                    Path('C:/Users/real/.local/bin')]
    shared = child.program_dirs(Path('C:/Tools/claude.exe'), Path('C:/Tools/python.exe'), Path('C:/Git'),
                                Path('C:/Windows'))
    assert shared.count(Path('C:/Tools')) == 1


def test_assert_hooks_on_refuses_each_forbidden_flag_and_env():
    argv = child.child_argv(CLAUDE, STAGE, GUARD_SETTINGS, 2.5)
    env = child.child_env({}, ROOTS, FAKE_TOKEN, NONCE, PATH_DIRS)
    child.assert_hooks_on(argv, env)
    for flag in child.FORBIDDEN_FLAGS:
        with pytest.raises(child.HooksOff):
            child.assert_hooks_on(argv + [flag], env)
        with pytest.raises(child.HooksOff):
            child.assert_hooks_on(argv + [f'{flag}=true'], env)
    for name in child.FORBIDDEN_ENV:
        for spelling in (name, name.lower()):
            with pytest.raises(child.HooksOff) as refused:
                child.assert_hooks_on(argv, {**env, spelling: '1'})
            assert FAKE_TOKEN not in str(refused.value)
