"""One name and secret scanner (j277; spec D3, D4, D5, D11, D20; plan P15, P16): the commit hooks, the Pi gate,
landing and publish all call it. Name lists (user, project, compat) -> one Matcher; byte readings (privacy_readings);
run-time terms; findings that never hold a matched name, term or key (masked path, line, kind, `U3`/`P3`).

D4 order: NFKC + invisible marks dropped -> token edges (string edge, non-letter, camel hump seen before casefold)
-> casefold. `name` token any case; `~name` substring any case; `!name` token exact case; an entry with spaces matches
its words joined by any run of space/`_`/`-`/`.` or by none; a `-phrase` line is an allowed phrase.

Stdlib plus its siblings outside_hook_privacy (read_config) and privacy_readings, never a sessions module: hooks run
it by path and sinterlib loads it from this folder."""
from __future__ import annotations

import functools
import os
import re
import socket
import subprocess
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from outside_hook_privacy import CONFIG, ConfigUnreadable, matches, read_config
from privacy_readings import line_readings, readings

__all__ = ['line_readings', 'readings']  # re-exported: callers import this module alone

USER_LIST = 'private-names.txt'  # D3: the user's own names, under lists_dir
PROJECT_LISTS = 'private-names'  # D3: <id>.txt per project, under lists_dir
COMPAT_LIST = 'private-names.local.txt'  # D3 compat: at a project root (pack.PRIVATE_NAMES), gitignored
LISTS_FOLDER = 'sinter'
PROJECT_ID = re.compile(r'[0-9a-f]{32}')  # P8: privacy.json `id`; names the project list file
KEYS = [
    ('AWS access key', re.compile(r'AKIA[0-9A-Z]{16}')),
    ('GitHub token', re.compile(r'ghp_[A-Za-z0-9]{36}')),
    ('GitHub fine-grained token', re.compile(r'github_pat_[A-Za-z0-9_]{22,}')),
    ('Anthropic key', re.compile(r'sk-ant-[A-Za-z0-9_-]{20,}')),
    ('Slack token', re.compile(r'xox[bpas]-[A-Za-z0-9-]{10,}')),
    ('private key', re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY( BLOCK)?-----')),  # RSA, EC, DSA, ENCRYPTED, PGP
    ('GitLab token', re.compile(r'glpat-[A-Za-z0-9_-]{20,}')),
    ('GitHub OAuth or app token', re.compile(r'gh[ousr]_[A-Za-z0-9]{36,}')),  # OAuth, user, server, refresh
    ('Google API key', re.compile(r'AIza[0-9A-Za-z_-]{35}')),
    ('Stripe live key', re.compile(r'[sr]k_live_[0-9A-Za-z]{24,}')),  # sk_test_ is a test key: not a secret
    ('OpenAI key', re.compile(r'sk-proj-[A-Za-z0-9_-]{20,}')),
    ('npm token', re.compile(r'npm_[A-Za-z0-9]{36}')),
    ('PyPI token', re.compile(r'pypi-AgE[A-Za-z0-9_-]{50,}')),  # a macaroon: base64 always starts AgE
]
# D11 secret files by name (`.env` not `.example`), matched on the file name, any case.
SECRET_FILES = ('.env', '.env.*', '*.pem', '*.key', '*.p12', '*.pfx', 'id_rsa*', 'id_ed25519*', '*credentials*.json',
                '.git-credentials', '.npmrc', '.pypirc')
SECRET_FILE_EXCEPTIONS = ('.env.example',)
GENERIC_TERMS = frozenset({'root', 'user', 'admin', 'administrator', 'localhost', 'runner'})  # leak nothing
# Mail hosts anyone uses, and reserved names (RFC 2606): their domain says nothing about the owner.
PUBLIC_MAIL_HOSTS = frozenset({'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com',
                               'yahoo.com', 'icloud.com', 'me.com', 'mac.com', 'aol.com', 'proton.me',
                               'protonmail.com', 'pm.me', 'gmx.com', 'gmx.net', 'gmx.de', 'web.de', 'mail.com',
                               'yandex.com', 'yandex.ru', 'zoho.com', 'fastmail.com', 'hey.com',
                               'users.noreply.github.com', 'example.com', 'example.net', 'example.org'})
RESERVED_SUFFIXES = ('.invalid', '.example', '.test', '.localhost')
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
SEPARATORS = r'[ \t_.\-]*'  # between the words of a spaced entry: any run of them, or none
MASK = '***'
VARIATION_SELECTORS = (*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0), 0x034F, 0x180B, 0x180C, 0x180D)
TOKEN, SUBSTRING, EXACT = 'token', 'substring', 'exact'
_SCHEME = re.compile(r'[a-z][a-z0-9+.-]*://')
_SCP = re.compile(r'(?:[^/@:]+@)?([^/:]{2,}):')  # git@host:path; one letter before `:` is a Windows drive


