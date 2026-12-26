"""Privacy levels (j277; spec D22 S1-S3, plan P1, P2, P8, P10, P14): a path's effective level from every mark covering
it, the machine store as a view, and the fields naming where a model call goes.

Stdlib plus outside_hook_paths (and the outside_hook_core it imports) only, never imports a sessions module (hooks
and the Pi side load it by itself).
Levels `own < personal < restricted`; trust `open < org < machine`; anything unknown counts the strictest."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
import unicodedata
import urllib.parse
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple, Protocol

import outside_hook_paths as path_rules

Level = Literal['own', 'personal', 'restricted']
LEVELS: tuple[Level, ...] = ('own', 'personal', 'restricted')
Trust = Literal['open', 'org', 'machine']
TRUSTS: tuple[Trust, ...] = ('open', 'org', 'machine')
StoreReason = Literal['absent', 'untrusted', 'unjudged']  # P1; `untrusted`: j325's honour check (outside_hook_store)
CONFIG = '.claude/privacy.json'
WHOLE_ROOT = '**'  # pattern of the one `restricted` mark an unreadable config stands for (P8)
FOLDERID_PROGRAM_DATA = '{62AB5D82-FDC1-4DC3-A9DD-070D1D495D97}'
JUNCTION = 0xA0000003  # stat.IO_REPARSE_TAG_MOUNT_POINT, which only Windows has
SKIPPED_FOLDER = '.git'  # the folder walk never enters it (nested projects only)
# j750 (j688 design G4 B): Codex and interactive Pi chats have no read check yet; the start line warns. A count and
# the config pointer only: a mark's pattern may itself hold a name.
ADVISORY_LINE = ('Sinter: private files here: {count} privacy mark{s} at personal or above (the `private` list in '
                 '.claude/privacy.json). This chat has no read check on them yet: do not open, print or search '
                 'inside the files they cover.')
ADVISORY_UNREADABLE = ('Sinter: this project\'s privacy config (.claude/privacy.json) cannot be read: treat every '
                       'file here as private. This chat has no read check on them yet.')

_LEVEL_BY_NAME: dict[str, Level] = {level: level for level in LEVELS}
_RANK = {level: rank for rank, level in enumerate(LEVELS)}


def level_rank(level: object) -> int:
    """`own` < `personal` < `restricted`; anything else (`Own`, `public`, missing) ranks `restricted`."""
    return LEVELS.index(level) if level in LEVELS else len(LEVELS) - 1


def trust_rank(trust: object) -> int:
    """`open` < `org` < `machine`; anything else ranks `open`."""
    return TRUSTS.index(trust) if trust in TRUSTS else 0


class ConfigUnreadable(Exception):
    """privacy.json present but not readable as a JSON object of the P8 shape: callers fail closed."""


class NotSearchable(Exception):
    """A strict walk (a Pi private-run search, j277 T15) met a `.git` entry or a folder it cannot list: refused."""


class ResolveRefused(Exception):
    """The model cannot be resolved from Pi's models.json (provider or model missing, malformed); the CLI wraps it."""


def level_value(raw: object) -> Level:
    """A stored level; a missing or unknown value (`Own`, `public`) = `restricted` (S1 m1, m2)."""
    return _LEVEL_BY_NAME.get(raw, 'restricted') if isinstance(raw, str) else 'restricted'


def _top(first: Level, second: Level) -> Level:
    return first if _RANK[first] >= _RANK[second] else second


def _higher(first: Level | None, second: Level | None) -> Level | None:
    if first is None or second is None:
        return first if second is None else second
    return _top(first, second)


# --- marks ------------------------------------------------------------------------------------------------------------

class Mark(NamedTuple):
    root: Path
    pattern: str  # root-relative gitignore pattern (P10)
    level: Level


