"""j277 T19: the sandbox default (decisions d178, d181; spec D22/D23): `sandbox_on` by platform, T1's env marker
(SANDBOX_RUNTIME) and `sandbox.enabled` in any settings scope; `pi run --private` refused whenever it is on, whoever
calls (no terminal route: pi run needs a session caller). Temp config, project and managed folders only (conftest
replaces the machine's managed folders and process list)."""
import json
import os

import pytest

import privacy_sandbox
import sessions_pi_state as pi_state
import sessions_setup
from sessions_base import Refusal
from test_pi_private import private_run, rig  # noqa: F401 - rig: the private-run fixture
from test_pi_server import machine  # noqa: F401 - machine: rig's fake PC fixture

SANDBOX_ON = {'sandbox': {'enabled': True}}
SANDBOX_OFF = {'sandbox': {'enabled': False}}
REFUSED = ('private runs are not available from a sandboxed session yet: Sinter has not tested them under the sandbox '
           '(probe j447)')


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


@pytest.mark.parametrize('value', [None, False, 0, 'off', [], {'enabled': None}, {'enabled': 0},
                                   {'enabled': 1}, {'enabled': 'false'}, {'enabled': []}, {'enabled': {}}])
def test_malformed_sandbox_setting_counts_as_uncertain(tmp_path, monkeypatch, value):
    env, project, files = scopes(tmp_path, monkeypatch)
    for name, path in files.items():
        write_json(path, {'sandbox': value})
        assert privacy_sandbox.sandbox_on(env, project, 'linux') is True, name
        assert privacy_sandbox.sandbox_on(env, project, 'darwin') is True, name
        assert privacy_sandbox.sandbox_on(env, project, 'win32') is False, name
        write_json(path, SANDBOX_OFF)
    assert privacy_sandbox.sandbox_on(env, project, 'linux') is False


def test_ambiguous_or_too_deep_settings_refuse_private_run(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'linux')
    path = write_json(files['user'], {})
    for text in ('{"sandbox": {"enabled": true}, "sandbox": {}}',
                 '{"sandbox": {"enabled": true, "enabled": false}}',
                 '{"sandbox":' + '[' * 4000 + ']' * 4000 + '}'):
        path.write_text(text, encoding='utf-8')
        with pytest.raises(Refusal) as error:
            privacy_sandbox.refuse_sandboxed(env, project)
        assert str(error.value) == REFUSED
    for value in ({}, {'sandbox': {}}, {'sandbox': {'other': True}}, SANDBOX_OFF):
        write_json(path, value)
        assert privacy_sandbox.sandbox_on(env, project, 'linux') is False


def test_inaccessible_scope_is_not_a_missing_file(tmp_path, monkeypatch):
    path = tmp_path / 'settings.json'
    assert privacy_sandbox._enabled_in(path) is False
    original = type(path).lstat

    def observe(p):
        if p == path:
            raise PermissionError
        return original(p)

    monkeypatch.setattr(type(path), 'lstat', observe)
    assert privacy_sandbox._enabled_in(path) is True


def test_managed_drop_ins_are_listed_once_in_order(tmp_path, monkeypatch):
    _, _, files = scopes(tmp_path, monkeypatch)
    folder = files['drop-in'].parent
    root = files['user'].parent
    for name in ('20-team.json', '.ignored.json', 'draft.txt', '10-team.json'):
        write_json(folder / name, SANDBOX_OFF)
    real = os.scandir
    listed = []

    def once(path):
        if path == folder:
            listed.append(path)
        return real(path)

    monkeypatch.setattr(os, 'scandir', once)
    assert privacy_sandbox.managed_scope_files(root) == [
        files['managed'], files['drop-in'], folder / '20-team.json', root / sessions_setup.REMOTE_SETTINGS]
    assert listed == [folder]


