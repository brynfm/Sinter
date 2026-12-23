"""What changed between two versions of an outside package, and which of it security must open.

Every added line that a rule matches is a flag: no count comparison, no file skipped for its folder or name. Only a
renamed file's content is not read again; its new place still is looked at.
Nothing here fetches or runs: `Tree.read` hands over bytes, asked only for files whose content hash changed.
"""
from __future__ import annotations

import hashlib
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import accumulate
from typing import Callable, Iterable, Iterator

from sinterlib import outside_dependencies, outside_text
from sinterlib.outside_fold import NEAR, Folded, folded
from sinterlib.outside_kinds import ASSETS, CODE, SETTINGS, SHELL, TEXT
from sinterlib.outside_names import shown
from sinterlib.outside_rules import HOST, INERT_ADDRESS, RULES, Rule
from sinterlib.outside_sources import Row, covers
from sinterlib.outside_text import LONG_LINE

ID_LENGTH = 32  # a shorter one an author can make two flags share
FLAG_TEXT = 300  # characters of a line kept in its flag, around the match
LINK_TEXT = 180  # of a link's target; the packet holds it whole
OTHER_RULES = {'unread', 'unreadable', 'executable', 'link', 'red-flag-path', 'dependency', 'pin-gone', 'reader'}
FLAG_RULES = frozenset({rule.name for rule in RULES} | OTHER_RULES)
GOES_ON = {'ps1': '`', 'psm1': '`', 'bat': '^', 'cmd': '^'}

MANIFEST = re.compile(r'(?:^|/)(?:package\.json|plugin\.json|marketplace\.json|pyproject\.toml|setup\.(?:py|cfg)|cargo\.toml|'
                      r'metadata|pkg-info|skill\.md|marketplace-entry\.json|composer\.json)$', re.IGNORECASE)
SHELL_PROGRAM = re.compile(r'#![^\n]{0,200}(?:sh|make)\b')
IDLE_FOLDER = re.compile(r'(?:.*/)?(?:tests?|examples?|docs|fixtures)/', re.IGNORECASE)
OLD_NAME = re.compile(r'(?<![\w-])(--[a-z][a-z0-9]{1,30}(?:-[a-z0-9]{1,30}){0,8})|`([\w./:@-]{3,80})`')


@dataclass(frozen=True)
class Tree:
    """The files that ship. `links`: a symbolic or hard link or a submodule; never read or followed."""
    hashes: dict[str, str]  # path -> content hash
    read: Callable[[str], bytes]
    links: dict[str, str]  # path -> hash of where it points
    targets: dict[str, str] = field(default_factory=dict)  # path -> where a link points, from its folder; none for a submodule
    executable: frozenset[str] = frozenset()
    left_out: dict[str, str] = field(default_factory=dict)  # path -> hash, of files upstream holds and no machine gets
    publishers: dict[str, tuple[str, str, str] | None] = field(default_factory=dict)  # npm package -> outside_publisher.identity

    def digest(self, path: str) -> str:
        """Equal = nothing changed at that path, its execute bit too."""
        return self.links.get(path) or self.hashes.get(path, '') + ' executable' * (path in self.executable)


@dataclass(frozen=True)
class Flag:
    id: str
    rule: str
    path: str
    line: int  # 1-based; 0 = the file itself
    text: str


@dataclass(frozen=True)
class Scan:
    """`changed` holds new, changed, moved and removed paths; `agent_text` and `code` only those with new content (a file
    can be both). `removed_names`: files, options and quoted names the changed files no longer hold.
    `notes`: path -> what a reader is told of it beside its difference, or in place of one."""
    flags: list[Flag]
    changed: list[str]
    agent_text: list[str]
    code: list[str]
    removed_names: list[str]
    notes: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Kind:
    """How a path is read. A file renamed to another kind counts as new: text becomes code that runs."""
    code: bool
    shell: bool  # its lines are commands
    text: bool
    asset: bool
    manifest: bool
    dependency: bool


def kind_of(path: str) -> Kind:
    """An unknown extension is read as both code and text; so are svg and mdx, which can hold script. A manifest that is
    also a settings file stays code."""
    ending = outside_text.extension(path)
    asset = ending in ASSETS and '.' in path.rpartition('/')[2]  # a file named `png` has no ending
    known = ending in CODE or ending in TEXT or asset
    manifest, lock = bool(MANIFEST.search(path)), bool(outside_dependencies.LOCK_FILE.search(path))
    text = ending in TEXT or not known or ending in SETTINGS and not manifest and not lock
    return Kind(ending in CODE or not known, ending in SHELL or not known, text, asset, manifest,
                outside_dependencies.reader_of(path) is not None)