class ScanFailed(Exception):
    """git could not be read: callers refuse (fail closed)."""


class ListsProblem(Exception):
    def __init__(self, path: Path, fix: str) -> None:
        super().__init__(f'{path}: {fix}')
        self.path = path
        self.fix = fix


class ListsMissing(ListsProblem):
    """Mode on (D3): user list absent or empty, or the project list absent."""


class ListsUnreadable(ListsProblem):
    """Present but not readable as UTF-8 text (a folder at the path, an OSError, bad bytes): refused in any mode (P15)."""


@dataclass(frozen=True)
class Entry:
    text: str  # as the list line holds it, prefix included (`~zeph`)
    list_id: str  # 'U' user, 'P' project, 'C' compat (and matcher_of)
    line: int


@dataclass(frozen=True)
class Lists:
    user: list[Entry]
    project: list[Entry]
    compat: list[Entry]
    allowed_phrases: list[str]


@dataclass(frozen=True)
class Finding:
    path: str  # masked: names, terms and keys -> ***
    line: int  # 0 = the path itself, or the whole blob
    kind: str
    entry: str | None  # `U3`/`P3`/`C3` for a list name; None for a term, key, email or a part not read


# -- lists (D3, P15) -------------------------------------------------------------------------------------------------

def lists_dir(env: Mapping[str, str]) -> Path:
    """`<claude config>/sinter`: CLAUDE_CONFIG_DIR, else `<home>/.claude` (USERPROFILE first on Windows)."""
    given = env.get('CLAUDE_CONFIG_DIR')
    if given:
        return Path(given) / LISTS_FOLDER
    names = ('USERPROFILE', 'HOME') if sys.platform == 'win32' else ('HOME', 'USERPROFILE')
    home = next((env[name] for name in names if env.get(name)), None)
    return (Path(home) if home else Path.home()) / '.claude' / LISTS_FOLDER


LISTS_DIR_OF: Callable[[Mapping[str, str]], Path] = lists_dir  # seam: tests point it at a temp folder


def read_list(path: Path) -> str | None:
    """A list file's text; None = absent. Present but unreadable -> ListsUnreadable naming it (P15: fail closed)."""
    try:
        return path.read_bytes().decode('utf-8-sig')
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise ListsUnreadable(path, f'names list present but unreadable ({type(error).__name__}): make it a UTF-8 '
                                    'text file, one name a line') from error


def parse_list(text: str, list_id: str) -> tuple[list[Entry], list[str]]:
    """As sinterlib/pack.py `_names`: one a line, `name` or `name = what text says instead`, `#` a comment; plus D4's
    `-phrase` line = an allowed phrase. (entries, allowed phrases)."""
    entries: list[Entry] = []
    allowed: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        name = line.split('#', 1)[0].split('=', 1)[0].strip()
        if name.startswith('-'):
            allowed += [name[1:].strip()] if name[1:].strip() else []
        elif name:
            entries.append(Entry(name, list_id, number))
    return entries, allowed


