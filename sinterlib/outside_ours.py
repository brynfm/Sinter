"""Sinter's own lines about an outside source: which files hold them, what they name, which of them forbid or limit."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable

from sinterlib import outside_text
from sinterlib.outside_names import shown, visible
from sinterlib.outside_scan import Tree

FOLDERS = ('rules', 'skills', 'hooks', 'agents', 'chat', 'settings', 'machines', '.claude', 'third-party')
ENDINGS = {'.md', '.py', '.json', '.ts', '.mjs', '.txt'}
NOT_OURS = {'node_modules', 'worktrees', 'session-roles', 'tests', 'test', '__pycache__'}
MAX_FILE = 1_000_000
MOST_LINES = 40
LINE = 300  # characters of a line shown
SHORT_NAME = 4  # a shorter removed name is in every file
# In doubt it counts: a line too many costs one entry in a ruling, one too few a ban.
BAN = re.compile(r"(?<![a-z])(?:never|not|no|nor|none|only|cannot|must|without|unless|until|before|avoid|limit(?:s|ed|ing)?|"
                 r"refus(?:e|es|ed|ing|al)|forbid(?:s|den|ding)?|forbade|ask|yes|stop|void|leave out|opt out|at most|off|"
                 r"(?:ignor|skip|exclud|disabl|block|delet|remov|confirm|approv|warn|den(?:y|ie))\w*)(?![a-z])|n['\u2019]t(?![a-z])", re.IGNORECASE)
RULE_MARK = re.compile(r'\b[A-Z]{1,2}\d{1,3}\b')
PROSE = {'.md', '.txt'}
ITEM = re.compile(r'\s*(?:[-*+]\s|\d+[.)]\s|#|\||$)')  # a line that goes on from no other


@dataclass(frozen=True)
class SinterFile:
    path: str
    text: str


def is_ours(path: str) -> bool:
    """Of a copy only its SOURCE.md is Sinter's."""
    place = PurePosixPath(path)
    return place.parts[0] in FOLDERS and place.suffix in ENDINGS and NOT_OURS.isdisjoint(place.parts[1:-1]) and \
        (place.parts[0] != 'third-party' or place.name == 'SOURCE.md')


def sinter_files(root: Path) -> list[SinterFile]:
    found = []
    for name in FOLDERS:
        for folder, inside, files in os.walk(root / name):
            inside[:] = sorted(set(inside) - NOT_OURS)
            for path in (Path(folder, file) for file in sorted(files)):
                place = path.relative_to(root).as_posix()
                try:
                    if is_ours(place) and path.stat().st_size <= MAX_FILE:
                        found.append(SinterFile(place, path.read_text(encoding='utf-8')))
                except (OSError, UnicodeDecodeError):
                    continue
    return found


def names_source(text: str, source: str) -> bool:
    return re.search(rf'(?<![a-z]){re.escape(source)}(?![a-z])', text, re.IGNORECASE) is not None


def _word(name: str) -> re.Pattern:
    return re.compile(rf'(?<![\w-]){re.escape(name)}(?![\w-])')


def _standing(names: list[str], new: Tree) -> set[str]:
    """Those a file of the new version holds, or that are one: a document that stops naming a script removes no script."""
    paths, found = '\n'.join((*new.hashes, *new.links, *new.left_out)), set()
    for path in ('', *new.hashes) if names else ():
        data = new.read(path) if path else paths.encode('utf-8', 'surrogateescape')
        text = '' if b'\0' in data else outside_text.text_of(data)
        found |= {name for name in names if name not in found and name in text and _word(name).search(text)}
    return found


def sinter_lines(files: Iterable[SinterFile], source: str, removed: list[str], new: Tree) -> list[str]:
    """Lines of Sinter's own files about this source that name something no file of its new version holds."""
    about = [file for file in files if names_source(file.text, source)]
    named = [name for name in removed if len(name) > SHORT_NAME and any(_word(name).search(file.text) for file in about)]
    standing = _standing(named, new)
    gone = [_word(name) for name in named if name not in standing]
    found = [f'- {shown(file.path)}:{number}: {visible(line.strip())[:LINE]}' for file in about
             for number, line in enumerate(file.text.split('\n'), 1) if any(word.search(line) for word in gone)]
    return found[:MOST_LINES] + ([f'- and {len(found) - MOST_LINES} more'] if len(found) > MOST_LINES else [])


def bans(path: str, text: str) -> set[int]:
    """Numbers of the lines that forbid, limit or carry a rule's mark; in prose every line of such an item, as a ban can
    stand on one line and what it forbids on the next."""
    found, item = set(), []
    lines, prose = text.split('\n'), PurePosixPath(path).suffix in PROSE
    for number, line in enumerate([*lines, ''], 1):
        if item and (not prose or ITEM.match(line)):
            if any(BAN.search(lines[one - 1]) or RULE_MARK.search(lines[one - 1]) for one in item):
                found.update(item)
            item = []
        item.append(number)
    return found
