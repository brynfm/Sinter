"""Sinter guard for Pi workers (spec D5): judge one Pi file-tool call; deny, or allow with the exact path Pi must open.

Called by sinter-guard.ts on every tool call: `python -I guard_pi.py --clone C --brief B`, `{toolName, input}` JSON on
stdin; prints `{"block": true, "reason": R}` or `{"block": false, "path": P}`. Standalone stdlib: runs under the run's
python from the guard config, imports nothing of sessions_*.
Why rewrite, not only check (plan review C1): Pi's normalizePath (dist/utils/paths.js) strips `@`, expands `~`, maps
`file://` and `/c/x`, turns unicode spaces into spaces; read tries look-alike names when a path is missing
(dist/core/tools/path-utils.js). Those raw forms are refused; an allowed path comes back resolved (real path, Windows
trims, long names) and the shim writes it into `input.path`: Pi opens exactly what was judged.
Fail closed: doubt -> deny; any exception -> block, reason starting UNAVAILABLE (the runner counts those, D2).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import string
import sys
import unicodedata
from typing import Any, Callable

TOOLS: dict[str, frozenset[str]] = {  # spec D5 key allowlist; any other key -> deny
    'read': frozenset({'path', 'offset', 'limit'}),
    'write': frozenset({'path', 'content'}),
    'edit': frozenset({'path', 'edits'}),
    'grep': frozenset({'pattern', 'path', 'glob', 'ignoreCase', 'literal', 'context', 'limit'}),
    'find': frozenset({'pattern', 'path', 'limit'}),
    'ls': frozenset({'path', 'limit'}),
}
UNAVAILABLE = 'Sinter guard unavailable'
DENIED = 'Sinter guard denied'
SEARCH_TOOLS = frozenset({'grep', 'find', 'ls'})  # no path = the clone root
FILE_TOOLS = frozenset({'read', 'write', 'edit'})
WRITE_TOOLS = frozenset({'write', 'edit'})
# Globs fd/rg match as paths (P0). grep `pattern` is a content regex passed after `--` (grep.js): not a path.
PATH_PATTERN_KEYS = {'find': ('pattern',), 'grep': ('glob',)}
HIDDEN_NAMES = frozenset({'.git', '.pi'})
BRACES = re.compile('[{]([^{}]*)[}]')  # innermost {a,b}: rg expands it, fnmatch does not
BRACE_FORMS_MAX = 64
HIDDEN_SHORT_STEMS = ('git~', 'pi~')  # 8.3 aliases: GIT~1, PI~1
DEVICE_NAMES = frozenset({'con', 'prn', 'aux', 'nul', 'conin$', 'conout$'})
DEVICE_DIGITS = '0123456789' + chr(0xB9) + chr(0xB2) + chr(0xB3)  # COM1, COM superscript one..three
DRIVE = re.compile('[A-Za-z]:')
BACKSLASH = chr(92)  # built, never typed in source
VERBATIM = BACKSLASH * 2 + '?' + BACKSLASH
VERBATIM_UNC = VERBATIM + 'UNC' + BACKSLASH
ASCII_FOLD = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
SETTLE_ROUNDS = 6
REASON_MAX = 300


class Denied(Exception):
    """A judged refusal; its text goes back to the worker."""


def judge(payload: dict, clone: str, brief: str, platform: str = sys.platform) -> tuple[str | None, str | None]:
    """(reason, None) to deny or (None, resolved_path) to allow one tool call inside `clone`."""
    windows = platform == 'win32'
    try:
        return None, _allowed_path(payload, clone, brief, windows)
    except Denied as refusal:
        return f'{DENIED}: {refusal}'[:REASON_MAX], None


def _allowed_path(payload: Any, clone: str, brief: str, windows: bool) -> str:
    tool, tool_input = _shape(payload)
    for key in PATH_PATTERN_KEYS.get(tool, ()):
        if key in tool_input:
            _check_pattern(key, tool_input[key])
    root = _settle(clone, windows)
    raw = tool_input.get('path')
    if raw is None or raw == '':
        if tool in FILE_TOOLS:
            raise Denied(f'{tool} needs a path')
        return _checked_text(root)
    if not isinstance(raw, str):
        raise Denied('path must be text')
    _check_raw(raw)
    joined = os.path.join(root, raw)
    _check_drive(joined, root, windows)
    if windows:
        _check_drive_names(raw)
    resolved = _settle(joined, windows)
    names = _names_inside(resolved, root, windows)
    for name in names:
        _check_name(name, windows)
    if tool in FILE_TOOLS and not names:
        raise Denied('the clone root is a folder, not a file')
    if tool in WRITE_TOOLS and _fold(resolved, windows) == _fold(_settle(brief, windows), windows):
        raise Denied('the brief is read-only')
    if tool == 'read' and not os.path.exists(resolved):
        raise Denied('no such file')  # else Pi's read would try look-alike names
    return _checked_text(resolved)


def _shape(payload: Any) -> tuple[str, dict]:
    if not isinstance(payload, dict):
        raise Denied('the call is not an object')
    tool = payload.get('toolName')
    if not isinstance(tool, str) or tool not in TOOLS:
        raise Denied(f'tool {tool!r} is not allowed')
    tool_input = payload.get('input')
    if not isinstance(tool_input, dict):
        raise Denied('the tool input is not an object')
    extra = sorted(str(key) for key in set(tool_input) - TOOLS[tool])
    if extra:
        raise Denied(f'{tool} takes no {", ".join(repr(key) for key in extra)}')
    if tool == 'grep' and not isinstance(tool_input.get('pattern'), str):
        raise Denied('grep pattern must be text')
    return tool, tool_input


def _check_pattern(key: str, value: Any) -> None:
    if not isinstance(value, str):
        raise Denied(f'{key} must be text')
    if _bad_character(value):
        raise Denied(f'{key} holds a control, format or non-ASCII space character')
    if '..' in value or DRIVE.search(value) or value[:1] in ('/', BACKSLASH):
        raise Denied(f'{key} must stay inside the search folder: no "..", drive or leading separator')
    if any(_may_name_hidden(form.lstrip('!')) for form in _brace_forms(value)):
        raise Denied(f'{key} could match .git or .pi: name files (e.g. "*.py") and give the folder as path')


def _may_name_hidden(glob: str) -> bool:
    """rg --glob overrides ignore rules and Pi passes --hidden: a glob that matches the .git or .pi folder makes rg
    search it. A folder is entered only when its own path matches, so a middle `**` never names one; a last `**`
    (`src/**`) or any other name that fnmatch-matches .git or .pi (casefold; rg's `[^` = fnmatch's `[!`) does."""
    names = [name for name in glob.replace(BACKSLASH, '/').split('/') if name]
    if names and names[-1] == '**':
        return True
    return any(fnmatch.fnmatchcase(hidden, name.casefold().replace('[^', '[!'))
               for name in names if name != '**' for hidden in HIDDEN_NAMES)


def _brace_forms(glob: str) -> list[str]:
    """Every alternative of rg's {a,b} groups, nested ones too."""
    pending, forms = [glob], []
    while pending:
        form = pending.pop()
        group = BRACES.search(form)
        if group is None:
            forms.append(form)
        else:
            pending.extend(form[:group.start()] + choice + form[group.end():] for choice in group.group(1).split(','))
        if len(pending) + len(forms) > BRACE_FORMS_MAX:
            raise Denied('glob has too many {a,b} alternatives')
    return forms


