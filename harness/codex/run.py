"""Runs one Sinter script for Codex: `run.py <skill>/<file>.py [args]` -> `<root>/skills/<skill>/<file>.py`, in this
process. Codex's texts name this one fixed file; the root is found at each run, so no text goes stale when Claude Code
arrives or leaves. One name has no file: `sinter-check/check.py` is answered here (CHECK). `server` and `server-child`
are Sinter's tool for Codex (SERVER): Codex starts the one, that one the other, nobody by hand. Stdlib only, Python
3.10+; the root block is sinterlib/roots.py's."""
import hashlib
import json
import os
import re
import runpy
import sys
from collections.abc import Mapping, MutableMapping
from pathlib import Path

SKILL_SCRIPT = re.compile(r'[A-Za-z0-9_-]+/[A-Za-z0-9_]+\.py')  # guard_codex_forms._SKILL_SCRIPT, kept equal by a test

CHECK = 'sinter-check/check.py'  # codex_texts.BUILT_IN_CHECK, kept equal by a test
SERVER = {'server': 'sessions/codex_server.py', 'server-child': 'sessions/codex_server_child.py'}
SERVER_FILE = '/codex_server'  # starts the name of each of its files: none runs as a skill script
RECORDED = re.compile(r'\.codex/(?:sinter/.+|AGENTS\.md|hooks\.json)|\.agents/(?:(?:skills|sinter/rules)/.+|sinter/run\.py)|\.sinter/.+')  # never a login file
NAMED = re.compile(rb'\.codex/sinter/run\.py"? ([A-Za-z0-9_-]+/[A-Za-z0-9_]+\.py)')  # codex_texts.SCRIPT_NAMED
BLOCK_MARK = '<!-- sinter agreement -->'  # sessions_setup_agents.BEGIN, kept equal by a test
SETUP = 'sessions/sessions.py'
OWN_RECORD, OWN_FILES = '.agents/sinter/root.json', ('.agents/sinter/run.py', '.sinter/sinter/installed.json')
NOT_SET_UP = ('Project: {folder} is not set up for Sinter yet. Nothing is wrong. To set it up, the user runs this in their '
              'own terminal, in that folder: {command} (then without --dry-run).')
NO_SHARED = "The record of Sinter's shared scripts is missing: {path}."  # own_root.MISSING, kept equal by a test
MEND = 'To mend it, the user runs in their own terminal: {command} (then with --apply).'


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
        raise ValueError(f"{name} is Sinter's tool for Codex: Codex starts it itself.")
    return _script(name, env)


def _script(name: str, env: MutableMapping[str, str]) -> Path:
    root = recorded_root(env)
    path = root / 'skills' / name
    if not path.is_file():
        raise ValueError(f'Sinter in {root} has no script {name}.')
    return path


def _record(path: Path) -> dict:
    """An install record; ValueError: one line saying why there is none to read."""
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        raise ValueError(f'No install record: {path}') from None
    except (OSError, ValueError) as error:
        raise ValueError(f'Cannot read the install record {path}: {error}') from error
    if not isinstance(data, dict) or not isinstance(data.get('files'), dict):
        raise ValueError(f'Cannot read the install record {path}: it lists no files')
    return data


def install_command(home: Path) -> str:
    """Codex's install as the user runs it from any folder: the clone its record names; no record: no path."""
    try:
        clone = _record(home / '.codex' / 'sinter' / 'installed.json').get('sinter')
    except ValueError:
        clone = None
    script = f'"{clone}/sinter.py"' if isinstance(clone, str) and clone else 'sinter.py'
    return f"{'python' if sys.platform == 'win32' else 'python3'} {script} install --harness codex"


def _file_problem(home: Path, item_id: str, digest: object) -> str | None:
    if not RECORDED.fullmatch(item_id) or '..' in item_id.split('/') or '\\' in item_id:
        return f"Not one of Sinter's files, but recorded: {item_id}"
    try:
        data = (home / item_id).read_bytes()
    except FileNotFoundError:
        return f'Missing: ~/{item_id}'
    except OSError as error:
        return f'Cannot read: ~/{item_id} ({error.strerror or error})'
    return None if hashlib.sha256(data).hexdigest() == digest else f'Changed since the install: ~/{item_id}'


def _own_files(home: Path) -> dict | None:
    """The files Codex uses of those Sinter's tools share, from their record; None: an install from before it, whose
    own record lists them."""
    path = home / OWN_RECORD
    if not path.exists():
        return None
    record = _record(path)
    tools = record.get('tools')
    entry = tools.get('codex') if isinstance(tools, dict) else None
    names = entry.get('skills') if isinstance(entry, dict) else None
    folders = tuple(f'.sinter/skills/{name}/' for name in names) if isinstance(names, list) else ()
    return {item_id: digest for item_id, digest in record['files'].items()
            if not item_id.startswith('.sinter/') or item_id.startswith(folders)}


