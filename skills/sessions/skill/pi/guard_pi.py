"""Sinter guard for Pi workers (spec D5): judge one Pi file-tool call; deny, or allow with the exact path Pi must open.

Called by sinter-guard.ts on every tool call: `python -I guard_pi.py --clone C --brief B [--private F]`,
`{toolName, input}` JSON on stdin; prints `{"block": true, "reason": R}` or `{"block": false, "path": P}`. Standalone
stdlib: runs under the run's python from the guard config, imports nothing of sessions_*; the path resolver is
outside_hook_paths (Pi plan T7; it imports outside_hook_core), each found beside this folder or one above it
(`python -I` puts neither on sys.path).
Private run (j277 spec S6, `--private` = runs/<run>.private.json): roots = the run folder (read, write) + the real
private path (read-only, each call judged by outside_hook_privacy.level_of against the run's trust); the rest of the
private folder (sibling runs, the agent dir: P11) refused. Pi's own writes (agent dir) are no tool calls: never seen here.
Why rewrite, not only check (plan review C1): Pi's normalizePath (dist/utils/paths.js) expands `~`, maps
`file://` and `/c/x`, before 1.11 also strips `@` and turns unicode spaces into spaces; read, from 1.11 every tool but
write, tries look-alike names when a path is missing (dist/core/tools/path-utils.js). Those raw forms are refused; an
allowed path comes back resolved (real path, Windows trims, long names) and the shim writes it into `input.path`: Pi
opens exactly what was judged.
Fail closed: doubt -> deny; any exception -> block, reason starting UNAVAILABLE (the runner counts those, D2).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from outside_hook_privacy import StoreView, Trust

_HERE = os.path.dirname(os.path.abspath(__file__))
for _folder in (_HERE, os.path.dirname(_HERE)):  # Pi install: the core beside; repo and Claude install: one above pi/
    if _folder not in sys.path:
        sys.path.append(_folder)  # after the standard library: a planted json.py never wins
import outside_hook_paths as path_rules  # noqa: E402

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
DRIVE = re.compile('[A-Za-z]:')
BACKSLASH = chr(92)  # built, never typed in source
REASON_MAX = 300
FOLDING_PLATFORMS = ('win32', 'darwin')  # volumes that fold case (review C1)
JUDGED_STORES = ('absent', 'untrusted')  # no trusted store the gate ran under (S4); `unjudged` refused, as the gate
CLONE_HINT = 'use a path relative to the clone'
PRIVATE_HINT = 'use a full path or one relative to the run folder'


class PrivateRun(NamedTuple):
    """A private run's roots (spec S6): its run folder (read, write) and the private path (read-only, judged)."""
    run_folder: str
    source: str
    trust: Trust  # anything outside outside_hook_privacy.TRUSTS refused


Denied = path_rules.Denied  # a judged refusal; its text goes back to the worker
_bad_character = path_rules.bad_character
_check_drive_names = path_rules.check_drive_names
_settle = path_rules.settle
_strip_verbatim = path_rules.strip_verbatim
_fold = path_rules.fold


def judge(payload: dict, clone: str, brief: str, platform: str = sys.platform, private: PrivateRun | None = None,
          store: StoreView | None = None) -> tuple[str | None, str | None]:
    """(reason, None) to deny or (None, resolved_path) to allow one tool call inside `clone`; a private run (S6):
    inside its run folder or private path. `store` None -> the machine store, opened here (never from config)."""
    windows = platform == 'win32'
    try:
        if private is not None:
            return None, _private_path(payload, clone, brief, platform, private, store)
        return None, _allowed_path(payload, clone, brief, windows)
    except Denied as refusal:
        return f'{DENIED}: {refusal}'[:REASON_MAX], None


def _allowed_path(payload: Any, clone: str, brief: str, windows: bool) -> str:
    tool, tool_input = _shape(payload)
    _check_patterns(tool, tool_input)
    root = _settle(clone, windows)
    resolved = _resolved(tool, tool_input, root, (root,), windows, CLONE_HINT, absolute=False)
    if resolved is None:
        return _checked_text(root)
    names = _names_inside(resolved, root, windows)
    return _own_path(tool, resolved, names, brief, windows, 'the clone root is a folder, not a file')