def _check_raw(raw: str) -> None:
    """Refuse the forms Pi's normalizePath would rewrite into another path."""
    if raw[0] in ('@', '~'):
        raise Denied(f'path may not start with {raw[0]!r}; use a path relative to the clone')
    if raw[:5].casefold() == 'file:':
        raise Denied('path may not be a file: URL; use a path relative to the clone')
    if raw[0] == '/' and raw[1:2] != '/':
        raise Denied('path may not start with a single /; use a path relative to the clone')
    if _bad_character(raw):
        raise Denied('path holds a control, format or non-ASCII space character')


def _bad_character(text: str) -> bool:
    for character in text:
        category = unicodedata.category(character)
        if category[0] == 'C' or (category[0] == 'Z' and character != ' '):
            return True
    return False


def _checked_text(path: str) -> str:
    """The returned path too: Pi re-normalises it (unicode spaces), so it must hold nothing Pi rewrites."""
    if _bad_character(path):
        raise Denied('the resolved path holds a control, format or non-ASCII space character')
    return path


def _check_drive(joined: str, root: str, windows: bool) -> None:
    """Another drive or a share is outside by definition; refuse before realpath touches the network."""
    if not windows:
        return
    drive = os.path.splitdrive(_strip_verbatim(joined))[0]
    if _fold(drive, True) != _fold(os.path.splitdrive(root)[0], True):
        raise Denied('path is on another drive or share')