def load_lists(root: Path, env: Mapping[str, str], config: dict[str, Any] | None, *, required: bool) -> Lists:
    """The lists for the project at `root`. `config` None -> read `root`'s privacy.json (absent = no project list).
    `required` (mode on, D3): user list present and non-empty, project list present (may be empty), else
    ListsMissing. Any mode: a present list that cannot be read -> ListsUnreadable (P15). Compat lists: `root`'s and,
    from a linked worktree, the main checkout's."""
    root = Path(root)
    if config is None:
        try:
            config = read_config(root)
        except ConfigUnreadable as error:
            raise ListsUnreadable(root / CONFIG, 'privacy.json unreadable: fix the file') from error
    folder = LISTS_DIR_OF(env)
    user_path = folder / USER_LIST
    user, allowed = parse_list(read_list(user_path) or '', 'U')
    if required and not user:
        raise ListsMissing(user_path, 'user names list missing or empty: create it, one name a line (your own '
                                      'names, family, employer, accounts, machine names)')
    project: list[Entry] = []
    project_id = (config or {}).get('id')
    if project_id is not None or required:
        if not isinstance(project_id, str) or not PROJECT_ID.fullmatch(project_id):
            problem = ListsMissing if project_id is None else ListsUnreadable
            raise problem(root / CONFIG, 'no project id (32 hex digits) to name the project list: turn privacy on '
                                         'again')
        project_path = folder / PROJECT_LISTS / f'{project_id}.txt'
        text = read_list(project_path)
        if text is None and required:
            raise ListsMissing(project_path, 'project names list missing: create it (it may be empty)')
        project, more = parse_list(text or '', 'P')
        allowed += more
    compat: list[Entry] = []
    for path in dict.fromkeys(base / COMPAT_LIST for base in _compat_roots(root)):
        entries, more = parse_list(read_list(path) or '', 'C')
        compat += entries
        allowed += more
    return Lists(user, project, compat, list(dict.fromkeys(allowed)))


def _compat_roots(root: Path) -> list[Path]:
    """`root`, then the main checkout's root when `root` is a linked worktree (the gitignored list sits there): its
    `.git` file names a gitdir whose `commondir` is the main `.git`. Read from files, so never a repo above `root`."""
    try:
        marker = (root / '.git').read_text(encoding='utf-8').strip()
        if not marker.startswith('gitdir:'):
            return [root]
        gitdir = root / marker[len('gitdir:'):].strip()
        common = (gitdir / (gitdir / 'commondir').read_text(encoding='utf-8').strip()).resolve()
    except (OSError, UnicodeDecodeError):  # no `.git` file (a main checkout, a plain folder): its own list only
        return [root]
    return [root, common.parent] if common.name == '.git' else [root]


# -- matcher (D4) ----------------------------------------------------------------------------------------------------

@functools.cache
def _invisible() -> dict[int, None]:
    """str.translate table dropping format characters (Cf: zero-width, soft hyphen, BOM, bidi) and variation marks."""
    table: dict[int, None] = dict.fromkeys(VARIATION_SELECTORS)
    table.update(dict.fromkeys(code for code in range(sys.maxunicode + 1) if unicodedata.category(chr(code)) == 'Cf'))
    return table


def _normal(text: str) -> str:
    return text if text.isascii() else unicodedata.normalize('NFKC', text).translate(_invisible())


def _quick(text: str) -> str:
    return text.lower() if text.isascii() else _normal(text).casefold()


def _mapped(line: str) -> tuple[str, list[int], list[int]]:
    """`line` normalised per base character with its combining marks, and each result character's span in `line`."""
    if line.isascii():
        return line, list(range(len(line))), list(range(1, len(line) + 1))
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    index = 0
    while index < len(line):
        end = index + 1
        while end < len(line) and unicodedata.combining(line[end]):
            end += 1
        for char in _normal(line[index:end]):
            chars.append(char)
            starts.append(index)
            ends.append(end)
        index = end
    return ''.join(chars), starts, ends


def _folded(norm: str) -> tuple[str, list[int]]:
    """casefold, and for each folded character the index of the normalised one it came from."""
    if norm.isascii():
        return norm.lower(), list(range(len(norm)))
    chars: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(norm):
        for folded in char.casefold():
            chars.append(folded)
            origin.append(index)
    return ''.join(chars), origin


def _core(text: str) -> str:
    return SEPARATORS.join(re.escape(word) for word in text.split())


def _edge_before(norm: str, start: int) -> bool:
    return start == 0 or not norm[start - 1].isalpha() or (norm[start - 1].islower() and norm[start].isupper())


def _edge_after(norm: str, end: int) -> bool:
    return end >= len(norm) or not norm[end].isalpha() or (norm[end - 1].islower() and norm[end].isupper())


