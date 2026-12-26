"""Outside sessions' path rules: the path resolver (realpath to a fixed point, Windows trims, 8.3 long names, device
and drive-letter names, case folds) and the write fence a bound Pi row's `write` and `edit` pass through (spec D6).
Importers: pi/guard_pi.py, pi/pi_session_hook.py, outside_hook_privacy.py.

Stdlib plus outside_hook_core only, never imports a sessions module; outside_hook_core never imports this file. Found
beside its importer, as the core is: Pi's agent folder (extensions/sinter-session/), the notice layout
(sinter/notice/skills/sessions/skill/), the repo and Claude install (one folder above pi/)."""

from __future__ import annotations

import os
import re
import string
import sys
import unicodedata
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Callable

import outside_hook_core as core

BACKSLASH = core.BACKSLASH


# -- the path resolver: pi/guard_pi.py and outside_hook_privacy.py import it -----------------------------------------
VERBATIM = BACKSLASH * 2 + '?' + BACKSLASH
VERBATIM_UNC = VERBATIM + 'UNC' + BACKSLASH
ASCII_FOLD = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
SETTLE_ROUNDS = 6
DEVICE_NAMES = frozenset({'con', 'prn', 'aux', 'nul', 'conin$', 'conout$'})
DEVICE_DIGITS = '0123456789' + chr(0xB9) + chr(0xB2) + chr(0xB3)  # COM1, COM superscript one..three
DRIVE = re.compile('[A-Za-z]:')
NETWORK = (BACKSLASH * 2, '//')


LINKS_MOST = 40  # as Linux counts them
LOCAL_DRIVE = re.compile(r'^\\\\\?\\(?=[A-Za-z]:)')  # how Windows spells a link's local target
NETWORK_PLACE = re.compile(r'^\\\\\?\\UNC\\', re.I)  # and one on another host
LOCAL_VOLUME = re.compile(r'\\\\\?\\Volume\{[^\\]*\}\\?$', re.I)
KERNEL_NAME = re.compile(r'\\(?:Device|DosDevices|Global|GLOBAL\?\?|Sessions|\?\?)\\', re.I)  # a link made by hand can name a host this way
VERBATIM_START = '\\\\?\\'
DRIVE_SHARE = re.compile(r'^\\\\[^\\]+\\+([A-Za-z])\$(?=\\|$)')


class Denied(Exception):
    """A judged refusal; its text goes back to the agent."""


def settle(path: str, windows: bool) -> str:
    """Normalise until a fixed point: a trim can uncover a junction the previous realpath could not see."""
    current = path
    for _ in range(SETTLE_ROUNDS):
        following = _normalise(current, windows)
        if following == current:
            return current
        current = following
    raise Denied('path does not settle to one real path')


def _normalise(path: str, windows: bool) -> str:
    resolved = os.path.realpath(path)
    if windows:
        resolved = _long_name(_trim_names(strip_verbatim(resolved)))
    return resolved


def strip_verbatim(path: str) -> str:
    if path.startswith(VERBATIM_UNC):
        return BACKSLASH * 2 + path[len(VERBATIM_UNC):]
    if path.startswith(VERBATIM):
        return path[len(VERBATIM):]
    return path


def _trim_names(path: str) -> str:
    """Windows opens `name.`, `name `, `name::$DATA` and `name:stream` as `name`: cut each name the same way."""
    drive, rest = os.path.splitdrive(path)
    trimmed = []
    for name in rest.replace('/', BACKSLASH).split(BACKSLASH):
        if name:
            name = name.split(':', 1)[0].rstrip('. ')
            if not name:
                raise Denied('a path name is empty after Windows trims')
        trimmed.append(name)
    return drive + BACKSLASH.join(trimmed)


_get_long_path_name: Callable[[str, Any, int], int] | None = None


def _long_name(path: str) -> str:
    """8.3 names -> long names on the longest existing prefix (GetLongPathNameW)."""
    function = _long_path_function()
    if function is None:
        return path
    import ctypes
    head, tail = path, list[str]()
    while True:
        size = function(head, None, 0)
        if size:
            buffer = ctypes.create_unicode_buffer(size)
            if function(head, buffer, size):
                return os.path.join(buffer.value, *reversed(tail))
        parent, name = os.path.split(head)
        if not name or parent == head:
            return path
        tail.append(name)
        head = parent


