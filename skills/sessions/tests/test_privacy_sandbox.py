"""j277 T19: the sandbox default (decision d178, spec D22/D23): `sandbox_on` by platform, T1's env marker
(SANDBOX_RUNTIME) and `sandbox.enabled` in any settings scope; `pi run --private` from a sandboxed session refused with
the line for the user's terminal. Temp config, project and managed folders only (conftest replaces the machine's
managed folders and process list)."""
import argparse
import json
import shlex

import pytest

import privacy_sandbox
import sessions_pi_state as pi_state
import sessions_setup
from sessions_base import Refusal
from test_pi_private import private_run, rig  # noqa: F401 - rig: the private-run fixture
from test_pi_server import machine  # noqa: F401 - machine: rig's fake PC fixture

SANDBOX_ON = {'sandbox': {'enabled': True}}
SANDBOX_OFF = {'sandbox': {'enabled': False}}
REFUSED = 'a private run started from a sandboxed session cannot reach its run folder: run it from your terminal: '


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def scopes(tmp_path, monkeypatch):
    """(env, project, scope files by name): a config root, a project and one managed folder, all under tmp_path."""
    config, project, managed = tmp_path / 'config', tmp_path / 'project', tmp_path / 'managed'
    project.mkdir()
    monkeypatch.setattr(sessions_setup, 'managed_folders', lambda: [managed])
    files = {'managed': managed / 'managed-settings.json', 'drop-in': managed / 'managed-settings.d' / '10-team.json',
             'user': config / 'settings.json', 'project': project / '.claude' / 'settings.json',
             'local': project / '.claude' / 'settings.local.json'}
    return {'CLAUDE_CONFIG_DIR': str(config)}, project, files


def run_args(tmp_path, **changes):
    values = dict(job='j7', model='qwen', tier='mechanical', brief=str(tmp_path / 'brief.md'),
                  private=str(tmp_path / 'people.csv'), want='headers', out=str(tmp_path / 'handed'), test=None,
                  read_only=False, resume=None, no_wait=False, keep_up=False)
    return argparse.Namespace(**{**values, **changes})


def test_windows_never_sandboxed(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    for path in files.values():
        write_json(path, SANDBOX_ON)
    marked = {**env, 'SANDBOX_RUNTIME': '1'}
    assert privacy_sandbox.sandbox_on(marked, project, 'win32') is False
    assert privacy_sandbox.sandbox_on(marked, project, 'linux') is True


def test_sandbox_setting_in_any_scope_or_marker_counts(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    assert privacy_sandbox.sandbox_on(env, project, 'linux') is False
    assert privacy_sandbox.sandbox_on({**env, 'SANDBOX_RUNTIME': '1'}, project, 'linux') is True
    for name, path in files.items():
        write_json(path, SANDBOX_ON)
        assert privacy_sandbox.sandbox_on(env, project, 'darwin') is True, name
        write_json(path, SANDBOX_OFF)
    assert privacy_sandbox.sandbox_on(env, project, 'linux') is False


def test_unreadable_settings_counts_sandbox_on(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    for path in files.values():
        write_json(path, SANDBOX_OFF)
    assert privacy_sandbox.sandbox_on(env, project, 'linux') is False
    for name, path in files.items():
        for bad in (b'{not json', b'[1, 2]', bytes([0xff, 0xfe, 0x7b])):
            path.write_bytes(bad)
            assert privacy_sandbox.sandbox_on(env, project, 'linux') is True, (name, bad)
        path.unlink()
        path.mkdir()  # a folder where the file should be: present, cannot be read
        assert privacy_sandbox.sandbox_on(env, project, 'linux') is True, name
        path.rmdir()
        write_json(path, SANDBOX_OFF)
    assert privacy_sandbox.sandbox_on(env, project, 'linux') is False


def test_private_run_from_terminal_on_sandbox_machine_passes_check(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    write_json(files['user'], SANDBOX_ON)
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'linux')
    privacy_sandbox.refuse_sandboxed(env, project, run_args(tmp_path))  # no session variable, no Claude Code above
    with pytest.raises(Refusal) as caught:
        privacy_sandbox.refuse_sandboxed({**env, 'CLAUDE_CODE_SESSION_ID': 'a'}, project, run_args(tmp_path))
    assert str(caught.value).startswith(REFUSED)
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'win32')  # Windows: never sandboxed, a session passes too
    privacy_sandbox.refuse_sandboxed({**env, 'CLAUDE_CODE_SESSION_ID': 'a'}, project, run_args(tmp_path))


def test_private_run_from_sandboxed_session_refused_with_terminal_line(rig, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'linux')
    settings = tmp_path / 'settings.json'  # deny_settings' file: the session's user settings (config root = tmp_path)
    write_json(settings, {**json.loads(settings.read_text(encoding='utf-8')), **SANDBOX_ON})
    assert private_run(rig, '--read-only') != 0
    line = shlex.join(['python3', str(privacy_sandbox.SESSIONS_SCRIPT), 'pi', 'run', 'j7', '--model', 'qwen',
                       '--tier', 'mechanical', '--brief', str(rig.brief), '--private', str(rig.source), '--want',
                       'headers', '--out', str(rig.out), '--read-only', '--no-wait'])
    assert REFUSED + line in ' '.join(capsys.readouterr().out.split())
    assert pi_state.read_run(rig.state, 'j7-1') is None and not (rig.state / 'private' / 'j7-1').exists()