def _check_drive_names(raw: str) -> None:
    """ntpath reads `x:` at the start of a later name as a drive (`src/x:stream` resolves outside): say so."""
    for name in os.path.splitdrive(_strip_verbatim(raw))[1].replace('/', BACKSLASH).split(BACKSLASH):
        if DRIVE.match(name):
            raise Denied(f'{name!r}: a one-letter name before ":" reads as a drive on Windows; name the file plainly')


def _settle(path: str, windows: bool) -> str:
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
        resolved = _long_name(_trim_names(_strip_verbatim(resolved)))
    return resolved


def _strip_verbatim(path: str) -> str:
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
    head, tail = path, []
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


def _fold(text: str, windows: bool) -> str:
    """ASCII-only case fold: realpath gives the clone part its on-disk case; full casefold could merge distinct names."""
    return text.translate(ASCII_FOLD) if windows else text


def _names_inside(resolved: str, root: str, windows: bool) -> list[str]:
    """Names below the clone root ([] = the root itself); outside -> deny."""
    if _fold(resolved, windows) == _fold(root, windows):
        return []
    prefix = root if root.endswith(os.sep) else root + os.sep
    if len(resolved) <= len(prefix) or _fold(resolved[:len(prefix)], windows) != _fold(prefix, windows):
        raise Denied('path is outside the clone')
    return resolved[len(prefix):].split(os.sep)


def _check_name(name: str, windows: bool) -> None:
    """No .git or .pi below the clone, by any alias; every platform (macOS folds case too)."""
    base = name.split(':', 1)[0].rstrip('. ')
    forms = {base.casefold(), base.lower(), base.upper().lower(),
             unicodedata.normalize('NFKC', base).casefold().rstrip('. ')}
    if forms & HIDDEN_NAMES or any(form.startswith(stem) and form[len(stem):].isdigit()
                                   for form in forms for stem in HIDDEN_SHORT_STEMS):
        raise Denied(f'{name!r}: .git and .pi are off limits')
    if windows and _is_device_name(base):
        raise Denied(f'{name!r} is a Windows device name')


def _is_device_name(name: str) -> bool:
    stem = name.split('.', 1)[0].rstrip(' ').casefold()
    return stem in DEVICE_NAMES or (len(stem) == 4 and stem[:3] in ('com', 'lpt') and stem[3] in DEVICE_DIGITS)


def _arguments(argv: list[str]) -> tuple[str, str]:
    if len(argv) != 4 or argv[0] != '--clone' or argv[2] != '--brief' or not argv[1] or not argv[3]:
        raise ValueError('usage: guard_pi.py --clone CLONE --brief BRIEF')
    return argv[1], argv[3]


def main(stdin_text: str, argv: list[str]) -> int:
    """Print one decision line; any failure -> block with UNAVAILABLE (fail closed). Exit 0 whenever a line printed."""
    try:
        clone, brief = _arguments(argv)
        reason, path = judge(json.loads(stdin_text), clone, brief)
        if reason is None and isinstance(path, str) and path:
            answer: dict[str, object] = {'block': False, 'path': path}
        else:
            answer = {'block': True, 'reason': reason or f'{UNAVAILABLE}: no decision'}
    except Exception as error:  # fail closed on anything
        answer = {'block': True, 'reason': f'{UNAVAILABLE}: {type(error).__name__}: {error}'[:REASON_MAX]}
    print(json.dumps(answer))  # ASCII-only: safe on any console code page
    return 0


def _stdin_text() -> str:
    try:
        return sys.stdin.buffer.read().decode('utf-8')
    except Exception:  # unreadable -> empty -> main blocks with UNAVAILABLE
        return ''


if __name__ == '__main__':
    sys.exit(main(_stdin_text(), sys.argv[1:]))
