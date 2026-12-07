"""acl.py: user-only ACL via System32 whoami + icacls (ledger F3). Fake `run` only: never the real tools."""
import ntpath
import subprocess
from pathlib import Path

import pytest

import acl

SYSTEM_ROOT = r'C:\Windows'
ENV = {'SystemRoot': SYSTEM_ROOT}
SID = 'S-1-5-21-1111-2222-3333-1001'
WHOAMI = ntpath.join(SYSTEM_ROOT, 'System32', 'whoami.exe')
ICACLS = ntpath.join(SYSTEM_ROOT, 'System32', 'icacls.exe')


class FakeRun:
    """Records argv; whoami answers one CSV row, icacls answers `icacls_code`."""

    def __init__(self, icacls_code=0, whoami_code=0, whoami_out=f'"example-pc\\someone","{SID}"\n'):
        self.calls = []
        self.kwargs = []
        self.icacls_code = icacls_code
        self.whoami_code = whoami_code
        self.whoami_out = whoami_out

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        self.kwargs.append(kwargs)
        if argv[0] == WHOAMI:
            return subprocess.CompletedProcess(argv, self.whoami_code, self.whoami_out, '')
        return subprocess.CompletedProcess(argv, self.icacls_code, '', 'denied' if self.icacls_code else '')


def test_user_sid_parses_csv_sid_column():
    run = FakeRun()
    assert acl.user_sid(run, ENV) == SID
    assert run.calls == [[WHOAMI, '/user', '/fo', 'csv', '/nh']]


def test_user_name_parses_csv_name_column():
    assert acl.user_name(FakeRun(), ENV) == 'example-pc\\someone'


@pytest.mark.parametrize('code, out', [(1, ''), (0, ''), (0, '"example-pc\\someone","not-a-sid"\n')])
def test_user_sid_failure_raises(code, out):
    with pytest.raises(acl.AclError):
        acl.user_sid(FakeRun(whoami_code=code, whoami_out=out), ENV)


def test_missing_system_root_raises():
    with pytest.raises(acl.AclError):
        acl.user_sid(FakeRun(), {})


def test_restrict_to_user_argv_folder():
    run = FakeRun()
    acl.restrict_to_user(Path('X:/stage'), run, ENV, platform='win32')
    assert run.calls[-1] == [ICACLS, str(Path('X:/stage')), '/inheritance:r', '/grant:r', f'*{SID}:(OI)(CI)F']


def test_restrict_to_user_argv_file():
    run = FakeRun()
    acl.restrict_to_user(Path('X:/stage/token'), run, ENV, platform='win32', folder=False)
    assert run.calls[-1] == [ICACLS, str(Path('X:/stage/token')), '/inheritance:r', '/grant:r', f'*{SID}:F']


def test_restrict_to_user_nonzero_exit_raises():
    with pytest.raises(acl.AclError):
        acl.restrict_to_user(Path('X:/stage'), FakeRun(icacls_code=5), ENV, platform='win32')


def test_restrict_to_user_off_win32_is_noop():
    run = FakeRun()
    acl.restrict_to_user(Path('/stage'), run, ENV, platform='linux')
    assert run.calls == []


def test_every_tool_call_has_a_timeout():
    """Ledger T10: a hung whoami or icacls cannot hold the rehearsal."""
    run = FakeRun()
    acl.restrict_to_user(Path('X:/stage'), run, ENV, platform='win32')
    assert len(run.kwargs) == 2
    assert all(isinstance(kwargs.get('timeout'), (int, float)) and kwargs['timeout'] > 0 for kwargs in run.kwargs)


@pytest.mark.parametrize('tool', [WHOAMI, ICACLS])
def test_tool_timeout_raises_acl_error(tool):
    def run(argv, **kwargs):
        if argv[0] == tool:
            raise subprocess.TimeoutExpired(argv, kwargs.get('timeout') or 0)
        return FakeRun()(argv, **kwargs)

    with pytest.raises(acl.AclError, match='timed out'):
        acl.restrict_to_user(Path('X:/stage'), run, ENV, platform='win32')
