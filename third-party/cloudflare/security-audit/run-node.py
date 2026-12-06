"""Sinter's addition to this skill (not upstream): run one of its validators with whatever Node runtime this machine
has, so an audit validates where Node is not installed. In order: `node` on PATH; VS Code Server's bundled node (a VS
Code Remote host); VS Code itself run as Node (ELECTRON_RUN_AS_NODE=1). Python 3 alone, any system.

    python3 run-node.py validate-findings.cjs <output-dir>/findings.json      (Windows: python)
    python3 run-node.py validate-coverage-ledger.cjs <output-dir>/coverage-ledger.json

Exit: the validator's own; 2 for a script that is not one of this skill's validators; 3 when no runtime is found.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REFUSED, NO_RUNTIME = 2, 3
# VS Code's own executable, per system; `{NAME}` is an environment variable, `~` the home folder.
VS_CODE = {
    'win32': ['{LOCALAPPDATA}/Programs/Microsoft VS Code/Code.exe', '{ProgramFiles}/Microsoft VS Code/Code.exe'],
    'darwin': ['/Applications/Visual Studio Code.app/Contents/MacOS/Electron',
               '/Applications/Visual Studio Code.app/Contents/MacOS/Code',
               '~/Applications/Visual Studio Code.app/Contents/MacOS/Electron'],
    'linux': ['/usr/share/code/code', '/snap/code/current/usr/share/code/code'],
}
SERVER_NODES = ('.vscode-server/bin/*/node', '.vscode-server/cli/servers/*/server/node')  # old layout, then new


def validators():
    return sorted(path.name for path in HERE.glob('validate-*.cjs') if not path.name.endswith('.test.cjs'))


def runtime(which=shutil.which, home=None, env=os.environ, platform=sys.platform, exists=os.path.isfile):
    """(command, extra environment, what it is) for a Node runtime here, or None."""
    node = which('node')
    if node:
        return [node], {}, 'node on PATH'
    home = Path(home) if home is not None else Path.home()
    servers = [path for pattern in SERVER_NODES for path in home.glob(pattern) if path.is_file()]
    if servers:
        return [str(max(servers, key=lambda path: path.stat().st_mtime))], {}, 'VS Code Server\'s node'
    key = 'win32' if platform.startswith('win') else 'darwin' if platform == 'darwin' else 'linux'
    for place in VS_CODE[key]:
        try:
            path = place.replace('~', str(home), 1) if place.startswith('~') else place.format(**env)
        except KeyError:
            continue  # its environment variable is not set here
        if exists(path):
            return [path], {'ELECTRON_RUN_AS_NODE': '1'}, 'VS Code run as Node'
    return None


def main(argv):
    if not argv or argv[0] not in validators():
        print(f'run-node.py runs only this skill\'s validators: {", ".join(validators())}.', file=sys.stderr)
        return REFUSED
    found = runtime()
    if found is None:
        print('No Node runtime here (node on PATH, VS Code Server\'s, or VS Code\'s own): the validators cannot run, '
              'so a full audit ends with run_status "incomplete" (Phase 4). Install Node to validate.',
              file=sys.stderr)
        return NO_RUNTIME
    command, extra, what = found
    print(f'run-node.py: {what} ({command[0]})', file=sys.stderr)
    try:
        # Captured and passed on: VS Code's Windows executable is a GUI program, which gets no standard handles
        # unless they are pipes, so its output would otherwise be lost. A validator caps its own output.
        done = subprocess.run(command + [str(HERE / argv[0])] + argv[1:], env={**os.environ, **extra},
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
    except OSError as error:
        print(f'run-node.py: {command[0]} did not start: {error}', file=sys.stderr)
        return NO_RUNTIME
    sys.stdout.write(done.stdout)
    sys.stderr.write(done.stderr)
    return done.returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