def _long_path_function() -> Callable[[str, Any, int], int] | None:
    global _get_long_path_name
    if os.name != 'nt':
        return None
    if _get_long_path_name is None:
        import ctypes
        function = getattr(ctypes, 'windll').kernel32.GetLongPathNameW
        function.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        function.restype = ctypes.c_uint32
        _get_long_path_name = function
    return _get_long_path_name


def without_share(path: str) -> str:
    """A path typed by a drive's own share (`localhost`, then `C$`) by its drive letter, whatever the host: this machine
    has many names, and another's share read as a drive here only adds refusals."""
    return DRIVE_SHARE.sub(lambda found: found[1] + ':', path)


def on_network(path: str | os.PathLike[str]) -> bool:
    """A path as written, or as the system reads it (`/\\host` too), that names another host."""
    text = os.fspath(path)
    return text.startswith(NETWORK) or os.path.normpath(text).startswith(NETWORK)


def short_form(target: str) -> str:
    """A link's target without the long spelling Windows gives it; any other text as it is."""
    return NETWORK_PLACE.sub(lambda found: found[0][:2], LOCAL_DRIVE.sub('', target))


def long_form(path: str) -> str:
    """A full Windows path in the spelling that has no length limit."""
    return VERBATIM_START + ('UNC' + path[1:] if on_network(path) else path)


def share_of(path: str) -> str:
    """The host and share a network path starts with, in one spelling; '' for any other path."""
    text = os.path.normpath(short_form(path))
    return os.path.normcase(os.path.splitdrive(text)[0]) if on_network(text) else ''


def database_leads_to_network(database: Path, opened: str | os.PathLike[str]) -> bool:
    """SQLite opens the files beside a database too."""
    return any(leads_to_network(f'{database}{end}', opened) for end in ('', '-journal', '-wal', '-shm'))


def hides_links(text: str, is_target: bool = False) -> bool:
    """A kernel name; or a text Windows walks as written, its long spelling and a link's target: to tidy a name's last
    dot away, or a `..` in the first, would miss a link."""
    is_long = text.startswith(VERBATIM_START)
    return os.name == 'nt' and (KERNEL_NAME.match(text) is not None or (is_long or is_target) and any(
        part.endswith(('.', ' ')) and (is_long or part not in ('.', '..')) for part in re.split(r'[/\\]', text)))


def leads_to_network(path: str | os.PathLike[str], opened: str | os.PathLike[str] | None = None) -> bool:
    """Whether opening `path` would ask another host, with the user's login on Windows: each part's link is read as
    text before anything behind it is opened. More links than LINKS_MOST: yes. `opened`: a folder the chat already
    works in; the share it lies on is no news."""
    if hides_links(os.fspath(path)):
        return True
    at, names, links = '', [os.path.abspath(short_form(os.fspath(path)))], 0
    own: list[str] = []

    def is_foreign(text):
        if not on_network(text):
            return False
        if opened is not None and not own:  # asked once: on a share it is slow
            own.append(share_of(os.path.realpath(opened)))
        return not own or share_of(text) != own[0] or not own[0]
    while names:
        name = names.pop()
        there = os.path.join(at, name)
        if is_foreign(there):
            return True
        if os.path.isabs(name):
            at, rest = os.path.splitdrive(name)
            at += os.sep
            names += [part for part in reversed(re.split(r'[/\\]' if os.name == 'nt' else '/', rest)) if part]
            continue
        if os.name == 'nt' and (name[-1] in '. ' or ':' in name):  # Windows opens another name than the one written
            return True
        try:  # verbatim: a path past the old length limit is read too
            target = os.readlink(long_form(there) if os.name == 'nt' else there)
        except (OSError, ValueError):  # no link, or nothing there
            at = there
            continue
        links += 1
        if links > LINKS_MOST:
            return True
        if LOCAL_VOLUME.match(target):  # a disk mounted in a folder: read as that folder
            at = there
            continue
        if hides_links(target, is_target=True):
            return True
        target = short_form(target)
        if is_foreign(target):
            return True
        names.append(os.path.abspath(os.path.join(at, target)))
    return False


