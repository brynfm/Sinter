"""j48: `sinter.py install --machine linux --apply` unattended (no terminal, no editor command line) and idempotent: the
second run writes nothing. Runs a copy of this working tree's tracked files as its own process."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from helpers import ROOT, working_python3


def tracked_copy(target):
    """This tree's tracked files as they are now, less docs and tests (two thirds, and no install reads them), without
    `.git`: install_dirty has no commit to differ from there."""
    listed = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z'], capture_output=True, check=True).stdout
    for name in listed.decode('utf-8').split('\0'):
        source = ROOT / name
        if name and not {'docs', 'tests'} & set(name.split('/')[:-1]) and source.is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target / name)


def test_a_second_linux_apply_writes_nothing(tmp_path):
    sinter, home, empty_bin = tmp_path / 'Sinter', tmp_path / 'home', tmp_path / 'bin'
    tracked_copy(sinter)
    claude = home / '.claude'
    claude.mkdir(parents=True)
    working_python3(empty_bin)  # j172 D1: the apply checks "python3" runs (a Linux box has it); PATH holds only it
    # VS Code Server's list with both extensions current: no extension step, so no editor command line is ever looked for.
    board = json.loads((sinter / 'mods' / 'sinter-extension' / 'package.json').read_text(encoding='utf-8'))['version']
    listed = home / '.vscode-server' / 'extensions' / 'extensions.json'
    listed.parent.mkdir(parents=True)
    listed.write_text(json.dumps([{'identifier': {'id': 'anthropic.claude-code'}, 'version': '2.1.301'},
                                  {'identifier': {'id': 'sinter.sinter'}, 'version': board}]), encoding='utf-8')
    env = {'HOME': str(home), 'USERPROFILE': str(home), 'CLAUDE_CONFIG_DIR': str(claude), 'PATH': str(empty_bin)}
    if 'SYSTEMROOT' in os.environ:  # Windows: Python needs it to start
        env['SYSTEMROOT'] = os.environ['SYSTEMROOT']
    runs = [subprocess.run([sys.executable, str(sinter / 'sinter.py'), 'install', '--machine', 'linux', '--apply'],
                           cwd=sinter, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding='utf-8', timeout=120) for _ in range(2)]
    for run in runs:
        assert run.returncode == 0, run.stdout + run.stderr
    assert 'Written: ' in runs[0].stdout
    second = runs[1].stdout
    assert 'Nothing to write; the record is up to date.' in second
    assert 'Installed VS Code' not in second and 'command line' not in second
