"""Which folder every Sinter script works from: Claude's config folder when Sinter is recorded there, else Sinter's own
`~/.sinter`, of the same shape. `has_record`, `account_folders`, `own_root` and `config_root` are copied into each
script that runs alone, harness/codex/run.py and harness/launcher/run.py among them; `install_root` is the install's: it
refuses where they guess."""
import os
from collections.abc import Mapping
from pathlib import Path

from sinterlib.config import Refusal, home_dir

OWN = '.sinter'  # under home, as own_root has it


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


def _same(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def install_root(env: Mapping[str, str]) -> tuple[Path, str]:
    """(root, 'claude' | 'own') an install without Claude's own writes to: config_root's answer, but the one account
    folder with a record (run.py names it to its scripts), and `~/.sinter` before it has a record. Refuses where the
    scripts would work from another folder than the one written."""
    home = home_dir(env)
    own = home / OWN
    root = config_root(env, home)
    named = bool(env.get('CLAUDE_CONFIG_DIR'))
    try:
        main = has_record(home / '.claude')
        accounts = [] if main or not home.is_dir() else account_folders(home)
        if named and (_same(root, own) or not (has_record(root) or main or accounts)):
            raise Refusal(f'CLAUDE_CONFIG_DIR names {root}, where Sinter is not installed for Claude Code: unset it, '
                          'or install Sinter for Claude Code there.')
    except OSError as error:
        raise Refusal(f'Cannot tell where Sinter is installed: {error}') from error
    if named or main:
        return root, 'claude'
    if len(accounts) > 1:
        raise Refusal('Sinter is installed in several Claude folders (' + ', '.join(map(str, accounts))
                      + '): set CLAUDE_CONFIG_DIR to the one to use.')
    return (accounts[0], 'claude') if accounts else (own, 'own')


def work_root(env: Mapping[str, str]) -> Path:
    """install_root's folder, never refusing: Claude Code's config folder where that one refuses."""
    from sinterlib.config import config_dir
    try:
        return install_root(env)[0]
    except Refusal:
        return config_dir(env)