def fold(text: str, windows: bool) -> str:
    """ASCII-only case fold: realpath gives the root part its on-disk case; full casefold could merge distinct names."""
    return text.translate(ASCII_FOLD) if windows else text


def names_below(resolved: str, root: str, windows: bool) -> list[str] | None:
    """Names below `root` ([] = the root itself); None when `resolved` is outside it."""
    if fold(resolved, windows) == fold(root, windows):
        return []
    prefix = root if root.endswith(os.sep) else root + os.sep
    if len(resolved) <= len(prefix) or fold(resolved[:len(prefix)], windows) != fold(prefix, windows):
        return None
    return resolved[len(prefix):].split(os.sep)


protected_component = core.protected_component


def is_device_name(name: str) -> bool:
    """A Windows device name (CON, NUL, COM1, ...), with any extension, stream or trailing dots and spaces."""
    stem = name.split(':', 1)[0].rstrip('. ').split('.', 1)[0].rstrip(' ').casefold()
    return stem in DEVICE_NAMES or (len(stem) == 4 and stem[:3] in ('com', 'lpt') and stem[3] in DEVICE_DIGITS)


def bad_character(text: str) -> bool:
    """A control, format or non-ASCII space character: Pi rewrites or refuses those."""
    for character in text:
        category = unicodedata.category(character)
        if category[0] == 'C' or (category[0] == 'Z' and character != ' '):
            return True
    return False


def check_drive_names(raw: str) -> None:
    """ntpath reads `x:` at the start of a later name as a drive (`src/x:stream` resolves outside): say so."""
    for name in os.path.splitdrive(strip_verbatim(raw))[1].replace('/', BACKSLASH).split(BACKSLASH):
        if DRIVE.match(name):
            raise Denied(f'{name!r}: a one-letter name before ":" reads as a drive on Windows; name the file plainly')


# -- the write fence (spec D6; owner decision Q4: write and edit only, bash and powershell never judged) ---------------
# sessions_ag.PROTECTED: every instruction file name
AG_PROTECTED = ('.claude/', 'AGENTS.md', 'AGENTS.override.md', 'CLAUDE.md', 'CLAUDE.local.md', '.agents/', '.codex/',
                '.git/', '.gemini/', '.pi/')
PI_PROTECTED = AG_PROTECTED  # sessions_outside.PI.protected: inside the row's tree
CLAUDE_CONFIG_ENV = 'CLAUDE_CONFIG_DIR'
WRITE_REFUSED = 'Sinter: not written'
WRITE_REASON_MAX = 1000


def write_deny_roots(env: Mapping[str, str], platform: str = sys.platform,
                     cwd: Path | None = None) -> tuple[Path, ...]:
    """Folders a bound Pi row never writes, even under its tree or scratch folder (spec D6): the Claude config folder
    (CLAUDE_CONFIG_DIR, else <home>/.claude), Pi's agent folder, {pi_state}. ValueError when one cannot be found: the
    caller then denies every write."""
    given = env.get(CLAUDE_CONFIG_ENV)
    claude = core._absolute(given, platform, cwd, CLAUDE_CONFIG_ENV) if given else core._home(env, platform) / '.claude'
    return claude, core.pi_agent_dir(env, platform, cwd), core.pi_state_dir(env, platform)


def judge_write(raw: object, cwd: str | os.PathLike[str], tree: str | os.PathLike[str],
                temp_root: str | os.PathLike[str], deny_roots: Iterable[str | os.PathLike[str]],
                deny_names: Iterable[str], *, platform: str = sys.platform) -> tuple[bool, str]:
    """(True, the resolved absolute path to write) or (False, reason) for a bound Pi row's `write`/`edit` of `raw`
    (relative: to `cwd`). Allowed only below `tree` or `temp_root` (its scratch folder); never at or below a deny
    root; inside the tree never a `deny_names` part at any depth. Judged on the resolved path (realpath of the deepest
    existing parent, junctions and symlinks followed, Windows trims and 8.3 names). Doubt or any error -> denied."""
    windows = platform == 'win32'
    try:
        return True, _allowed_write(raw, cwd, tree, temp_root, deny_roots, deny_names, windows,
                                    fold_case=windows or platform == 'darwin')
    except Denied as refusal:
        return False, f'{WRITE_REFUSED}: {refusal}'[:WRITE_REASON_MAX]
    except Exception as error:  # fail closed on anything
        return False, f'{WRITE_REFUSED}: the path could not be judged ({type(error).__name__}: {error})'[
            :WRITE_REASON_MAX]