def _flag(rule: str, path: str, line: int, text: str, equal: int | str = 1, column: int = 0) -> Flag:
    whole = '\0'.join((rule, path, text, str(equal)))
    digest = hashlib.sha256(whole.encode('utf-8', 'surrogatepass')).hexdigest()[:ID_LENGTH]
    start = max(0, min(column - FLAG_TEXT // 3, len(text) - FLAG_TEXT))
    shown = text[start:start + FLAG_TEXT].encode('utf-8', 'replace').decode('utf-8')
    return Flag(digest, rule, path, line, shown)


def source_flag(rule: str, text: str) -> Flag:
    """A flag on the source itself, not on a file of it: path '', line 0."""
    return _flag(rule, '', 0, text)


def unread_flag(path: str, data: bytes, tokens: int) -> Flag:
    return _flag('unread', path, 0, f'content {content_hash(data)}, {tokens} tokens of difference')


def reader_flag(path: str, line: int) -> Flag:
    """A file a reader sends to security. `path` in the escaped form a packet holds."""
    return _flag('reader', path, line, f'named by the reader, line {line}')


def in_order(flags: Iterable[Flag]) -> list[Flag]:
    return sorted(flags, key=lambda flag: (flag.path, flag.line, flag.rule, flag.id))


def content_hash(data: bytes) -> str:
    """Whole wherever it is kept: of a shorter one an author can make two files with equal hashes."""
    return hashlib.sha256(data).hexdigest()


def _content(tree: Tree, path: str) -> str:
    return f'content {tree.links[path] if path in tree.links else content_hash(tree.read(path))}'


def _path_flags(path: str, tree: Tree, row: Row) -> Iterator[Flag]:
    places = ('path', 'plugin-path') if 'plugin' in (row.channel, row.carried) else ('path',)
    names = {rule.name for rule in RULES if rule.where in places and rule.pattern.search(path)}
    if covers(row.red_flag_paths, path):
        names.add('red-flag-path')
    for name in sorted(names):
        yield _flag(name, path, 0, _content(tree, path))


class _Lines:
    """One new file's lines, which of them are added, and what each rule finds on them."""

    def __init__(self, path: str, old: str, new: str, code: bool):
        self.path, self.code = path, code
        self.old, self.lines = outside_text.lines_of(old) if old else [], outside_text.lines_of(new)
        self.long = {number for number, line in enumerate(self.lines) if len(line) > LONG_LINE} if code else set()
        have = Counter(self.old)
        self.added = set()
        for number, line in enumerate(self.lines):
            if have[line] > 0:
                have[line] -= 1
            elif line.strip():
                self.added.add(number)
        self.hits: dict[tuple[str, int], int] = {}  # (rule, line index) -> column

    @property
    def short(self) -> list[str]:
        return ['' if number in self.long else line for number, line in enumerate(self.lines)]

    def _near(self) -> list[str]:
        """The lines with all that is far from an added one blank, long code lines too."""
        near = {number + step for number in self.added for step in range(-NEAR, NEAR + 1)} - self.long
        return [line if number in near else '' for number, line in enumerate(self.lines)]

    def match(self, kind: Kind, lock: bool, shell: bool) -> None:
        ending = outside_text.extension(self.path)
        ending = ending if ending in CODE and kind.code else ''
        rules = [rule for rule in RULES if (rule.where == 'any' or rule.where == 'code' and self.code or rule.where == 'shell' and shell
                                            or rule.where == 'manifest' and kind.manifest) and rule.reads(ending)]
        near, short = self._near(), self.short
        texts = [rule for rule in RULES if rule.where == 'text'] if kind.text else []
        self._search(near, None, rules, lock)
        self._search(short, None, texts, lock)  # an added line can stand far below the mark that makes it run
        versions = [(near, None)]
        names = outside_text.imported_names('\n'.join(short)) if self.code else None
        for strip in (False, True) if self.code else (False,):
            found, changed = folded(short, strip, GOES_ON.get(ending, '\\'))
            if changed:
                if self.code:
                    names = names.beside(outside_text.imported_names('\n'.join(found.lines)))
                    versions.append(self._near_folded(found, changed))
                    self._search(*versions[-1], rules, lock)
                else:
                    self._search(found.lines, found.places, [*rules, *texts], lock)
                    continue
                self._search(found.lines, found.places, texts, lock)
        for lines, places in versions if self.code else ():
            starts = _starts(lines)
            for rule, begin, end in outside_text.uses('\n'.join(lines), names):
                self._hit(rule, starts, begin, end, places)

    def _near_folded(self, found: Folded, changed: set[int]) -> Folded:
        """The lines near an added one and near a folded one: nothing else can match here and not in the text as written."""
        added = {number for number, places in enumerate(found.places) if not self.added.isdisjoint(places)}
        near, folds = ({number + step for number in some for step in range(-NEAR, NEAR + 1)} for some in (added, changed))
        kept, before = Folded([], []), -1
        for number in sorted(near & folds & set(range(len(found.lines)))):
            if number > before + 1:  # what is left out here holds two calls apart
                kept.lines.append('\0')
                kept.places.append(range(0))
            kept.lines.append(found.lines[number])
            kept.places.append(found.places[number])
            before = number
        return kept

    def _search(self, lines: list[str], places: list[range] | None, rules: list[Rule], lock: bool) -> None:
        """`places`: of folded lines, the written ones each holds."""
        if not rules:
            return
        text, starts = '\n'.join(lines), _starts(lines)
        inert = {match.start('address') for match in INERT_ADDRESS.finditer(text)}
        for rule in rules:
            for match in rule.pattern.finditer(text):
                if rule.pattern is HOST and (match.start() in inert or lock and outside_dependencies.REGISTRY.match(text, match.start())):
                    continue  # the package a registry serves is a `dependency` flag
                self._hit(rule.name, starts, match.start(), match.end(), places)

    def _hit(self, rule: str, starts: list[int], begin: int, end: int, places: list[range] | None) -> None:
        first = bisect_right(starts, begin) - 1
        for line in range(first, bisect_right(starts, max(begin, end - 1))):
            for number in places[line] if places else (line,):
                if number in self.added:
                    self.hits.setdefault((rule, number), begin - starts[line] if line == first else 0)

    def flags(self) -> Iterator[Flag]:
        met, equal = Counter(), {}
        wanted = {number for _, number in self.hits}
        for number, line in enumerate(self.lines):
            met[line] += 1
            if number in wanted:
                equal[number] = met[line]
        for (rule, number), column in self.hits.items():
            yield _flag(rule, self.path, number + 1, self.lines[number], equal[number], column)


def _starts(lines: list[str]) -> list[int]:
    return list(accumulate((len(line) + 1 for line in lines[:-1]), initial=0))


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return True


def _content_flags(path: str, kind: Kind, old: bytes, new: bytes, code: bool, hidden: bool) -> Iterator[Flag]:
    about = f'content {content_hash(new)}'
    if kind.asset or b'\0' in new:
        yield _flag('unreadable', path, 0, about)
        return
    if hidden or not _is_utf8(new):
        yield _flag('unreadable', path, 0, about)
    before, after = '' if b'\0' in old else outside_text.text_of(old), outside_text.text_of(new)
    lines = _Lines(path, before, after, code)
    if fresh := lines.long & lines.added:
        first = min(fresh)
        yield _flag('unreadable', path, first + 1, lines.lines[first])
    shell = kind.shell or bool(SHELL_PROGRAM.match(lines.lines[0]))
    lines.match(kind, bool(outside_dependencies.LOCK_FILE.search(path)), shell)
    yield from lines.flags()
    if kind.dependency or code:
        met: Counter = Counter()
        for entry in outside_dependencies.added(path, lines.old, lines.lines):
            met[entry.key] += 1
            yield _flag(entry.rule, path, entry.line, entry.text, f'{met[entry.key]} {entry.key}')


def _bare(data: bytes) -> bytes:
    """Without what makes no other text: a byte order mark, CR before a line end, the last line's end."""
    return data.removeprefix(b'\xef\xbb\xbf').replace(b'\r\n', b'\n').removesuffix(b'\n')


def _forms(data: bytes) -> dict[str, list[bytes]]:
    """Each line as it is shown -> the bytes it is written with, in the file's order."""
    found = defaultdict(list)
    for text, line in zip(outside_text.text_of(data).removesuffix('\n').split('\n'), data.removesuffix(b'\n').split(b'\n')):
        found[text].append(line)
    return found


def _unshown(old: bytes, new: bytes) -> tuple[bool, bool]:
    """Whether a line of both has another end or mark now, and whether one has other bytes: no difference of texts shows it."""
    ends, others, before, after = _bare(old) == _bare(new), False, _forms(old), _forms(new)
    for text in before.keys() & after.keys():
        forms = {*before[text], *after[text]}
        if before[text] != after[text] and len(forms) > 1:
            if len({_bare(form + b'\n') for form in forms}) > 1:
                others = True
            else:
                ends = True
    return ends, others


def _names_in(data: bytes) -> set[str]:
    text = '' if b'\0' in data else outside_text.text_of(data)
    return {match.group(1) or match.group(2) for match in OLD_NAME.finditer(text)}


def renames(old: Tree, new: Tree) -> dict[str, str]:
    """New path -> the gone one whose content, kind and execute bit it has, each gone one once. A file that leaves a
    folder nothing loads from is new: what stood there was read as such."""
    def key(tree: Tree, path: str, inside: str) -> tuple:
        return tree.digest(path), kind_of(path), inside

    def idle(path: str) -> str:
        found = IDLE_FOLDER.match(path)
        return found.group() if found else ''
    gone: dict[tuple, list[str]] = {}
    for path in sorted(old.hashes.keys() - new.hashes.keys() - new.links.keys(), reverse=True):
        gone.setdefault(key(old, path, idle(path)), []).append(path)
    found = {}
    for path in sorted(new.hashes.keys() - old.hashes.keys() - old.links.keys()):
        for inside in (idle(path), ''):
            if waiting := gone.get(key(new, path, inside)):
                found[path] = waiting.pop()
                break
    return found


def _gone_paths(old: Tree, new: Tree, row: Row) -> tuple[list[str], list[Flag]]:
    """Paths the new version no longer has; a licence or a red-flag path that is gone may stand elsewhere unseen."""
    gone = sorted((old.hashes.keys() | old.links.keys()) - new.hashes.keys() - new.links.keys())
    return gone, [flag for path in gone for flag in _path_flags(path, old, row)
                  if flag.rule in ('red-flag-path', 'licence')]


def scan(old: Tree, new: Tree, row: Row) -> Scan:
    changed, agent_text, code_files = [], [], []
    old_names: set[str] = set()
    new_names: set[str] = set()
    notes: dict[str, list[str]] = {}
    moved = renames(old, new)
    gone, flags = _gone_paths(old, new, row)
    for path in sorted(new.hashes.keys() | new.links.keys()):
        digest = new.digest(path)
        if digest == old.digest(path) and (path in old.links) == (path in new.links):
            continue
        changed.append(path)
        flags += _path_flags(path, new, row)
        said, stood = notes.setdefault(path, []), path in old.hashes
        if path in new.links:
            target = new.targets.get(path, 'a place not known')
            cut = target[:LINK_TEXT] + ' [cut]' * (len(target) > LINK_TEXT)
            flags.append(_flag('link', path, 0, f'{_content(new, path)}, points to {cut}'))
            said.append('a link or submodule')
            continue
        if path in moved:
            said.append(f'moved here from {shown(moved[path])}')
            continue
        if (path in new.executable) > (path in old.executable):
            flags.append(_flag('executable', path, 0, _content(new, path)))
            said.append('now executable')
        elif path in old.executable and path not in new.executable:
            said.append('no longer executable')
        data, before = new.read(path), old.read(path) if stood else b''
        if stood and data == before:
            continue
        kind = kind_of(path)
        hidden = not kind.asset and not outside_text.text_of(data) and (b'\0' in before if stood else data != b'')
        if stood and not kind.asset and b'\0' not in data + before:
            ends, hidden = _unshown(before, data)
            if ends:
                said.append('line ends or a byte order mark changed')
            if _bare(data) == _bare(before):
                continue
        if hidden:
            said.append('bytes changed that text does not show')
        code = not kind.asset and (kind.code or _bare(data[:9]).startswith(b'#!'))
        flags += _content_flags(path, kind, before, data, code, hidden)
        old_names |= _names_in(before)
        new_names |= _names_in(data)
        if kind.asset or b'\0' in data:
            said.append('image or font' if kind.asset else 'not text')
            continue
        if code:
            code_files.append(path)
        if kind.text:
            agent_text.append(path)
    standing = set(new.hashes.values())
    for path in gone:
        if path not in old.links and old.hashes[path] not in standing:
            old_names |= _names_in(old.read(path))
    kept = {path.rsplit('/', 1)[-1] for path in new.hashes}
    files = {name for path in gone for name in (path, path.rsplit('/', 1)[-1]) if name not in kept}
    return Scan(in_order(flags), sorted([*changed, *gone]), agent_text, code_files, sorted(files | old_names - new_names), notes)