def test_drop_in_access_error_cannot_look_like_absence(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    folder = files['drop-in'].parent
    real = os.scandir
    original = os.path.lexists

    def inaccessible(path):
        if path == folder:
            raise PermissionError
        return real(path)

    monkeypatch.setattr(os.path, 'lexists', lambda path: False if path == folder else original(path))
    monkeypatch.setattr(os, 'scandir', inaccessible)
    assert privacy_sandbox.sandbox_on(env, project, 'darwin') is True
    with pytest.raises(PermissionError):
        privacy_sandbox.managed_scope_files(files['user'].parent)


def test_unlistable_drop_in_folder_counts_sandbox_on(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    drop_ins = files['drop-in'].parent
    write_json(files['drop-in'], SANDBOX_OFF)
    assert privacy_sandbox.sandbox_on(env, project, 'linux') is False
    real_scandir = os.scandir

    def scandir(path='.'):
        if os.path.normcase(os.fspath(path)) == os.path.normcase(str(drop_ins)):
            raise PermissionError(13, 'Permission denied', str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, 'scandir', scandir)  # a root-only managed-settings.d: present, cannot be listed
    assert privacy_sandbox.sandbox_on(env, project, 'linux') is True


def test_refusal_holds_when_caller_looks_like_a_terminal(tmp_path, monkeypatch):
    env, project, files = scopes(tmp_path, monkeypatch)
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'linux')
    for caller in (env, {**env, 'CLAUDE_CODE_SESSION_ID': 'a'}):  # no session variable, no process rows: terminal-like
        with pytest.raises(Refusal) as caught:
            privacy_sandbox.refuse_sandboxed({**caller, 'SANDBOX_RUNTIME': '1'}, project)  # the marker alone
        assert str(caught.value) == REFUSED
    privacy_sandbox.refuse_sandboxed(env, project)  # sandbox off: passes
    write_json(files['user'], SANDBOX_ON)
    with pytest.raises(Refusal) as caught:
        privacy_sandbox.refuse_sandboxed(env, project)
    assert str(caught.value) == REFUSED
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'win32')  # Windows: never sandboxed
    privacy_sandbox.refuse_sandboxed({**env, 'SANDBOX_RUNTIME': '1', 'CLAUDE_CODE_SESSION_ID': 'a'}, project)


def sandbox_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'linux')
    settings = tmp_path / 'settings.json'  # deny_settings' file: the session's user settings (config root = tmp_path)
    write_json(settings, {**json.loads(settings.read_text(encoding='utf-8')), **SANDBOX_ON})


def test_private_run_from_sandboxed_session_refused(rig, tmp_path, monkeypatch, capsys):
    sandbox_settings(tmp_path, monkeypatch)
    assert private_run(rig, '--read-only') != 0
    assert REFUSED in ' '.join(capsys.readouterr().out.split())
    assert pi_state.read_run(rig.state, 'j7-1') is None and not (rig.state / 'private' / 'j7-1').exists()


def test_sandbox_judged_in_the_sessions_project_not_only_the_shells(rig, tmp_path, monkeypatch, capsys):
    """final M1: the shell has moved to another folder and no env marker is set: the session's own project setting
    still refuses."""
    monkeypatch.setattr(privacy_sandbox, 'PLATFORM', 'linux')
    settings = rig.project / '.claude' / 'settings.json'
    write_json(settings, {**(json.loads(settings.read_text(encoding='utf-8')) if settings.is_file() else {}),
                          **SANDBOX_ON})
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert private_run(rig, '--read-only') != 0
    assert REFUSED in ' '.join(capsys.readouterr().out.split())


def test_missing_source_from_sandboxed_session_refused_as_sandboxed(rig, tmp_path, monkeypatch, capsys):
    """A sandbox may hide a Read-denied file (probe item 1 open): the sandbox refusal comes before 'not there'."""
    sandbox_settings(tmp_path, monkeypatch)
    assert private_run(rig, source=tmp_path / 'private-data' / 'hidden.csv') != 0
    out = ' '.join(capsys.readouterr().out.split())
    assert REFUSED in out and 'is not there' not in out