def check_files(home: Path, env: Mapping[str, str]) -> list[str]:
    """What is wrong with Sinter's files for Codex, one line each: no root, a recorded file gone or changed, a script
    a text names that the root lacks. Reads only."""
    problems, files, root = [], {}, None
    try:
        root = recorded_root(dict(env))
    except ValueError as reason:
        problems.append(f'No Sinter folder to work from: {reason}')
    try:
        files.update(_record(home / '.codex' / 'sinter' / 'installed.json')['files'])
        own = _own_files(home)
        if own is not None:  # its ids in Codex's record count for nobody from then on
            files = {item_id: digest for item_id, digest in files.items() if not item_id.startswith('.sinter/')} | own
        elif not any(item_id.startswith('.sinter/') for item_id in files) \
                and any((home / item_id).is_file() for item_id in OWN_FILES):
            problems.append(NO_SHARED.format(path=(home / OWN_RECORD).as_posix()))
        shared = _record(home / '.agents' / 'sinter' / 'installed.json')
        tools = shared.get('tools')
        names = tools.get('codex', []) if isinstance(tools, dict) else []
        files.update({item_id: digest for item_id, digest in shared['files'].items()
                      if item_id.split('/')[2:3] and item_id.split('/')[2] in names})
    except ValueError as reason:
        problems.append(str(reason))
    found = {item_id: _file_problem(home, item_id, digest) for item_id, digest in files.items()}
    problems += [problem for problem in found.values() if problem]
    named = {}
    for item_id, problem in found.items():
        if root is not None and problem is None and item_id.endswith('.md'):
            named.update(dict.fromkeys(NAMED.findall((home / item_id).read_bytes()), item_id))
    problems += [f'Missing script: {root / "skills" / name.decode()} (named in ~/{item_id})'
                 for name, item_id in named.items()
                 if name.decode() != CHECK and not (root / 'skills' / name.decode()).is_file()]
    if root is not None:
        kind = 'its own' if root == home / '.sinter' else "shared with Claude Code"
        print(f"Sinter's folder: {root} ({kind}). Files checked: {len(files)}.")
    return problems


def project_line(folder: Path, home: Path, env: Mapping[str, str]) -> str | None:
    """What to tell about the project at or above `folder`: Sinter's block is not in its AGENTS.md; None: set up, no
    project (the home folder), or no way to know."""
    ups = [folder, *folder.parents]
    below = ups[:ups.index(home)] if home in ups else ups  # the home folder is no project, nor is what lies above it
    tops = (each for each in below if (each / '.git').exists() or (each / '.claude' / 'session-roles').exists())
    # none found: `folder`, but below a home folder that is a repository setup would take that one, and refuse
    top = next(tops, None if home in ups and (home / '.git').exists() else folder)
    try:
        root = recorded_root(dict(env))
        if not below or top is None or not (root / 'skills' / SETUP).is_file():
            return None
        text = (top / 'AGENTS.md').read_bytes() if (top / 'AGENTS.md').is_file() else b''
    except (OSError, ValueError):
        return None
    if BLOCK_MARK.encode() in text:
        return None
    named = root == home / '.sinter' or (top / '.claude' / 'rules' / 'sessions.md').is_file()
    python = 'python' if sys.platform == 'win32' else 'python3'
    return NOT_SET_UP.format(folder=top, command=f'{python} "$HOME/.codex/sinter/run.py" {SETUP} setup '
                             + ('' if named else '--user "<your name>" ') + '--dry-run')


def check() -> int:
    problems = check_files(Path.home(), os.environ)
    line = project_line(Path.cwd(), Path.home(), os.environ)
    if line:
        print(line)
    end = [MEND.format(command=install_command(Path.home())), 'Files: FAILED'] if problems else ['Files: pass']
    print(*problems, *end, sep='\n')
    return 1 if problems else 0


def main() -> None:
    if sys.argv[1:2] == [CHECK]:
        sys.exit(check())
    words = sys.argv[2:]
    try:
        if sys.argv[1:2] and sys.argv[1] in SERVER:
            if words:
                raise ValueError(f'{sys.argv[1]} takes no arguments.')
            os.environ['NoDefaultCurrentDirectoryInExePath'] = '1'  # Windows: no program from the working folder
            path = _script(SERVER[sys.argv[1]], os.environ)
            words = [os.path.abspath(__file__)] if sys.argv[1] == 'server' else []  # what starts each child
        else:
            path = script_path(sys.argv[1] if len(sys.argv) > 1 else '', os.environ)
    except ValueError as reason:
        print(f'run.py: {reason}', file=sys.stderr)
        sys.exit(2)
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:] = [str(path.parent), *(entry for entry in sys.path if os.path.normcase(entry) != here)]
    sys.argv[:] = [str(path), *words]
    runpy.run_path(str(path), run_name='__main__')


if __name__ == '__main__':
    main()