class Matcher:
    """D4 over a fixed set of entries and allowed phrases. Never returns matched text: entries, lines, masked text."""

    def __init__(self, entries: Sequence[Entry], allowed: Sequence[str] = ()) -> None:
        self.entries = tuple(entries)
        self._compiled: list[tuple[Entry, str, re.Pattern[str]]] = []
        quick: list[str] = []
        for entry in self.entries:
            form = SUBSTRING if entry.text[:1] == '~' else EXACT if entry.text[:1] == '!' else TOKEN
            body = _normal(entry.text[1:] if form != TOKEN else entry.text)
            if not _core(body):
                continue
            core = _core(body if form == EXACT else body.casefold())
            self._compiled.append((entry, form, re.compile(f'(?=({core}))')))  # lookahead: overlapping hits too
            quick.append(_core(body.casefold()))
        self._quick = re.compile('|'.join(quick)) if quick else None
        self._allowed = [re.compile(_core(_normal(phrase).casefold())) for phrase in allowed if _core(phrase)]

    def may_hit(self, text: str) -> bool:
        """False = no entry can hit anywhere in `text` (one pass; the per-line work is skipped)."""
        return self._quick is not None and self._quick.search(_quick(text)) is not None

    def _spans(self, line: str) -> list[tuple[Entry, int, int]]:
        """(entry, start, end in `line`) per hit, allowed phrases left out."""
        if not self.may_hit(line):
            return []
        norm, starts, ends = _mapped(line)
        folded, origin = _folded(norm)
        allowed = [(origin[match.start()], origin[match.end() - 1] + 1) for pattern in self._allowed
                   for match in pattern.finditer(folded) if match.end() > match.start()]
        found: list[tuple[Entry, int, int]] = []
        for entry, form, pattern in self._compiled:
            subject = norm if form == EXACT else folded
            for match in pattern.finditer(subject):
                start, end = match.start(1), match.end(1)
                if end == start:
                    continue
                if form != EXACT:  # back to the normalised text; a hit inside one character's folding is no token
                    whole = (start == 0 or origin[start - 1] != origin[start]) and (
                        end == len(folded) or origin[end] != origin[end - 1])
                    start, end = origin[start], origin[end - 1] + 1
                    if form == TOKEN and not whole:
                        continue
                if form != SUBSTRING and not (_edge_before(norm, start) and _edge_after(norm, end)):
                    continue
                if any(low <= start and end <= high for low, high in allowed):
                    continue
                found.append((entry, starts[start], ends[end - 1]))
        return found

    def findings(self, text: str) -> list[tuple[int, Entry]]:
        """(line in `text` from 1, entry) per entry hitting a line."""
        if not self.may_hit(text):
            return []
        return [(number, entry) for number, line in enumerate(text.splitlines(), 1)
                for entry in dict.fromkeys(entry for entry, _, _ in self._spans(line))]

    def hits(self, text: str) -> list[Entry]:
        return list(dict.fromkeys(entry for _, entry in self.findings(text)))

    def mask(self, text: str) -> str:
        """`text` with each hit (overlaps merged) replaced by `***`."""
        if not self.may_hit(text):
            return text
        out: list[str] = []
        for line in text.splitlines(keepends=True):
            spans = sorted((start, end) for _, start, end in self._spans(line))
            merged: list[list[int]] = []
            for start, end in spans:
                if merged and start <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], end)
                else:
                    merged.append([start, end])
            cut = 0
            for start, end in merged:
                out += [line[cut:start], MASK]
                cut = end
            out.append(line[cut:])
        return ''.join(out)


def matcher(lists: Lists) -> Matcher:
    return Matcher([*lists.user, *lists.project, *lists.compat], lists.allowed_phrases)


def matcher_of(texts: Sequence[str]) -> Matcher:
    """A Matcher over list-format texts (a `-phrase` text = allowed); entries `C`, line = index + 1."""
    return _matcher_of(tuple(texts))


@functools.lru_cache(maxsize=16)
def _matcher_of(texts: tuple[str, ...]) -> Matcher:
    entries = [Entry(text, 'C', index) for index, text in enumerate(texts, 1) if text and text[:1] != '-']
    return Matcher(entries, [text[1:].strip() for text in texts if text[:1] == '-' and text[1:].strip()])


