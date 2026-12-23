"""Read-only look at Codex's config files for `sandbox_mode = "danger-full-access"` (plan warning).
Files: ~/.codex/config.toml and ~/.codex/*.config.toml; top level or a [profiles.*] table. Never written.
The CLI flag and the app's full-access mode are not in these files: $sinter-check catches them."""
import re
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

FULL = 'danger-full-access'
WARNING = "Codex runs without its sandbox here: Sinter's guard then stops accidents only."
_TABLE = re.compile(r'^\[\[?\s*([^\[\]]+?)\s*\]\]?\s*(#.*)?$')  # [table] or [[array table]]
_KEY = re.compile(r'''^sandbox_mode\s*=\s*(?:"([^"]*)"|'([^']*)')\s*(?:#.*)?$''')


def _from_parsed(data: dict) -> bool:
    if data.get('sandbox_mode') == FULL:
        return True
    profiles = data.get('profiles')
    return isinstance(profiles, dict) and any(
        isinstance(table, dict) and table.get('sandbox_mode') == FULL for table in profiles.values())


def _from_lines(text: str) -> bool:
    """Fallback reader: top level and [profiles.*] tables only; a commented line never counts."""
    scope = True  # top level
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        table = _TABLE.match(line)
        if table:
            name = table.group(1)
            scope = name == 'profiles' or name.startswith('profiles.')
            if line.startswith('[['):
                scope = False
            continue
        key = _KEY.match(line)
        if scope and key and (key.group(1) or key.group(2)) == FULL:
            return True
    return False


def _full_access(path: Path) -> bool:
    try:
        text = path.read_text(encoding='utf-8-sig')  # Notepad's BOM
    except (OSError, UnicodeDecodeError):
        return False
    if tomllib is not None:
        try:
            return _from_parsed(tomllib.loads(text))
        except tomllib.TOMLDecodeError:
            pass
    return _from_lines(text)


def warning_lines(home: Path) -> list[str]:
    """The warning line when any Codex config file under home/.codex sets full access; else []."""
    folder = home / '.codex'
    files = [folder / 'config.toml', *sorted(folder.glob('*.config.toml'))]
    return [WARNING] if any(path.is_file() and _full_access(path) for path in files) else []
