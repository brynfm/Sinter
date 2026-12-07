"""token_store.py: rehearsal token file (plan Task 10 M2, spec Token). LOCALAPPDATA always points into tmp_path;
whoami and icacls faked (never the real tools, registry or LOCALAPPDATA). The fake secret is built by concatenation."""
import ntpath
import subprocess
from pathlib import Path

import pytest

import token_store

SYSTEM_ROOT = r'C:\Windows'
SID = 'S-1-5-21-1111-2222-3333-1001'
WHOAMI = ntpath.join(SYSTEM_ROOT, 'System32', 'whoami.exe')
ICACLS = ntpath.join(SYSTEM_ROOT, 'System32', 'icacls.exe')
SECRET = 'fake' + '-rehearsal-' + 'value' + '-0123456789abcdef'


class FakeRun:
    """whoami answers a canned SID; icacls records the target's size at call time and exits `file_code` on a file."""

    def __init__(self, file_code=0):
        self.calls = []
        self.sizes = {}
        self.file_code = file_code

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        if argv[0] == WHOAMI:
            return subprocess.CompletedProcess(argv, 0, f'"example-pc\\someone","{SID}"\n', '')
        target = Path(argv[1])
        if target.is_file():
            self.sizes[target.name] = target.stat().st_size
            return subprocess.CompletedProcess(argv, self.file_code, '', 'denied' if self.file_code else '')
        return subprocess.CompletedProcess(argv, 0, '', '')


def env_for(tmp_path):
    return {'LOCALAPPDATA': str(tmp_path / 'LocalAppData'), 'SystemRoot': SYSTEM_ROOT}


def store(tmp_path, run, secret=SECRET):
    return token_store.store_token(read_secret=lambda prompt='': secret, env=env_for(tmp_path), run=run,
                                   isatty=lambda: True)


def test_store_token_acl_before_content(tmp_path):
    run = FakeRun()
    path = store(tmp_path, run)
    assert path == tmp_path / 'LocalAppData' / 'sinter-rehearsal' / 'token'
    assert run.sizes == {'token.new': 0}
    assert token_store.read_token(env_for(tmp_path)) == SECRET
    assert not path.with_name('token.new').exists()


def test_store_token_refuses_without_console(tmp_path):
    def read_secret(prompt=''):
        raise AssertionError('prompted without a console')

    run = FakeRun()
    with pytest.raises(token_store.TokenRefused):
        token_store.store_token(read_secret=read_secret, env=env_for(tmp_path), run=run, isatty=lambda: False)
    assert run.calls == []
    assert not (tmp_path / 'LocalAppData').exists()


def test_store_token_refuses_empty_secret(tmp_path):
    with pytest.raises(token_store.TokenRefused):
        store(tmp_path, FakeRun(), secret='  \n')
    assert token_store.read_token(env_for(tmp_path)) is None


def test_store_token_icacls_failure_removes_file(tmp_path):
    with pytest.raises(token_store.TokenRefused) as raised:
        store(tmp_path, FakeRun(file_code=5))
    folder = tmp_path / 'LocalAppData' / 'sinter-rehearsal'
    assert not (folder / 'token.new').exists()
    assert not (folder / 'token').exists()
    assert SECRET not in str(raised.value)


def test_store_token_uses_system32_tools(tmp_path):
    run = FakeRun()
    path = store(tmp_path, run)
    assert {call[0] for call in run.calls} == {WHOAMI, ICACLS}
    icacls = [call for call in run.calls if call[0] == ICACLS]
    assert icacls == [[ICACLS, str(path.parent), '/inheritance:r', '/grant:r', f'*{SID}:(OI)(CI)F'],
                      [ICACLS, str(path.with_name('token.new')), '/inheritance:r', '/grant:r', f'*{SID}:F']]


def test_store_token_prints_nothing(tmp_path, capsys):
    store(tmp_path, FakeRun())
    captured = capsys.readouterr()
    assert captured.out == '' and captured.err == ''


def test_read_token_strips_and_refuses_empty(tmp_path):
    env = env_for(tmp_path)
    path = token_store.token_path(env)
    path.parent.mkdir(parents=True)
    path.write_text('  ' + SECRET + '\r\n')
    assert token_store.read_token(env) == SECRET
    path.write_text(' \n')
    assert token_store.read_token(env) is None


def test_store_token_unencodable_secret_refused_without_context(tmp_path):
    secret = SECRET + '\ud800'
    with pytest.raises(token_store.TokenRefused) as caught:
        store(tmp_path, FakeRun(), secret=secret)
    error = caught.value
    assert error.__context__ is None and error.__cause__ is None
    assert SECRET not in repr(error) and SECRET not in str(error)
    assert not (tmp_path / 'LocalAppData' / 'sinter-rehearsal' / 'token.new').exists()
    assert not (tmp_path / 'LocalAppData' / 'sinter-rehearsal' / 'token').exists()


def test_read_token_refuses_invalid_utf8_without_context(tmp_path):
    env = env_for(tmp_path)
    path = token_store.token_path(env)
    path.parent.mkdir(parents=True)
    path.write_bytes(b'\xff' + SECRET.encode('ascii'))
    with pytest.raises(token_store.TokenRefused) as caught:
        token_store.read_token(env)
    error = caught.value
    assert error.__context__ is None and error.__cause__ is None
    assert SECRET not in repr(error) and SECRET not in str(error)


def test_read_token_none_when_absent(tmp_path):
    assert token_store.read_token(env_for(tmp_path)) is None


def test_delete_token(tmp_path):
    env = env_for(tmp_path)
    store(tmp_path, FakeRun())
    assert token_store.delete_token(env) is True
    assert token_store.read_token(env) is None
    assert token_store.delete_token(env) is False