# -- keys, terms, findings -------------------------------------------------------------------------------------------

def key_findings(text: str) -> list[tuple[int, str]]:
    """(line from 1, key kind) per key found; the key itself never."""
    if not any(pattern.search(text) for _, pattern in KEYS):
        return []
    return [(number, kind) for number, line in enumerate(text.splitlines(), 1)
            for kind, pattern in KEYS if pattern.search(line)]


def normalise_url(url: str) -> str:
    """One form per remote (j205), so two spellings of one repo compare equal: lowercase; no scheme, no user info
    (`git@`, `user:token@`); scp form `git@host:path` -> `host/path`; no trailing `/` or `.git`."""
    text = url.strip().lower()
    scheme = _SCHEME.match(text)
    if scheme:
        text = re.sub(r'^[^/]*@', '', text[scheme.end():])
    else:
        scp = _SCP.match(text)
        if scp:
            text = f'{scp.group(1)}/{text[scp.end():]}'
    return text.rstrip('/').removesuffix('.git').rstrip('/')


def _url_owner(normalised: str) -> str:
    """The owner login of a host URL (`github.com/<owner>/<repo>`); none for a local path."""
    parts = normalised.split('/')
    host_like = re.fullmatch(r'[a-z0-9.-]+\.[a-z0-9-]+(:[0-9]+)?', parts[0]) is not None
    return parts[1] if host_like and len(parts) >= 3 else ''


def _global_config(repo: Path, key: str) -> list[str]:
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_EXTERNAL_DIFF')}
    try:
        done = subprocess.run(['git', 'config', '--global', '--includes', '--get-all', key], cwd=repo,
                              capture_output=True, env=env)
    except OSError as error:
        raise ScanFailed(f'git did not run: {error}') from error
    if done.returncode not in (0, 1):
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise ScanFailed(f'git config failed: {first}')
    return [line.strip() for line in done.stdout.decode('utf-8', 'surrogateescape').splitlines()]


def run_time_terms(env: Mapping[str, str], repo: Path, urls: list[str], *,
                   owner_terms: bool) -> list[tuple[str, str]]:
    """(kind, text): this machine's user, host, home (both slash forms), global git name, email and the email's
    domain (not a public mail host), each URL and, with `owner_terms` (publish only, D4), its owner. Empty values
    dropped; GENERIC_TERMS and a publish identity are the caller's to drop."""
    found: list[tuple[str, str]] = []
    backslash = chr(92)

    def add(kind: str, value: str) -> None:
        value = value.strip()
        if value and (kind, value.lower()) not in {(known, text.lower()) for known, text in found}:
            found.append((kind, value))

    for key in ('USERNAME', 'USER'):
        add('user name', env.get(key, ''))
    for key in ('COMPUTERNAME', 'HOSTNAME'):
        add('host name', env.get(key, ''))
    add('host name', socket.gethostname())  # HOSTNAME is seldom exported on Linux
    for key in ('USERPROFILE', 'HOME'):
        home = env.get(key, '').rstrip('/' + backslash)
        if home and not re.fullmatch(r'[A-Za-z]:', home):  # a bare root or drive is no one's home
            add('home path', home.replace(backslash, '/'))
            add('home path', home.replace('/', backslash))
    for value in _global_config(repo, 'user.name'):
        add('git name', value)
    for value in _global_config(repo, 'user.email'):
        add('git email', value)
        domain = value.strip().rpartition('@')[2].lower()
        if '@' in value and domain not in PUBLIC_MAIL_HOSTS and not domain.endswith(RESERVED_SUFFIXES):
            add('git email domain', domain)  # the domain alone (a work domain) is the owner's too
    for url in urls:
        normalised = normalise_url(url)
        add('url', normalised)
        if owner_terms:
            add('url owner', _url_owner(normalised))
    return found


def term_forms(terms: Sequence[tuple[str, str]]) -> dict[str, list[str]]:
    """kind -> entry texts: 6+ chars (or a leading `!`/`~`/`-`) a substring (`~`), inside longer words too; shorter
    a token."""
    by_kind: dict[str, list[str]] = {}
    for kind, value in terms:
        if value:
            by_kind.setdefault(kind, []).append(f'~{value}' if len(value) >= 6 or value[0] in '!~-' else value)
    return by_kind


