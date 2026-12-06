"""The stub at the old installer name (plan j285 T12): one line naming the new product, then the installer with the
same arguments and its exit code. `--help` only (m20); confined roots (conftest CONFINED_PREFIXES)."""
import subprocess
import sys

from helpers import ROOT
from sinterlib import old_names


def run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / script), *args], capture_output=True, text=True,
                          encoding='utf-8', timeout=120, cwd=ROOT)


def test_stub_forwards_args():
    stub, direct = run(old_names.OLD_INSTALLER, '--help'), run(old_names.NEW_INSTALLER, '--help')
    assert direct.returncode == 0 and stub.returncode == direct.returncode
    assert stub.stdout == direct.stdout and 'usage' in stub.stdout.lower()
    assert stub.stderr.splitlines()[0] == (f'{old_names.OLD_PRODUCT} is now {old_names.NEW_PRODUCT}: '
                                           f'run {old_names.NEW_INSTALLER}')