def _private_path(payload: Any, clone: str, brief: str, platform: str, private: PrivateRun,
                  store: StoreView | None) -> str:
    """S6: the run folder (read, write; not `restricted` to its own worker); else the real private path, read-only,
    judged against the run's trust; the rest of the private folder (sibling runs, the agent dir: P11) refused. Folders
    compared case-folded on win32 and darwin and by identity (_under: review C1)."""
    windows, fold_case = platform == 'win32', platform in FOLDING_PLATFORMS
    tool, tool_input = _shape(payload)
    _check_patterns(tool, tool_input)
    privacy = _privacy()
    if private.trust not in privacy.TRUSTS:
        raise Denied("the run's trust is unknown")
    folder = _settle(private.run_folder, windows)
    if _under(_settle(clone, windows), folder, fold_case) != []:
        raise Denied('the working folder is not the run folder')
    source = _settle(private.source, windows)
    resolved = _resolved(tool, tool_input, folder, (folder, source), windows, PRIVATE_HINT, absolute=not windows)
    if resolved is None:
        return _checked_text(folder)
    names = _under(resolved, folder, fold_case)
    if names is not None:
        return _own_path(tool, resolved, names, brief, windows, 'the run folder is a folder, not a file', fold_case)
    private_folder = os.path.dirname(folder)  # <pi state>/private/: every run's folder and agent dir
    if _under(resolved, private_folder, fold_case) is not None:
        raise Denied("another private run's files are off limits")
    names = _under(resolved, source, fold_case)
    if names is None:
        raise Denied('path is outside the run folder and the private path')
    if tool in WRITE_TOOLS:
        raise Denied('the private path is read-only')
    if tool in SEARCH_TOOLS and _under(private_folder, resolved, fold_case) is not None:
        raise Denied('a search here would reach other private runs; name a folder inside the private path')
    for name in names:
        _check_name(name, windows)
    _check_level(privacy, resolved, private.trust, store, platform, tool in SEARCH_TOOLS)
    if tool in FILE_TOOLS and os.path.isdir(resolved):
        raise Denied('that is a folder, not a file')
    return _existing(tool, resolved)


def _under(path: str, root: str, fold_case: bool) -> list[str] | None:
    """Names of `path` below `root` ([] = root itself), None when outside: as text, case-folded on folding volumes,
    else by identity of an existing ancestor (another case or Unicode form of the same folder: review C1)."""
    names = path_rules.names_below(path, root, fold_case)
    if names is not None:
        return names
    root_id, head, tail = _identity(root), path, list[str]()
    while root_id is not None:
        if _identity(head) == root_id:
            return list(reversed(tail))
        parent, name = os.path.split(head)
        if not name or parent == head:
            break
        tail.append(name)
        head = parent
    return None


def _identity(path: str) -> tuple[int, int] | None:
    try:
        status = os.stat(path)
    except (OSError, ValueError):
        return None
    return (status.st_dev, status.st_ino) if status.st_ino else None


def _privacy() -> ModuleType:
    """outside_hook_privacy, found as the path rules are; loaded for a private run only (a clone run never needs it)."""
    import outside_hook_privacy
    return outside_hook_privacy


def _check_level(privacy: ModuleType, resolved: str, trust: str, store: StoreView | None, platform: str,
                 search: bool) -> None:
    """S6: the D22 level of the real path (under no mark: `restricted`, S3) needs a rule at or below the run's trust.
    A search (review I1, M1) walks its whole folder once: each file counts as its direct read would; a `.git` entry or
    an unlisted folder below refuses it. The refusal names no level or trust (block text holds no trust value)."""
    view = privacy.current_store(platform) if store is None else store
    if not view.trusted and view.reason not in JUDGED_STORES:
        raise Denied('the machine privacy store cannot be judged: no private read')
    try:
        level = privacy.level_of(Path(resolved), view, platform, strict=search) or 'restricted'
    except privacy.NotSearchable as refusal:
        raise Denied(f'no search here: {refusal}') from None
    ranks = {value: rank for rank, value in enumerate(privacy.TRUSTS)}
    if ranks[trust] < ranks.get(view.rule_for(level), len(ranks)):
        raise Denied("a mark above this run's trust covers this path")


def _check_patterns(tool: str, tool_input: dict) -> None:
    for key in PATH_PATTERN_KEYS.get(tool, ()):
        if key in tool_input:
            _check_pattern(key, tool_input[key])


def _resolved(tool: str, tool_input: dict, base: str, roots: tuple[str, ...], windows: bool, hint: str,
              absolute: bool) -> str | None:
    """The settled real path a call names, a relative one joined to `base` (Pi's cwd); None = a search without a
    path (Pi searches its cwd). `absolute`: a POSIX full path is allowed (private runs read outside their cwd)."""
    raw = tool_input.get('path')
    if raw is None or raw == '':
        if tool in FILE_TOOLS:
            raise Denied(f'{tool} needs a path')
        return None
    if not isinstance(raw, str):
        raise Denied('path must be text')
    _check_raw(raw, hint, absolute)
    joined = os.path.join(base, raw)
    _check_drive(joined, roots, windows)
    if windows:
        _check_drive_names(raw)
    return _settle(joined, windows)