@functools.lru_cache(maxsize=16)
def _term_matcher(terms: tuple[tuple[str, str], ...]) -> tuple[Matcher, dict[str, list[str]]]:
    kinds: dict[str, list[str]] = {}
    for kind, forms in term_forms(terms).items():
        for form in forms:
            kinds.setdefault(form, []).append(kind)
    return matcher_of(list(kinds)), kinds


def _printable(text: str) -> str:
    try:
        return text.encode('utf-8', 'surrogateescape').decode('utf-8', 'replace')
    except UnicodeEncodeError:
        return text.encode('utf-8', 'replace').decode('utf-8')


def mask_path(text: str, matcher: Matcher) -> str:
    """`text` fit to print or relay (publish_checks.mask_reasons' rule): the matcher's hits and keys -> `***`,
    undecodable bytes replaced."""
    shown = matcher.mask(text)
    for _, key in KEYS:
        shown = key.sub(MASK, shown)
    return _printable(shown)


def scan_text(path: str, data: bytes, matcher: Matcher, terms: Sequence[tuple[str, str]]) -> list[Finding]:
    """Findings for one file: its path (line 0) and every reading of its bytes; names (`U3`), run-time terms, keys,
    and `not fully checked` (line 0) when a part went unread. The path is stored masked."""
    term_matcher, term_kinds = _term_matcher(tuple(terms))
    where = mask_path(mask_path(path, matcher), term_matcher)
    texts, complete = readings(data)
    found: list[Finding] = []
    for line, text in [(0, path), *((None, text) for text in texts)]:
        found += [Finding(where, line if line is not None else number, 'private name', f'{entry.list_id}{entry.line}')
                  for number, entry in matcher.findings(text)]
        found += [Finding(where, line if line is not None else number, f'run-time term ({kind})', None)
                  for number, entry in term_matcher.findings(text) for kind in term_kinds[entry.text]]
        found += [Finding(where, line if line is not None else number, kind, None)
                  for number, kind in key_findings(text)]
    if not complete:
        found.append(Finding(where, 0, 'not fully checked', None))
    return sorted(dict.fromkeys(found), key=lambda finding: finding.line)


def secret_file(path: str, allow: list[str]) -> bool:
    """D11: a secret file by its name (SECRET_FILES), unless an `allow` path pattern (P10 form) covers it."""
    relative = path.replace(chr(92), '/').strip('/')
    name = relative.rpartition('/')[2].lower()
    if name in SECRET_FILE_EXCEPTIONS or not any(_fnmatch(name, pattern) for pattern in SECRET_FILES):
        return False
    return not any(_allowed(pattern, relative) for pattern in allow)


def _fnmatch(name: str, pattern: str) -> bool:
    regex = ''.join('.*' if char == '*' else re.escape(char) for char in pattern)
    return re.fullmatch(regex, name, re.DOTALL) is not None


def _allowed(pattern: str, relative: str) -> bool:
    try:
        return matches(pattern, relative, windows=sys.platform in ('win32', 'darwin'))
    except (re.error, ValueError):  # a pattern that cannot be read allows nothing
        return False


def email_findings(text: str, allow: list[str]) -> list[Finding]:
    """D11: an email whose domain is no public mail host, no reserved name and not in `allow` (an address, or
    `@domain`). Path left empty for the caller; the address never kept."""
    allowed = {entry.strip().casefold() for entry in allow}
    found: list[Finding] = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in EMAIL.finditer(line):
            address, domain = match.group(0).casefold(), match.group(1).casefold()
            if (domain in PUBLIC_MAIL_HOSTS or domain.endswith(RESERVED_SUFFIXES) or address in allowed
                    or f'@{domain}' in allowed):
                continue
            found.append(Finding('', number, 'email address', None))
    return list(dict.fromkeys(found))


def shown(finding: Finding) -> str:
    """One finding as a line to print (D20): masked path, line (none for 0), kind, list id."""
    where = finding.path if finding.line == 0 else f'{finding.path}:{finding.line}'
    return _printable(f'{where}: {finding.kind}' + (f' {finding.entry}' if finding.entry else ''))
