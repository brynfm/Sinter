"""Names and texts an outside package chose: which file names an install could not take, and how any of it is shown."""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from sinterlib.config import Refusal

SHOWN_NAME = 120  # characters of a name in a message: a name can be a whole sentence
RESERVED = re.compile(r'(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9\u00b9\u00b2\u00b3]) *(?:\..*)?', re.IGNORECASE)
SHORT_NAME = re.compile(r'[^.]{1,7}~[0-9]+(?:\.[^.]{1,3})?')  # Windows' second name for a longer one: FRONTE~1 = frontend-design
GIT_FOLDER = re.compile(r'\.git[ .]*|git~[0-9]+', re.IGNORECASE)  # unpacked, it would be a repository with hooks
NOT_ON_WINDOWS = frozenset('\\:<>"|?*')
LONGEST_PART = 255  # bytes, what Linux takes
LONGEST_PATH = 240  # UTF-16 units: Windows takes 260 with the folder it is put in
# Zero-width, direction-changing, invisible, terminal control and tag characters; two variation selectors in a row
# carry hidden text, one after an emoji is ordinary.
HIDDEN_LETTERS = (
    '[\\x00-\\x08\\x0e-\\x1f\\x7f-\\x9f\\u00ad\\u034f\\u061c\\u115f\\u1160\\u17b4\\u17b5\\u180b-\\u180f'
    '\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\u3164\\ufe00-\\ufe0d\\ufeff\\uffa0\\ufff9-\\ufffb'
    '\\U0001d173-\\U0001d17a\\U000e0000-\\U000e0fff]|'
    '[\\ufe0e\\ufe0f]{2}')
HIDDEN = re.compile(HIDDEN_LETTERS)


def _invisible(letter: str) -> bool:
    """A control, direction-changing, unassigned or line-breaking character."""
    kind = unicodedata.category(letter)
    return kind[0] == 'C' or kind in ('Zl', 'Zp')


def shown(name: str) -> str:
    """A name in plain ASCII, everything else as an escape: the form every message and batch file holds."""
    return name.encode('unicode_escape', 'surrogatepass').decode('ascii')


def visible(line: str) -> str:
    """One line of outside text with its invisible characters as escapes; tabs stay."""
    if line.isascii() and line.isprintable():
        return line
    line = HIDDEN.sub(lambda letters: shown(letters.group()), line)
    return ''.join(shown(letter) if letter != '\t' and _invisible(letter) else letter for letter in line)


def _fault(name: str) -> str:
    if not (name.isascii() and name.isprintable()) and any(map(_invisible, name)):
        return 'a control or direction-changing character'
    if NOT_ON_WINDOWS & set(name):
        return 'a character no Windows file name takes'
    if len(name.encode('utf-16-le', 'surrogatepass')) // 2 > LONGEST_PATH:
        return 'a path too long for Windows'
    for part in name.split('/'):
        if part in ('', '.', '..'):
            return 'a path that leaves its folder'
        if part[-1] in ' .':
            return 'a trailing dot or space'
        if RESERVED.fullmatch(part):
            return 'a name Windows reserves'
        if GIT_FOLDER.fullmatch(part):
            return 'a git folder'
        if SHORT_NAME.fullmatch(part):
            return 'a short name Windows may hold for another'
        if len(part.encode('utf-8', 'surrogatepass')) > LONGEST_PART:
            return 'a name too long to unpack'
    return ''


def _unsafe(name: str, fault: str) -> Refusal:
    return Refusal(f'unsafe file name: {fault}: {shown(name)[:SHOWN_NAME]}')


def _on_disk(name: str) -> str:
    """The name as a disk that ignores case compares it."""
    return unicodedata.normalize('NFC', name).casefold()


def refuse_unsafe(files: Iterable[str], folders: Iterable[str] = ()) -> None:
    """Refusal for a name that would leave its folder, break an install, or land on another file's or in another folder."""
    met: set[str] = set()
    parents: dict[str, str] = {}
    for name in folders:
        if fault := _fault(name):
            raise _unsafe(name, fault)
    for name in files:
        if fault := _fault(name):
            raise _unsafe(name, fault)
        same = _on_disk(name)
        if same in met:
            raise _unsafe(name, 'two names equal but for case')
        met.add(same)
        folder = name
        while '/' in folder:
            folder = folder.rpartition('/')[0]
            met_as = parents.get(_on_disk(folder))
            if met_as not in (None, folder):
                raise _unsafe(name, 'two folders equal but for case')
            if met_as:
                break
            parents[_on_disk(folder)] = folder
    for same in met & parents.keys():
        raise _unsafe(parents[same], 'a file and a folder of one name')