def _allowed_write(raw: object, cwd: str | os.PathLike[str], tree: str | os.PathLike[str],
                   temp_root: str | os.PathLike[str], deny_roots: Iterable[str | os.PathLike[str]],
                   deny_names: Iterable[str], windows: bool, fold_case: bool) -> str:
    if not isinstance(raw, str) or not raw:
        raise Denied('write and edit need a path')
    _check_session_raw(raw, windows)
    places = {'session folder': os.fspath(cwd), 'tree': os.fspath(tree), 'scratch folder': os.fspath(temp_root)}
    for label, place in places.items():
        if not os.path.isabs(place):
            raise Denied(f'the {label} is not a full path: {place!r}')
    if not os.path.isdir(places['tree']):
        raise Denied(f'your tree is missing: {places["tree"]}')
    joined = os.path.join(places['session folder'], raw)
    tree_root, scratch = settle(places['tree'], windows), settle(places['scratch folder'], windows)
    if windows:  # before realpath: resolving a UNC path connects to its host with the user's credentials
        drive = fold(os.path.splitdrive(strip_verbatim(joined))[0], True)
        given = (places['tree'], places['scratch folder'])  # subst/mapped drive: realpath gives its target (M1)
        drives = {fold(os.path.splitdrive(strip_verbatim(root))[0], True) for root in (*given, tree_root, scratch)}
        if not drive or drive not in drives:
            raise Denied(f'{raw} is on another drive or share: write in {tree_root}')
        check_drive_names(raw)
        if leads_to_network(_trim_names(os.path.abspath(strip_verbatim(joined))), places['tree']):
            raise Denied(f'{raw} goes through a link to a network folder: write in {tree_root}')
    resolved = settle(joined, windows)
    for root in deny_roots:
        for form in {settle(os.path.abspath(root), windows), os.path.abspath(root)}:
            if _at_or_below(resolved, form, fold_case):
                raise Denied(f'{resolved} is in {form}, which a Pi session on the board never writes')
    folded, stems = core.protected_forms(deny_names)
    below = names_below(resolved, tree_root, windows)
    if below is None:
        below = names_below(resolved, scratch, windows)
        if below is None:
            raise Denied(f'{resolved} is outside your tree: write in {tree_root} (scratch files: {scratch})')
    elif any(protected_component(name, folded, stems) for name in below):
        raise Denied(f'protected path {resolved}: inside your tree never change {", ".join(sorted(deny_names))} '
                     '(each a whole path part, at any depth)')
    if not below:
        raise Denied(f'{resolved} is a folder, not a file')
    if windows and any(is_device_name(name) for name in below):
        raise Denied(f'{resolved} names a Windows device')
    if bad_character(resolved):
        raise Denied('the resolved path holds a control, format or non-ASCII space character')
    return resolved


def _at_or_below(resolved: str, root: str, fold_case: bool) -> bool:
    """`resolved` is `root` or below it. fold_case (Windows, macOS: volumes fold case by default; M2): casefold + NFC
    both sides; may merge names a case-sensitive volume keeps apart: more refusals only (fail closed)."""
    resolved, root = without_share(resolved), without_share(root)
    if fold_case:
        resolved, root = (unicodedata.normalize('NFC', text.casefold()) for text in (resolved, root))
    prefix = root if root.endswith(os.sep) else root + os.sep
    return resolved == root or resolved.startswith(prefix)


def _check_session_raw(raw: str, windows: bool) -> None:
    """Refuse the forms Pi's normalizePath would rewrite into another path (its @, ~, file: URL, /c/x, unicode
    spaces): what is judged is what Pi opens."""
    if raw[0] in ('@', '~'):
        raise Denied(f'path may not start with {raw[0]!r}: give the path in your tree')
    if raw[:5].casefold() == 'file:':
        raise Denied('path may not be a file: URL: give the path in your tree')
    if windows and raw[0] == '/' and raw[1:2] != '/':
        raise Denied('path may not start with a single / on Windows (Pi reads /c/x as C:/x): give the full path')
    if bad_character(raw):
        raise Denied('path holds a control, format or non-ASCII space character')