def _own_path(tool: str, resolved: str, names: list[str], brief: str, windows: bool, root_refusal: str,
              fold_case: bool | None = None) -> str:
    """A path in the folder the worker writes (the clone, a private run's folder)."""
    fold = windows if fold_case is None else fold_case
    for name in names:
        _check_name(name, windows)
    if tool in FILE_TOOLS and not names:
        raise Denied(root_refusal)
    if tool in WRITE_TOOLS and _fold(resolved, fold) == _fold(_settle(brief, windows), fold):
        raise Denied('the brief is read-only')
    return _existing(tool, resolved)


def _existing(tool: str, resolved: str) -> str:
    if tool != 'write' and not os.path.exists(resolved):
        raise Denied('no such file or folder')  # else Pi tries look-alike names: read, from 1.11 the others too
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


def _check_raw(raw: str, hint: str = CLONE_HINT, absolute: bool = False) -> None:
    """Refuse the forms Pi's normalizePath would rewrite into another path; `absolute`: a single leading / allowed."""
    if raw[0] in ('@', '~'):
        raise Denied(f'path may not start with {raw[0]!r}; {hint}')
    if raw[:5].casefold() == 'file:':
        raise Denied(f'path may not be a file: URL; {hint}')
    if raw[0] == '/' and raw[1:2] != '/' and not absolute:
        raise Denied(f'path may not start with a single /; {hint}')
    if _bad_character(raw):
        raise Denied('path holds a control, format or non-ASCII space character')


def _checked_text(path: str) -> str:
    """The returned path too: Pi re-normalises it (unicode spaces), so it must hold nothing Pi rewrites."""
    if _bad_character(path):
        raise Denied('the resolved path holds a control, format or non-ASCII space character')
    return path


def _check_drive(joined: str, roots: tuple[str, ...], windows: bool) -> None:
    """A drive or share no root is on is outside by definition; refuse before realpath touches the network."""
    if not windows:
        return
    drive = _fold(os.path.splitdrive(_strip_verbatim(joined))[0], True)
    if all(drive != _fold(os.path.splitdrive(root)[0], True) for root in roots):
        raise Denied('path is on another drive or share')


def _names_inside(resolved: str, root: str, windows: bool) -> list[str]:
    """Names below the clone root ([] = the root itself); outside -> deny."""
    names = path_rules.names_below(resolved, root, windows)
    if names is None:
        raise Denied('path is outside the clone')
    return names


def _check_name(name: str, windows: bool) -> None:
    """No .git or .pi below the clone, by any alias; every platform (macOS folds case too)."""
    if path_rules.protected_component(name, HIDDEN_NAMES, HIDDEN_SHORT_STEMS):
        raise Denied(f'{name!r}: .git and .pi are off limits')
    if windows and path_rules.is_device_name(name):
        raise Denied(f'{name!r} is a Windows device name')


def _arguments(argv: list[str]) -> tuple[str, str, str | None]:
    private = None
    if len(argv) == 6 and argv[4] == '--private' and argv[5]:
        argv, private = argv[:4], argv[5]
    if len(argv) != 4 or argv[0] != '--clone' or argv[2] != '--brief' or not argv[1] or not argv[3]:
        raise ValueError('usage: guard_pi.py --clone CLONE --brief BRIEF [--private FILE]')
    return argv[1], argv[3], private


def load_private(file: str) -> PrivateRun:
    """runs/<run>.private.json (j277 T12) -> the run's roots and trust; unreadable, malformed, a relative path or an
    unknown trust raises (main blocks: fail closed)."""
    with open(file, 'rb') as stream:
        data = json.loads(stream.read().decode('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('the private config is not an object')
    folder, source, trust = data.get('runFolder'), data.get('source'), data.get('trust')
    if not (isinstance(folder, str) and isinstance(source, str) and os.path.isabs(folder) and os.path.isabs(source)):
        raise ValueError('the private config needs full runFolder and source paths')
    if trust not in _privacy().TRUSTS:
        raise ValueError("the private config's trust is unknown")
    return PrivateRun(folder, source, trust)


def main(stdin_text: str, argv: list[str]) -> int:
    """Print one decision line; any failure -> block with UNAVAILABLE (fail closed). Exit 0 whenever a line printed."""
    os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')  # Windows: cwd = the clone; its git.exe never runs
    try:
        clone, brief, private_file = _arguments(argv)
        private = load_private(private_file) if private_file is not None else None
        reason, path = judge(json.loads(stdin_text), clone, brief, private=private)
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
