"""Doctor's look for Graphify's own installer: Sinter runs Graphify only through the toolbox wrapper, so any of these
parts means someone ran upstream's installer or plugin. Read only: reported, never changed."""
import re
from pathlib import Path
from typing import Callable

from sinterlib.config import posix

SECTION = re.compile(r'^#{1,2} graphify[ \t]*$', re.MULTILINE)  # upstream's headings: H1 user-wide, H2 per project
HOOK = re.compile(r'graphify[^,{}\n]* hook-(?:guard|check)\b')
INSTRUCTION_FILES = ('CLAUDE.md', 'AGENTS.md', '.claude/CLAUDE.md', '.claude/AGENTS.md')
SETTINGS_FILES = ('settings.json', 'settings.local.json')


def _matches(path: Path, pattern: re.Pattern) -> bool:
    try:
        return bool(pattern.search(path.read_text(encoding='utf-8-sig', errors='replace')))
    except OSError:
        return False


def footprint(claude: Path, cwd: Callable[[], Path]) -> list[str]:
    """Each file or folder upstream's installer left, for this user and this project (left out when the working folder
    cannot be read)."""
    sections, folders, hooks = [claude / 'CLAUDE.md'], [claude], []
    try:
        project = cwd()
    except (OSError, ValueError):
        pass
    else:
        sections += [project / name for name in INSTRUCTION_FILES]
        folders.append(project / '.claude')
        hooks.append(project / '.codex' / 'hooks.json')
    settings = [folder / name for folder in folders for name in SETTINGS_FILES] + hooks
    skills = [folder / 'skills' / 'graphify' for folder in folders]
    found = [path for path in sections if _matches(path, SECTION)]
    found += [path for path in settings if _matches(path, HOOK)]
    found += [path for path in skills if path.is_dir()]
    return list(dict.fromkeys(posix(path) for path in found))
