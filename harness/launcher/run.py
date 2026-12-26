"""Runs one Sinter script for any tool: `run.py <skill>/<file>.py [args]` -> `<root>/skills/<skill>/<file>.py`, in this
process. What a project's files name: the root is found at each run, so no text goes stale when a tool arrives or
leaves. Stdlib only, Python 3.10+; the root block is sinterlib/roots.py's, recorded_root harness/codex/run.py's."""
import json
import os
import re
import runpy
import sys
from collections.abc import Mapping, MutableMapping
from pathlib import Path

SKILL_SCRIPT = re.compile(r'[A-Za-z0-9_-]+/[A-Za-z0-9_]+\.py')
SERVER_FILE = '/codex_server'  # starts the name of each file of Sinter's tool for Codex, which Codex starts itself
RECORD_FOLDERS = ('.sinter', '.claude', '.codex', '.gemini')  # under home; each install record names the clone


def has_record(folder: Path) -> bool:
    """Whether config folder `folder` holds an install record: `sinter`'s, or an old install's in `cide` until the state
    move marked it left. Unreadable, or a link whose target is away -> OSError: never read as "no record", which would
    move the root."""
    def there(*parts: str) -> bool:
        try:
            os.stat(folder.joinpath(*parts))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    if there('sinter', 'installed.json') or (there('cide', 'installed.json') and not there('sinter', '.migrated')):
        return True
    if os.path.lexists(folder) and not os.path.exists(folder):
        raise OSError(f'{folder} is a link whose target cannot be reached')
    return False


def account_folders(home: Path) -> list[Path]:
    """Each account's `.claude-<name>` in the home folder with a record, by name. Lists it; unreadable -> OSError."""
    names = sorted(name for name in os.listdir(home) if os.path.normcase(name).startswith('.claude-'))
    return [home / name for name in names if has_record(home / name)]


def own_root(home: Path) -> Path | None:
    """Home's `.sinter` when Sinter is recorded there and in no Claude folder, else None."""
    own = home / '.sinter'
    return own if config_root({}, home) == own else None


def config_root(env: Mapping[str, str], home: Path | None = None) -> Path:
    """The folder Sinter works from: CLAUDE_CONFIG_DIR; home's `.sinter` when only it has a record; else home's
    `.claude`, also when an account's `.claude-<name>` has a record (it may be a hand copy: never picked here) or a
    folder is unreadable. Copied into every script that runs alone (source: sinterlib/roots.py);
    tests/test_sinter_data_dir.py keeps the copies equal."""
    value = env.get('CLAUDE_CONFIG_DIR')
    if value is None and os.name == 'nt' and env is not os.environ:  # a plain dict may hold the name in another case
        value = next((found for name, found in env.items() if name.upper() == 'CLAUDE_CONFIG_DIR'), None)
    if value:
        return Path(value)
    home = Path.home() if home is None else home
    claude, own = home / '.claude', home / '.sinter'
    try:  # the home folder is listed last: only a machine with an own record pays for it
        alone = not has_record(claude) and has_record(own) and not account_folders(home)
    except OSError:
        return claude
    return own if alone else claude


def recorded_root(env: MutableMapping[str, str]) -> Path:
    """config_root, or the only account folder with a record: CLAUDE_CONFIG_DIR in `env` then names it, so the script
    and what it starts work from that folder too. ValueError: one line, no install or several."""
    root = config_root(env)
    try:
        if has_record(root):
            return root
        accounts = [] if env.get('CLAUDE_CONFIG_DIR') else account_folders(Path.home())
    except OSError as error:
        raise ValueError(f'cannot read whether Sinter is installed in {root}: {error}') from error
    if len(accounts) > 1:
        raise ValueError('Sinter is installed in several Claude folders (' + ', '.join(map(str, accounts))
                         + '): set CLAUDE_CONFIG_DIR to the one to use.')
    if not accounts:
        raise ValueError(f'no Sinter install in {root}: install Sinter '
                         f'({install_command(Path.home())}).')
    env['CLAUDE_CONFIG_DIR'] = str(accounts[0])
    return accounts[0]


def script_path(name: str, env: MutableMapping[str, str]) -> Path:
    """The script `name` means; ValueError: one line saying why none runs."""
    if not SKILL_SCRIPT.fullmatch(name):
        raise ValueError(f'the first argument is <skill>/<file>.py, two plain names, not {name!r}.')
    if SERVER_FILE in name.lower():
        raise ValueError(f'{name} is not a script to run by hand.')
    root = recorded_root(env)
    path = root / 'skills' / name
    if not path.is_file():
        raise ValueError(f'Sinter in {root} has no script {name}.')
    return path


def install_command(home: Path) -> str:
    """The install as the user runs it from any folder: the clone a record names; none readable: no path."""
    script = 'sinter.py'
    for folder in RECORD_FOLDERS:
        try:
            data = json.loads((home / folder / 'sinter' / 'installed.json').read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        clone = data.get('sinter') if isinstance(data, dict) else None
        if isinstance(clone, str) and clone:
            script = f'"{clone}/sinter.py"'
            break
    return f"{'python' if sys.platform == 'win32' else 'python3'} {script} install"


def main() -> None:
    try:
        path = script_path(sys.argv[1] if len(sys.argv) > 1 else '', os.environ)
    except ValueError as reason:
        print(f'run.py: {reason}', file=sys.stderr)
        sys.exit(2)
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:] = [str(path.parent), *(entry for entry in sys.path if os.path.normcase(entry) != here)]
    sys.argv[:] = [str(path), *sys.argv[2:]]
    runpy.run_path(str(path), run_name='__main__')


if __name__ == '__main__':
    main()
