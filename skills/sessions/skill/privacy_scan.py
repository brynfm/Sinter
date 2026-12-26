"""One name and secret scanner (j277; spec D3, D4, D5, D11, D20; plan P15, P16): the commit hooks, the Pi gate,
landing and publish all call it. Name lists (user, project, compat) -> one Matcher; byte readings (privacy_readings);
run-time terms; findings that never hold a matched name, term or key (masked path, line, kind, `U3`/`P3`).

D4 order: NFKC + invisible marks dropped -> token edges (string edge, non-letter, camel hump seen before casefold)
-> casefold. `name` token any case; `~name` substring any case; `!name` token exact case; an entry with spaces matches
its words joined by any run of space/`_`/`-`/`.` or by none; a `-phrase` line is an allowed phrase.

Stdlib plus its siblings outside_hook_privacy (read_config), privacy_readings, privacy_terms and privacy_text (D4
text forms), never a sessions module: hooks run it by path and sinterlib loads it from this folder."""
from __future__ import annotations

import functools
import os
import re
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from outside_hook_privacy import CONFIG, ConfigUnreadable, matches, read_config
from privacy_readings import line_readings, readings
from privacy_terms import (GENERIC_TERMS, PUBLIC_MAIL_HOSTS, RESERVED_SUFFIXES, ScanFailed, normalise_url,
                           run_time_terms, term_forms)
from privacy_text import View, bare, folded, normal, quick, views

__all__ = ['line_readings', 'readings', 'GENERIC_TERMS', 'PUBLIC_MAIL_HOSTS', 'RESERVED_SUFFIXES', 'ScanFailed',
           'normalise_url', 'run_time_terms', 'term_forms']  # re-exported: callers import this module alone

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
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
SCP_REMOTE = re.compile(r':\S')  # after an EMAIL match: `user@host:path` is an scp-form clone URL (`addr: text` is not)
SEPARATORS = r'[ \t_.\-]*'  # between the words of a spaced entry: any run of them, or none
MASK = '***'
NO_NAMES = 'WARNING: private names: 0 loaded, no list found or all empty: nothing here is checked for private names'
TOKEN, SUBSTRING, EXACT = 'token', 'substring', 'exact'


class ListsProblem(Exception):
    def __init__(self, path: Path, fix: str) -> None:
        super().__init__(f'{path}: {fix}')
        self.path = path
        self.fix = fix


class ListsMissing(ListsProblem):
    """Mode on (D3): user list absent or empty, or the project list absent."""


class ListsUnreadable(ListsProblem):
    """Present but not readable as UTF-8 text (a folder at the path, an OSError, bad bytes): refused in any mode
    (P15)."""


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
    has_file: bool = False  # a list file is there, names in it or none


@dataclass(frozen=True)
class Finding:
    path: str  # masked: names, terms and keys -> ***
    line: int  # 0 = the path itself, or the whole blob
    kind: str
    entry: str | None  # `U3`/`P3`/`C3` for a list name; None for a term, key, email or a part not read


# -- lists (D3, P15) -------------------------------------------------------------------------------------------------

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


def lists_dir(env: Mapping[str, str]) -> Path:
    """`<config root>/sinter`, the home folder read from `env` (USERPROFILE first on Windows)."""
    names = ('USERPROFILE', 'HOME') if sys.platform == 'win32' else ('HOME', 'USERPROFILE')
    home = next((env[name] for name in names if env.get(name)), None)
    return config_root(env, Path(home) if home else None) / LISTS_FOLDER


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
    texts = [read_list(user_path)]
    user, allowed = parse_list(texts[0] or '', 'U')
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
        texts.append(text)
        project, more = parse_list(text or '', 'P')
        allowed += more
    compat: list[Entry] = []
    for path in dict.fromkeys(base / COMPAT_LIST for base in _compat_roots(root)):
        texts.append(read_list(path))
        entries, more = parse_list(texts[-1] or '', 'C')
        compat += entries
        allowed += more
    return Lists(user, project, compat, list(dict.fromkeys(allowed)), any(text is not None for text in texts))


def loaded_line(*lists: Collection[str]) -> str:
    """How many names a scan looks for, never one of them: a scan without names passes everything, and must say so.
    An allowed phrase (`-phrase`) is no name."""
    found = [names for each in lists if (names := {name for name in each if name[:1] != '-'})]
    if not found:
        return NO_NAMES
    return f'Private names: {len(set().union(*found))} loaded from {len(found)} list{"" if len(found) == 1 else "s"}'


def lists_line(lists: Lists) -> str:
    return loaded_line(*([entry.text for entry in part] for part in (lists.user, lists.project, lists.compat)))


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

def _core(text: str) -> str:
    return SEPARATORS.join(re.escape(word) for word in text.split())


def _edge_before(norm: str, start: int) -> bool:
    return start == 0 or not norm[start - 1].isalpha() or (norm[start - 1].islower() and norm[start].isupper())