def read_config(root: Path) -> dict[str, Any] | None:
    """`<root>/.claude/privacy.json` as a dict; None = absent; anything else unreadable raises ConfigUnreadable."""
    path = Path(root) / CONFIG
    try:
        data = json.loads(path.read_bytes().decode('utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise ConfigUnreadable(f'{path}: {type(error).__name__}') from error
    if not isinstance(data, dict):
        raise ConfigUnreadable(f'{path}: not a JSON object')
    return data


def marks_at(root: Path) -> list[Mark]:
    """The `private` entries of root's config as written (levels folded by level_value); raises ConfigUnreadable when
    the config or its `private` list cannot be read (a pattern unknown = what it covers unknown)."""
    config = read_config(root)
    if config is None:
        return []
    entries = config.get('private', [])
    if not isinstance(entries, list):
        raise ConfigUnreadable(f'{Path(root) / CONFIG}: `private` is not a list')
    marks = []
    for entry in entries:
        pattern = entry.get('path') if isinstance(entry, dict) else None
        if not isinstance(pattern, str):
            raise ConfigUnreadable(f'{Path(root) / CONFIG}: a `private` entry has no path')
        check_pattern(pattern)
        marks.append(Mark(Path(root), pattern, level_value(entry.get('level'))))
    return marks


def check_pattern(pattern: str) -> None:
    """Raise ConfigUnreadable for a pattern no `/`-relative path can match as meant (empty, `\\`, a `.`/`..` name:
    review M1; an empty middle name `a//b`: R1 N1) or one that cannot compile as written or case-folded (review I1)."""
    names = pattern.strip('/').split('/')
    if not pattern.strip('/') or '\\' in pattern or any(name in ('', '.', '..') for name in names):
        raise ConfigUnreadable(f'mark pattern {pattern!r}: empty, a backslash, an empty name or a `.`/`..` name')
    try:
        for form in (one_form(pattern, False), one_form(pattern, True)):
            _pattern_regex(form)
    except re.error as error:
        raise ConfigUnreadable(f'mark pattern {pattern!r} does not compile') from error


def one_form(text: str, fold: bool) -> str:
    """A name or pattern as compared: an accented letter is one character, however it was written (macOS opens the
    same file by both); `fold` = case too."""
    if text.isascii():
        return text.casefold() if fold else text
    apart = unicodedata.normalize('NFD', text)
    return unicodedata.normalize('NFC', apart.casefold() if fold else apart)


def matches(pattern: str, relative: str, windows: bool) -> bool:
    """P10: does the root-relative gitignore `pattern` cover `relative` (`/`-separated)? A match on a folder covers
    everything below it, as gitignore does (review M2 ruling); `windows` = fold case (win32 and darwin volumes).
    Whole names only: `temp/` never covers `templates/` (j277 T5 review I1: fullmatch, the regex ends `(?:/.*)?`)."""
    as_written = (pattern.casefold(), relative.casefold()) if windows else (pattern, relative)
    in_one_form = one_form(pattern, windows), one_form(relative, windows)
    # As written too: `caf??` counts an accent that stands apart, as git does.
    return bool(relative) and any(_pattern_regex(pattern).fullmatch(name.strip('/')) is not None
                                  for pattern, name in dict.fromkeys((in_one_form, as_written)))


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.startswith('/') or '/' in pattern.rstrip('/')
    segments = pattern.strip('/').split('/')
    body = ''
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        if segment == '**':
            body += '[^/]+(?:/[^/]+)*' if last else '(?:[^/]+/)*'
        else:
            body += _segment_regex(segment) + ('' if last else '/')
    if not anchored:
        body = '(?:[^/]+/)*' + body
    return re.compile(body + '(?:/.*)?', re.DOTALL)


def _segment_regex(segment: str) -> str:
    """`*` and `?` within one name, `[...]` classes (`!` negates); the rest literal."""
    out, index = '', 0
    while index < len(segment):
        char = segment[index]
        if char == '*':
            out += '[^/]*'
        elif char == '?':
            out += '[^/]'
        elif char == '[' and ']' in segment[index + 2:]:
            close = segment.index(']', index + 2)
            inner = segment[index + 1:close]
            negate = inner[:1] in ('!', '^')
            inner = inner[1:] if negate else inner
            out += '[' + ('^/' if negate else '') + _class_body(inner) + ']'
            index = close
        else:
            out += re.escape(char)
        index += 1
    return out


def _class_body(inner: str) -> str:
    """Review M5: `\\ [ & ~ |` and a doubled `-` escaped, so `re` never reads a nested set or set operation (a
    FutureWarning on a hook's stderr); a single `-` keeps its range meaning."""
    out = ''
    for index, char in enumerate(inner):
        doubled_dash = char == '-' and index > 0 and inner[index - 1] == '-'
        out += '\\' + char if char in '\\[&~|' or doubled_dash else char
    return out


# --- the machine store ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Floor:
    """Levels the store pins for one project root, by mark pattern (spec S1 floors, S2 confirmation)."""
    marks: Mapping[str, Level]


def advisory_line(root: Path, platform: str = sys.platform) -> str | None:
    """j750: the start line for a chat with no read check: root's own config entries at `personal` or above,
    counted (case folded on Windows and macOS); None when there are none; unreadable -> the strict line. Reads one file, runs
    nothing: the machine store's floors (git, sudo probes) and nested repos' configs are left out (advisory only)."""
    try:
        patterns = [mark.pattern for mark in marks_at(root) if level_rank(mark.level) >= level_rank('personal')]
    except (ConfigUnreadable, RecursionError):  # RecursionError: JSON nested past the parser's depth
        return ADVISORY_UNREADABLE
    marked = {one_form(pattern, platform in ('win32', 'darwin')) for pattern in patterns}
    if not marked:
        return None
    return ADVISORY_LINE.format(count=len(marked), s='' if len(marked) == 1 else 's')


class DestinationFields(NamedTuple):
    """Where a model call goes; the identity check reads these, never the recorded entry alone (spec D23)."""
    harness: str
    provider: str
    base_url: str
    api: str
    headers: tuple[tuple[str, str], ...]  # routing headers only, never a credential (P14)
    account: str | None = None
    proxy: tuple[tuple[str, str], ...] = ()  # (scheme, proxy URL): `()` on every side until a session proxy source (R7)
    start: tuple[str, ...] = ()  # the local record's on-demand start argv (j272)
    keyless: bool = False  # the local record says the server takes no key (j299 adoption)
    billing: str = 'key'


def valid_billing(value: object) -> bool:
    return type(value) is str and value in ('key', 'plan')


class StoreView(Protocol):
    trusted: bool
    reason: StoreReason | None  # None iff trusted

    def trust_for_fields(self, fields: DestinationFields) -> Trust: ...

    def trust_for_identity(self, identity: str) -> Trust: ...  # j325 R23: a recipient's identity_of hex

    def rule_for(self, level: Level) -> Trust: ...

    def floor_for_root(self, root: Path) -> Floor | None: ...


class NoTrustedStore:
    """No store to trust: every destination `open`, every level needs `machine`, no floors (S2: marks restricted)."""

    def __init__(self, reason: StoreReason) -> None:
        self.trusted = False
        self.reason: StoreReason | None = reason

    def trust_for_fields(self, fields: DestinationFields) -> Trust:
        return 'open'

    def trust_for_identity(self, identity: str) -> Trust:
        return 'open'

    def rule_for(self, level: Level) -> Trust:
        return 'machine'

    def floor_for_root(self, root: Path) -> Floor | None:
        return None


def _known_folder(folder_id: str) -> Path:
    """Windows known-folder API (SHGetKnownFolderPath): never an env variable (spec S7)."""
    import ctypes
    import uuid
    windll: Any = getattr(ctypes, 'windll')
    folder = ctypes.create_string_buffer(uuid.UUID(folder_id).bytes_le, 16)
    found = ctypes.c_wchar_p()
    try:  # the text is freed whether or not the call succeeds
        result = windll.shell32.SHGetKnownFolderPath(folder, 0, None, ctypes.byref(found))
        if result != 0 or not found.value:
            raise OSError(f'known folder {folder_id}: result {result}')
        return Path(found.value)
    finally:
        windll.ole32.CoTaskMemFree(found)


KNOWN_FOLDER: Callable[[str], Path] = _known_folder


def store_root(platform: str) -> Path:
    """The machine store folder, fixed per OS or from the OS (spec S7); never from env or settings."""
    if platform == 'win32':
        return KNOWN_FOLDER(FOLDERID_PROGRAM_DATA) / 'sinter'
    if platform == 'darwin':
        return Path('/Library/Application Support/sinter')
    return Path('/etc/sinter')


STORE_ROOT_OF: Callable[[str], Path] = store_root  # seam: tests point it at a temp folder


def open_store_view(root: Path, platform: str = sys.platform) -> StoreView:
    """P1: folder not there -> `absent` (S4); there (or a stat error) -> j325's honour check: trusted -> the store,
    else `untrusted` (S4). outside_hook_store imports this module, so it loads here, lazily."""
    if not is_present(root):
        return NoTrustedStore('absent')
    import outside_hook_store
    state, _why = outside_hook_store.store_state(root, platform)
    if state == 'trusted':
        return outside_hook_store.open_store(root, platform)
    return NoTrustedStore(state)


def is_present(path: str | Path) -> bool:
    """Only a clean not-found is absent; any other stat error = present, never the looser answer (review M3)."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        pass
    return True


def current_store(platform: str = sys.platform) -> StoreView:
    try:
        root = STORE_ROOT_OF(platform)
    except Exception:  # noqa: BLE001 - P1: any known-folder failure is `unjudged` (fails closed)
        return NoTrustedStore('unjudged')
    return open_store_view(root, platform)


# --- a path's level ---------------------------------------------------------------------------------------------------

WALK_CEILING: Path | None = None  # tests only: the upward walk reads no folder above this one (None = drive root)


class _Scope(NamedTuple):
    """Marks of one root, as seen from the judged folder: entry `e` (relative to it) is `prefix + e[len(strip):]`."""
    prefix: str
    strip: str
    marks: list[Mark]
    project: bool  # the root holds a config (or a store floor): content under it is judged by its marks


class _Walk(NamedTuple):
    store: StoreView
    windows: bool  # settle, `.git` skipping
    fold: bool  # case-insensitive volumes (win32, darwin default): matching and floor patterns
    seen: set[str]
    strict: bool = False  # a search (j277 T15): every file as its direct read, `.git` raises; reads to the end


def level_of(path: Path, store: StoreView, platform: str = sys.platform, strict: bool = False) -> Level | None:
    """S1: highest mark covering the path, judged on the lexical absolute path and the settled real path (P2); a
    folder also takes every mark below it. None = under no mark (S3 mapping is the caller's). `strict` (a search over
    the path, j277 T15 review I1, M1): a file under no covering mark counts `restricted`, as its direct read; a `.git`
    entry or an unlisted folder anywhere below raises NotSearchable. Same walk, read to the end."""
    walk = _Walk(store, platform == 'win32', platform in ('win32', 'darwin'), set(), strict)
    lexical = os.path.abspath(path)
    try:
        real = path_rules.settle(lexical, walk.windows)
    except path_rules.Denied:
        return 'restricted'
    found: Level | None = None
    for candidate in dict.fromkeys((lexical, real)):
        found = _higher(found, _judge(candidate, walk))
        if found == 'restricted' and not strict:
            break
    return found


def _judge(path: str, walk: _Walk) -> Level | None:
    key = os.path.normcase(path).casefold() if walk.fold else path
    if key in walk.seen:
        return None
    walk.seen.add(key)
    scopes = list(_scopes_above(path, walk))
    found: Level | None = None
    for scope in scopes:
        found = _higher(found, _scope_level(scope, '', walk.fold))
    if (found != 'restricted' or walk.strict) and os.path.isdir(path):
        found = _higher(found, _below(path, scopes, walk, found is not None))
    return found


def _scopes_above(path: str, walk: _Walk) -> Iterator[_Scope]:
    """Every root strictly above `path` up to the drive (or WALK_CEILING), its marks with `path`'s relative prefix."""
    parts = Path(path).parts
    ceiling = None if WALK_CEILING is None else os.path.normcase(os.path.abspath(WALK_CEILING))
    for depth in range(len(parts) - 1, 0, -1):
        root = Path(*parts[:depth])
        if ceiling is not None and not _at_or_below(os.path.normcase(str(root)), ceiling):
            return
        yield _Scope('/'.join(parts[depth:]), '', *_root_marks(root, walk))


def _at_or_below(path: str, ceiling: str) -> bool:
    try:
        return os.path.commonpath([path, ceiling]) == ceiling
    except ValueError:  # another drive
        return False


def _root_marks(root: Path, walk: _Walk) -> tuple[list[Mark], bool]:
    """S2: with a trusted store a mark counts max(json, floor) when the floor holds it, else `restricted`; floor-only
    entries count; no trusted store -> every mark `restricted`. Unreadable config or floor pattern = the whole root
    restricted (P8). Second value: the root is a project (config present, or a floor pinned to it)."""
    present = is_present(os.path.join(root, CONFIG))
    floor = walk.store.floor_for_root(root) if walk.store.trusted else None
    whole = [Mark(root, WHOLE_ROOT, 'restricted')]
    try:
        written = marks_at(root) if present else []
        for pattern in (floor.marks if floor is not None else {}):
            check_pattern(pattern)
    except ConfigUnreadable:
        return whole, True
    project = present or floor is not None
    if floor is None:
        return [mark._replace(level='restricted') for mark in written], project
    pinned = {one_form(pattern, walk.fold): level_value(level) for pattern, level in floor.marks.items()}
    marks = []
    for mark in written:
        held = pinned.get(one_form(mark.pattern, walk.fold))
        marks.append(mark._replace(level=_top(mark.level, held) if held is not None else 'restricted'))
    written_patterns = {one_form(mark.pattern, walk.fold) for mark in written}
    marks += [Mark(root, pattern, level_value(level)) for pattern, level in floor.marks.items()
              if one_form(pattern, walk.fold) not in written_patterns]
    return marks, project


def _scope_level(scope: _Scope, entry: str, fold: bool) -> Level | None:
    """Highest mark of `scope` covering `entry` (relative to the judged folder; '' = the folder itself)."""
    relative = scope.prefix + ('/' if scope.prefix and entry else '') + entry[len(scope.strip):]
    found: Level | None = None
    for mark in scope.marks:
        if matches(mark.pattern, relative, fold):
            found = _higher(found, mark.level)
    return found


def _below(folder: str, scopes: list[_Scope], walk: _Walk, covered: bool = False) -> Level | None:
    """Marks below a folder: every entry against the roots above and every nested config under it (walk skips
    `.git`); a link or junction is judged at its real target. A folder that cannot be listed counts restricted.
    Review I3: content under no project (no config at or above it) counts restricted (S3); folders only contain.
    Strict (`covered`: a mark covers the folder): see level_of."""
    found: Level | None = None
    pending = [(folder, '', scopes, any(scope.project for scope in scopes), covered)]
    while pending:
        directory, relative, outer, owned, covered = pending.pop()
        inner = list(outer)
        if is_present(os.path.join(directory, CONFIG)):
            nested, _ = _root_marks(Path(directory), walk)
            inner.append(_Scope('', relative + '/' if relative else '', nested, True))
            owned = True
        try:
            entries = list(os.scandir(directory))
        except OSError:
            if walk.strict:
                raise NotSearchable('a folder below cannot be listed') from None
            return 'restricted'
        for entry in entries:
            if (entry.name.casefold() if walk.windows or walk.strict else entry.name) == SKIPPED_FOLDER:
                if walk.strict:
                    raise NotSearchable('a .git entry lies below')
                continue
            name = relative + '/' + entry.name if relative else entry.name
            marked: Level | None = None
            for scope in inner:
                marked = _higher(marked, _scope_level(scope, name, walk.fold))
            found = _higher(found, marked)
            if _is_link(entry):
                found = _higher(found, _linked_level(entry, owned, walk))
            elif entry.is_dir(follow_symlinks=False):
                pending.append((entry.path, name, inner, owned, covered or marked is not None))
            elif not owned or (walk.strict and not covered and marked is None):
                found = 'restricted'
            if found == 'restricted' and not walk.strict:
                return found
    return found


def _linked_level(entry: os.DirEntry[str], owned: bool, walk: _Walk) -> Level | None:
    """A link below a judged folder: its real target's level; strict: under no mark `restricted` (its direct read)."""
    if not owned:
        return 'restricted'
    try:
        level = _judge(path_rules.settle(entry.path, walk.windows), walk)
    except path_rules.Denied:
        return 'restricted'
    return level or 'restricted' if walk.strict else level


def _is_link(entry: os.DirEntry[str]) -> bool:
    if entry.is_symlink():
        return True
    # Not is_junction: Python 3.12. Windows holds the tag from the listing, so this asks the disk nothing.
    return os.name == 'nt' and getattr(entry.stat(follow_symlinks=False), 'st_reparse_tag', 0) == JUNCTION


# --- where a model call goes ------------------------------------------------------------------------------------------

# P14 positive list, case-folded; a credential never counts. A name joins only with a cited source that it picks the
# upstream target, org, project or region. OpenAI API reference, Authentication (platform.openai.com/docs/api-reference/
# authentication): `OpenAI-Organization` and `OpenAI-Project` pick the organization and project a request runs under.
ROUTING_HEADERS: frozenset[str] = frozenset({'openai-organization', 'openai-project'})
CREDENTIAL_HEADERS = frozenset({'authorization', 'proxy-authorization', 'x-api-key', 'api-key', 'cookie'})
CREDENTIAL_PARTS = ('key', 'token', 'secret', 'auth', 'pass', 'pwd', 'session', 'sig', 'cred', 'bearer')
DEFAULT_PORTS = {'http': 80, 'https': 443}
REDACTED = '<redacted>'
# `Name: value`: an RFC 9110 token, then a colon; `host:port` (1 to 5 digits, nothing else) is none (T5 round 2)
# unless Name is an exact CREDENTIAL_HEADERS name (`Authorization:123`)
HEADER_FORM = re.compile(r"([!#$%&'*+.^_`|~0-9A-Za-z-]+)\s*:((?![0-9]{1,5}\Z))?")
USER_INFO = re.compile(r'([A-Za-z][A-Za-z0-9+.-]*://)[^/?#\s]*@')  # to the authority's last `@`, as urlsplit reads it
BARE_USER_INFO = re.compile(r'\A[^\s/@:]+:[^\s/@]*@(?=[^\s/@])')  # scheme-less `user:pw@host`: user info dropped
MODEL_FILE_KEYS = ('baseUrl', 'api', 'headers')  # model-level keys lifted to the provider in the per-run file


def is_credential_header(name: str) -> bool:
    """j325 R7 names and name parts, case-folded."""
    folded = name.strip().casefold()
    return folded in CREDENTIAL_HEADERS or any(part in folded for part in CREDENTIAL_PARTS)


def canonical_url(url: str) -> str:
    """Scheme and host lower-cased, port explicit, no user info, query or fragment (a `?key=` never reaches identity,
    trust.json or the console: M10), no trailing `/`: one form per destination. A port or host urllib cannot read
    (models.json is user-writable) raises ResolveRefused naming the part, never the URL or urllib's text (N10)."""
    text = url.strip()
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        raise ResolveRefused("the base URL's host cannot be read") from None
    try:
        explicit_port = parts.port
    except ValueError:
        raise ResolveRefused("the base URL's port is not a number from 0 to 65535") from None
    if not parts.netloc:
        return re.split(r'[?#]', text, maxsplit=1)[0].rstrip('/')
    scheme = parts.scheme.lower()
    host = parts.hostname or ''
    if ':' in host:
        host = f'[{host}]'
    port = explicit_port if explicit_port is not None else DEFAULT_PORTS.get(scheme)
    netloc = host + (f':{port}' if port is not None else '')
    return f'{scheme}://{netloc}{parts.path.rstrip("/")}'


def redacted_argv(argv: tuple[str, ...]) -> list[str]:
    """j325 T3 M4: the value of a credential-named argument (`--flag value`, `--flag=value`, `NAME=value`; names by
    is_credential_header) -> REDACTED, so trust.json (world-readable) holds no key; a hidden http(s) URL keeps its
    canonical form, so another upstream re-keys (T5 M1; a key in its path would show). A header-shaped argument or
    `=` value naming a credential header (`Authorization: Bearer x`) keeps the name only (T5 M2). Every URL in any
    argument loses its user info; host, port and path stay (T5 round 2). A flag next redacts nothing. A short flag
    (`-k SECRET`) cannot be redacted by name: its letter names no credential."""
    shown: list[str] = []
    hide_next = False
    for argument in argv:
        name, equals, value = argument.partition('=')
        header = _credential_header(argument)  # before the `=` split: `Bearer x==` holds one
        if hide_next and not argument.startswith('-'):
            shown.append(_hidden(argument))
        elif header is not None:
            shown.append(header)
        elif equals and is_credential_header(name.lstrip('-')):
            shown.append(f'{name}={_hidden(value)}')
        elif equals and (inner := _credential_header(value)) is not None:
            shown.append(f'{name}={inner}')
        else:
            shown.append(argument)
        hide_next = argument.startswith('-') and not equals and is_credential_header(argument.lstrip('-'))
    return [BARE_USER_INFO.sub('', USER_INFO.sub(r'\1', text)) for text in shown]


def _credential_header(argument: str) -> str | None:
    """`Name: <redacted>` when `argument` is shaped `Name: value` and Name is a credential header, else None."""
    shaped = HEADER_FORM.match(argument)
    if shaped is None or not is_credential_header(shaped.group(1)):
        return None
    if shaped.group(2) is None and shaped.group(1).strip().casefold() not in CREDENTIAL_HEADERS:
        return None  # host:port shaped, a name only partly credential-like (`auth.example.com:443`)
    return f'{shaped.group(1)}: {REDACTED}'


def _hidden(value: str) -> str:
    """A hidden value: an http(s) URL with a host -> canonical_url (user info, query, fragment dropped), else
    REDACTED (an unreadable port included)."""
    try:
        parts = urllib.parse.urlsplit(value.strip())
        if parts.scheme.lower() in ('http', 'https') and parts.hostname:
            return canonical_url(value)
    except (ValueError, ResolveRefused):
        pass
    return REDACTED


def identity_json(fields: DestinationFields) -> str:
    """Canonical JSON of every field that decides where bytes go (j325 R7): URLs in canonical form, routing headers
    only (filtered again: fields may come from anywhere), start argv redacted, never a credential, model id or alias."""
    routing = {name.casefold() for name in ROUTING_HEADERS}
    headers = sorted([name.casefold(), str(value)] for name, value in fields.headers
                     if name.casefold() in routing and not is_credential_header(name))
    proxy = sorted([scheme.casefold(), canonical_url(address)] for scheme, address in fields.proxy)
    payload = {'harness': fields.harness, 'provider': fields.provider, 'baseUrl': canonical_url(fields.base_url),
               'api': fields.api, 'headers': headers, 'proxy': proxy, 'start': redacted_argv(fields.start),
               'keyless': bool(fields.keyless), 'account': fields.account}
    # D7: keep the exact historical digest for keys. A plan needs its own confirmation.
    if not valid_billing(fields.billing):
        raise ResolveRefused('unsupported billing')
    if fields.billing == 'plan':
        payload['billing'] = fields.billing
    return json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def identity_of(fields: DestinationFields) -> str:
    """sha256 hex of identity_json: the trust.json key of a destination."""
    return hashlib.sha256(identity_json(fields).encode('utf-8')).hexdigest()


def resolve_fields(provider: str, model_id: str,
                   pi_models: Mapping[str, Any]) -> tuple[DestinationFields, dict[str, Any]]:
    """Fields of `provider`/`model_id` from Pi's models.json content (the model entry overrides the provider's
    baseUrl, api and headers, as Pi 1.7.0 does) and the per-run model file: one provider holding only that model."""
    providers = pi_models.get('providers') if isinstance(pi_models, Mapping) else None
    entry = providers.get(provider) if isinstance(providers, Mapping) else None
    if not isinstance(entry, Mapping):
        raise ResolveRefused(f'provider {provider!r} is not in Pi\'s models.json')
    models = entry.get('models')
    model = next((item for item in models if isinstance(item, Mapping) and item.get('id') == model_id), None) \
        if isinstance(models, list) else None
    if model is None:
        raise ResolveRefused(f'model {model_id!r} is not under provider {provider!r} in Pi\'s models.json')
    base_url = model.get('baseUrl', entry.get('baseUrl', ''))
    api = model.get('api', entry.get('api', ''))
    headers = _merged_headers(entry.get('headers'), model.get('headers'))
    if not isinstance(base_url, str) or not isinstance(api, str):
        raise ResolveRefused(f'model {model_id!r}: baseUrl and api must be text')
    routing = {name.casefold() for name in ROUTING_HEADERS}
    kept = sorted((name.casefold(), str(value)) for name, value in headers.items()
                  if name.casefold() in routing and not is_credential_header(name))
    fields = DestinationFields('pi', provider, base_url, api, tuple(kept))
    resolved = {key: copy.deepcopy(value) for key, value in entry.items() if key not in ('models', *MODEL_FILE_KEYS)}
    for key, value in (('baseUrl', base_url), ('api', api)):
        if key in entry or key in model:
            resolved[key] = value
    if 'headers' in entry or 'headers' in model:
        resolved['headers'] = headers
    resolved['models'] = [{key: copy.deepcopy(value) for key, value in model.items() if key not in MODEL_FILE_KEYS}]
    return fields, {'providers': {provider: resolved}}


def _merged_headers(provider_headers: object, model_headers: object) -> dict[str, Any]:
    """Provider headers verbatim; a model header replaces any provider one of the same name (case-folded)."""
    merged: dict[str, Any] = {}
    for layer in (provider_headers, model_headers):
        if layer is None:
            continue
        if not isinstance(layer, Mapping):
            raise ResolveRefused('headers must be an object')
        for name, value in layer.items():
            for existing in [key for key in merged if key.casefold() == str(name).casefold()]:
                del merged[existing]
            merged[str(name)] = copy.deepcopy(value)
    return merged