def _edge_after(norm: str, end: int) -> bool:
    return end >= len(norm) or not norm[end].isalpha() or (norm[end - 1].islower() and norm[end].isupper())


Prepared = tuple[View, str, list[int], list[tuple[int, int]]]  # view, its casefold, fold origin, allowed spans


def _hits(entry: Entry, form: str, pattern: re.Pattern[str], prepared: Prepared) -> list[tuple[Entry, int, int]]:
    """One entry's hits on one view: (entry, start, end in the line)."""
    (norm, starts, ends), folded_text, origin, allowed = prepared
    found: list[tuple[Entry, int, int]] = []
    for match in pattern.finditer(norm if form == EXACT else folded_text):
        start, end = match.start(1), match.end(1)
        if end == start:
            continue
        if form != EXACT:  # back to the form text; a hit inside one character's folding is no token
            whole = (start == 0 or origin[start - 1] != origin[start]) and (
                end == len(folded_text) or origin[end] != origin[end - 1])
            start, end = origin[start], origin[end - 1] + 1
            if form == TOKEN and not whole:
                continue
        if form != SUBSTRING and not (_edge_before(norm, start) and _edge_after(norm, end)):
            continue
        if any(low <= start and end <= high for low, high in allowed):
            continue
        found.append((entry, starts[start], ends[end - 1]))
    return found


class Matcher:
    """D4 over a fixed set of entries and allowed phrases: each entry's `normal` form on the text's `normal` form,
    its `bare` form (marks dropped) on the text's `bare` form. Never returns matched text: entries, lines, masks."""

    def __init__(self, entries: Sequence[Entry], allowed: Sequence[str] = ()) -> None:
        self.entries = tuple(entries)
        self._compiled: list[tuple[Entry, str, tuple[re.Pattern[str], re.Pattern[str] | None]]] = []
        quick_cores: list[str] = []
        for entry in self.entries:
            form = SUBSTRING if entry.text[:1] == '~' else EXACT if entry.text[:1] == '!' else TOKEN
            bodies = [shape(entry.text[1:] if form != TOKEN else entry.text) for shape in (normal, bare)]
            cores = [_core(body if form == EXACT else body.casefold()) for body in bodies]
            if not cores[0]:
                continue
            first = re.compile(f'(?=({cores[0]}))')  # lookahead: overlapping hits too
            second = first if cores[1] == cores[0] else re.compile(f'(?=({cores[1]}))') if cores[1] else None
            self._compiled.append((entry, form, (first, second)))
            quick_cores += [_core(body.casefold()) for body in bodies]
        cores = [core for core in dict.fromkeys(quick_cores) if core]
        self._quick = re.compile('|'.join(cores)) if cores else None
        self._allowed = tuple([re.compile(core) for core in (_core(shape(phrase).casefold()) for phrase in allowed)
                               if core] for shape in (normal, bare))

    def may_hit(self, text: str) -> bool:
        """False = no entry can hit anywhere in `text` (one pass per form; the per-line work is skipped)."""
        return self._quick is not None and any(self._quick.search(shape) for shape in quick(text))

    def _spans(self, line: str) -> list[tuple[Entry, int, int]]:
        """(entry, start, end in `line`) per hit, allowed phrases left out. The `bare` pass is skipped where it
        would repeat the `normal` one (same view, same pattern)."""
        if not self.may_hit(line):
            return []
        pair = views(line)
        prepared: dict[int, Prepared] = {}
        found: list[tuple[Entry, int, int]] = []
        for entry, form, patterns in self._compiled:
            for index, pattern in enumerate(patterns):
                if pattern is None or (index and pattern is patterns[0] and pair[1] is pair[0]):
                    continue
                if index not in prepared:
                    folded_text, origin = folded(pair[index][0])
                    prepared[index] = (pair[index], folded_text, origin, [
                        (origin[match.start()], origin[match.end() - 1] + 1) for allowed in self._allowed[index]
                        for match in allowed.finditer(folded_text) if match.end() > match.start()])
                found += _hits(entry, form, pattern, prepared[index])
        return list(dict.fromkeys(found))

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
            spans = sorted((start, end) for _, start, end in self._spans(line.splitlines()[0]))  # break never masked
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
            if SCP_REMOTE.match(line, match.end()) or address.partition('@')[0] == 'git':  # a clone URL, no address
                continue
            if (domain in PUBLIC_MAIL_HOSTS or domain.endswith(RESERVED_SUFFIXES) or address in allowed
                    or f'@{domain}' in allowed):
                continue
            found.append(Finding('', number, 'email address', None))
    return list(dict.fromkeys(found))


def shown(finding: Finding) -> str:
    """One finding as a line to print (D20): masked path, line (none for 0), kind, list id."""
    where = finding.path if finding.line == 0 else f'{finding.path}:{finding.line}'
    return _printable(f'{where}: {finding.kind}' + (f' {finding.entry}' if finding.entry else ''))
