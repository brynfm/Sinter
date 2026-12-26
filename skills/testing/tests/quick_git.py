"""Answers the runner's plain git questions by reading the test's own repository, without starting git.

Only a repository `init_repo` made, with nothing in it that changes what git says (attributes, ignore rules, links,
nested repositories, hidden index entries, another config), and only the exact questions below. Everything else, a
failing answer too, is real git's, and so is every call git_start refuses. SINTER_QUICK_GIT=check (pytest --git-check)
asks real git as well and compares; =off never answers. Unlike git it reads each file whole: an edit that keeps size and
time shows here, git may miss it: test that with git itself.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any, Callable, Iterator, NamedTuple

import git_start

SHA = re.compile(r'[0-9a-f]{40}\Z')
RULE_FILES = ('.gitattributes', '.gitmodules', '.git')
IGNORED_FOLDER = re.compile(r'[A-Za-z0-9_]+/')  # the one kind of ignore rule read here
LONGEST_PATH = 240  # git without core.longpaths misses a file past Windows' limit
PLAIN_NAME = re.compile(r'[A-Za-z0-9_./-]+')    # printed without quotes
MOVES_GIT = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY'}
SKIPPED_OPTIONS = ('-c', 'core.longpaths=true')
STATUS = ('--no-optional-locks', 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames',
          '--ignore-submodules=none')
wrong: list[str] = []  # what `check` found: the suite's conftest fails the test
SURE_CONFIG = b''  # set by the suite's conftest: the text it adds to an empty repository's config

_packed: dict[tuple[str, str], tuple[str, bytes]] = {}  # (pack names, id) -> object: a pack's name is its content


class NotPlain(Exception):
    """Real git answers this one."""


class Entry(NamedTuple):
    mode: int
    blob: str


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


class Store:
    """One question's view of a repository: read afresh each time, nothing kept but what packs hold."""

    def __init__(self, folder: Path | str, real: Callable[..., Any]):
        self.real, self.root = real, self._top(os.path.realpath(folder))
        self.git = os.path.join(self.root, '.git')
        for name in ('info/exclude', 'info/attributes', 'info/grafts', 'info/sparse-checkout'):
            path = os.path.join(self.git, name)
            if os.path.lexists(path) and os.path.getsize(path):
                raise NotPlain(name)
        for name in ('shallow', 'objects/info/alternates', 'refs/replace', 'config.worktree', 'commondir'):
            if os.path.lexists(os.path.join(self.git, name)):
                raise NotPlain(name)
        if self._read('config') != SURE_CONFIG or not SURE_CONFIG:
            raise NotPlain('config')

    @staticmethod
    def _top(folder: str) -> str:
        """No walk upwards: a question from a sub-folder is real git's, whose discovery stops at a ceiling."""
        if not os.path.isdir(os.path.join(folder, '.git')):
            raise NotPlain('not the top folder')
        return folder

    def _read(self, name: str) -> bytes:
        try:
            with open(os.path.join(self.git, name), 'rb') as file:
                return file.read()
        except OSError as err:
            raise NotPlain(name) from err

    def branch(self) -> str:
        head = self._read('HEAD').decode().strip()
        if not head.startswith('ref: refs/heads/'):
            raise NotPlain('detached')
        name = head.removeprefix('ref: refs/heads/')
        if any(os.path.lexists(os.path.join(self.git, path)) for path in ('packed-refs', f'refs/tags/{name}')):
            raise NotPlain('a tag may have its name')  # git then prints heads/NAME
        return name

    def commit(self, word: str) -> str:
        """HEAD, HEAD~N or a full id, as a commit that is here."""
        if back := re.fullmatch(r'HEAD~(\d)', word):
            sha = self.commit('HEAD')
            for _ in range(int(back[1])):
                sha = self.parent(sha)
            return sha
        sha = self._read(f'refs/heads/{self.branch()}').decode().strip() if word == 'HEAD' else word
        if not SHA.match(sha) or self.object(sha)[0] != 'commit':
            raise NotPlain(word)
        return sha

    def object(self, sha: str) -> tuple[str, bytes]:
        path = os.path.join(self.git, 'objects', sha[:2], sha[2:])
        if os.path.isfile(path):
            with open(path, 'rb') as file:
                head, _, data = zlib.decompress(file.read()).partition(b'\0')
            if hashlib.sha1(head + b'\0' + data).hexdigest() != sha:
                raise NotPlain('damaged object')
            return head.split()[0].decode(), data
        try:
            packs = ' '.join(sorted(name for name in os.listdir(os.path.join(self.git, 'objects', 'pack'))
                                    if name.endswith(('.pack', '.idx'))))
        except OSError as err:
            raise NotPlain('no pack') from err
        if not packs:
            raise NotPlain('object missing')
        if (packs, sha) not in _packed:
            done = self.real(self.root, 'cat-file', '--batch', data=f'{sha}\n'.encode(), own=True)
            words, _, data = done.stdout.partition(b'\n')
            named = words.split()
            if done.returncode or len(named) != 3 or len(data) != int(named[2]) + 1:
                raise NotPlain('object missing')
            _packed[packs, sha] = named[1].decode(), data[:-1]
        return _packed[packs, sha]

    def parent(self, commit: str) -> str:
        parents = re.findall(rb'^parent (\w+)$', self.object(commit)[1].partition(b'\n\n')[0], re.M)
        if len(parents) != 1:
            raise NotPlain('a merge, or the first commit')
        return parents[0].decode()

    def tree(self, commit: str) -> dict[str, Entry]:
        return dict(self._entries(self.object(commit)[1].split(b'\n', 1)[0].split()[1].decode(), ''))

    def _entries(self, tree: str, before: str) -> Iterator[tuple[str, Entry]]:
        kind, data = self.object(tree)
        if kind != 'tree':
            raise NotPlain('no tree')
        while data:
            head, _, rest = data.partition(b'\0')
            mode, name = head.split(b' ', 1)
            sha, data = rest[:20].hex(), rest[20:]
            path = before + name.decode('utf-8', 'surrogateescape')
            if mode == b'40000':
                yield from self._entries(sha, path + '/')
            elif mode in (b'100644', b'100755'):
                yield self._plain(path), Entry(int(mode, 8), sha)
            else:
                raise NotPlain('link or submodule')

    @staticmethod
    def _plain(path: str) -> str:
        if path.rsplit('/', 1)[-1].lower() in RULE_FILES:
            raise NotPlain(path)
        return path

    def index(self) -> dict[str, Entry]:
        """The index's paths in its order: version 2, no flag that hides an entry, no merge."""
        data = self._read('index')
        if data[:4] != b'DIRC' or struct.unpack('>I', data[4:8])[0] != 2:
            raise NotPlain('index version')
        found, at = {}, 12
        for _ in range(struct.unpack('>I', data[8:12])[0]):
            mode = struct.unpack('>I', data[at + 24:at + 28])[0]
            flags = struct.unpack('>H', data[at + 60:at + 62])[0]
            if flags & 0xF000 or mode not in (0o100644, 0o100755):  # assume-unchanged, extended, merge stage
                raise NotPlain('index entry')
            end = data.index(b'\0', at + 62)
            path = self._plain(data[at + 62:end].decode('utf-8', 'surrogateescape'))
            found[path] = Entry(mode, data[at + 40:at + 60].hex())
            at += (end - at) // 8 * 8 + 8
        while at < len(data) - 20:
            if data[at:at + 1].islower():  # an extension git must know: a split or sparse index
                raise NotPlain('index extension')
            at += 8 + struct.unpack('>I', data[at + 4:at + 8])[0]
        return found

    def both(self) -> tuple[dict[str, Entry], dict[str, bytes]]:
        """The index and the disk, where no name differs between them by its case alone."""
        index, disk = self.index(), self.disk()
        if {path.lower() for path in index.keys() - disk.keys()} & {path.lower() for path in disk}:
            raise NotPlain('a name in another case')
        if os.name != 'nt' and any(entry.mode != 0o100644 for entry in index.values()):
            raise NotPlain('an executable')  # the disk's mode counts there, and disk() reads none
        return index, disk

    def untracked(self) -> list[str]:
        """Files the index lacks, but for those under a folder the top .gitignore names."""
        index, disk = self.both()
        rules = disk.get('.gitignore', b'').decode().splitlines()
        below = any(path.endswith('/.gitignore') for path in {*index, *disk})
        if below or '.gitignore' in index.keys() - disk.keys() or not all(map(IGNORED_FOLDER.fullmatch, rules)):
            raise NotPlain('ignore rules')
        names, folders = {rule[:-1] for rule in rules}, {part for path in disk for part in path.split('/')[:-1]}
        if {name.lower() for name in names} & {part.lower() for part in folders - names}:
            raise NotPlain('an ignored name in another case')
        return _sorted(path for path in disk.keys() - index.keys() if names.isdisjoint(path.split('/')[:-1]))

    def disk(self) -> dict[str, bytes]:
        """Every file of the work tree with its content."""
        found: dict[str, bytes] = {}
        folders = [('', self.root)]
        while folders:
            before, folder = folders.pop()
            for item in os.scandir(folder):
                if not before and item.name == '.git':
                    continue
                self._plain(item.name)
                if len(item.path) > LONGEST_PATH:
                    raise NotPlain('a long path')
                info = item.stat(follow_symlinks=False)
                if item.is_symlink() or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise NotPlain('link')
                if item.is_dir():
                    folders.append((f'{before}{item.name}/', item.path))
                elif stat.S_ISREG(info.st_mode) and (os.name == 'nt' or not info.st_mode & 0o111):
                    with open(item.path, 'rb') as file:
                        found[before + item.name] = file.read()
                else:
                    raise NotPlain('no plain file')
        return found


def _sorted(paths: Any) -> list[str]:
    return sorted(paths, key=lambda path: path.encode('utf-8', 'surrogateescape'))


def _zero(rows: Any) -> str:
    return ''.join(f'{row}\0' for row in rows)


def _tracked(store: Store) -> list[str]:
    head, (index, disk) = store.tree(store.commit('HEAD')), store.both()
    rows = []
    for path in _sorted({*head, *index}):
        there = index.get(path)
        first = ' ' if there == head.get(path) else 'D' if there is None else 'A' if path not in head else 'M'
        same = there is None or path in disk and blob_id(disk[path]) == there.blob
        second = ' ' if same else 'M' if path in disk else 'D'
        if first + second != '  ':
            rows.append(f'{first}{second} {path}')
    return rows


def _status(store: Store) -> str:
    return _zero([*_tracked(store), *(f'?? {path}' for path in store.untracked())])


def _status_lines(store: Store) -> str:
    rows = _tracked(store)
    if {'A', 'D'} <= {row[0] for row in rows} or not all(PLAIN_NAME.fullmatch(row[3:]) for row in rows):
        raise NotPlain('a rename, or a name to quote')
    return ''.join(f'{row}\n' for row in rows)


def _is_ancestor(store: Store, old: str, new: str) -> str:
    """Only a yes, on a line without merges: no is an exit code."""
    old, sha = store.commit(old), store.commit(new)
    while sha != old:
        sha = store.parent(sha)
    return ''


def _objects(store: Store, data: bytes | None) -> bytes:
    out = b''
    for name in _paths(data, b'\n'):
        commit, colon, path = name.partition(':')
        entry = store.tree(store.commit(commit)).get(path)
        if not colon or entry is None:
            raise NotPlain('no such object')
        kind, content = store.object(entry.blob)
        out += f'{entry.blob} {kind} {len(content)}\n'.encode() + content + b'\n'
    return out


def _changed(store: Store, commit: str) -> str:
    old, (index, disk) = store.tree(store.commit(commit)), store.both()
    now = {path: Entry(entry.mode, blob_id(disk[path])) for path, entry in index.items() if path in disk}
    return _zero(path for path in _sorted({*old, *now}) if old.get(path) != now.get(path))


def _subjects(store: Store, start: str, end: str) -> str:
    """The commits of start..end on a line without merges."""
    seen, sha, last = [], store.commit(end), store.commit(start)
    while sha != last:
        subject = store.object(sha)[1].partition(b'\n\n')[2].split(b'\n\n')[0].rstrip()
        if b'\n' in subject or subject[:1].isspace():
            raise NotPlain('subject of two lines, or indented')
        seen.append(subject.decode() + '\n')
        sha = store.parent(sha)
    return ''.join(seen)


def _paths(data: bytes | None, end: bytes) -> list[str]:
    return [item.decode('utf-8', 'surrogateescape') for item in (data or b'').split(end) if item]


def _hashes(store: Store, data: bytes | None) -> str:
    rows = _paths(data, b'\n')
    if any(row[0] in '"/' or '\\' in row or '..' in row or row.endswith('\r') for row in rows):
        raise NotPlain('a path to unquote')
    store.disk()  # no attribute file, no link
    return ''.join(blob_id(Path(store.root, row).read_bytes()) + '\n' for row in rows)


def _attributes(store: Store, data: bytes | None, name: str) -> str:
    store.disk()
    store.index()
    return _zero(field for path in _paths(data, b'\0') for field in (path, name, 'unspecified'))


def _answer(store: Store, args: tuple[str, ...], data: bytes | None) -> str | bytes:
    if args == STATUS:
        return _status(store)
    match args:
        case ('rev-parse', '--show-toplevel'):
            return store.root.replace('\\', '/') + '\n'
        case ('rev-parse', '--path-format=absolute', '--git-common-dir'):
            return store.git.replace('\\', '/') + '\n'
        case ('rev-parse', '--abbrev-ref', 'HEAD'):
            store.commit('HEAD')
            return store.branch() + '\n'
        case ('rev-parse', 'HEAD') | ('rev-parse', '-q', '--verify', 'HEAD^{commit}'):
            return store.commit('HEAD') + '\n'
        case (('rev-parse', '--verify', '--quiet', '--end-of-options', word)
              | ('rev-parse', '--verify', '--quiet', word)) if word.endswith('^{commit}'):
            return store.commit(word.removesuffix('^{commit}')) + '\n'
        case ('ls-tree', '-r', '-z', '--full-tree', word):
            tree = store.tree(store.commit(word))
            return _zero(f'{entry.mode:o} blob {entry.blob}\t{path}' for path, entry in tree.items())
        case ('ls-files', '-v', '-s', '-z'):
            return _zero(f'H {entry.mode:o} {entry.blob} 0\t{path}' for path, entry in store.index().items())
        case ('ls-files', '-z'):
            return _zero(store.index())
        case ('ls-files', '-z', '--others', '--exclude-standard'):
            return _zero(store.untracked())
        case ('ls-files', '-z', '--cached', '--others', '--exclude-standard'):
            return _zero([*store.untracked(), *store.index()])
        case ('status', '--porcelain', '--untracked-files=no'):
            return _status_lines(store)
        case ('merge-base', '--is-ancestor', old, new):
            return _is_ancestor(store, old, new)
        case ('cat-file', '--batch'):
            return _objects(store, data)
        case ('diff', '--name-only', '-z', '--no-renames', word, '--'):
            return _changed(store, word)
        case ('log', '--format=%s', span) if span.count('..') == 1 and '...' not in span:
            return _subjects(store, *span.split('..'))
        case ('hash-object', '--stdin-paths'):
            return _hashes(store, data)
        case ('check-attr', '-z', '--stdin', ('filter' | 'linguist-generated') as name):
            return _attributes(store, data, name)
    raise NotPlain('question')


def answering(real: Callable[..., Any]) -> Callable[..., Any]:
    """git_start.git, answered here where the question and the repository are plain."""
    def git(folder: Path | str, *args: str, data: bytes | None = None, env: Any = None, tree: Any = None,
            **more: Any) -> subprocess.CompletedProcess[bytes]:
        asked = args[2:] if args[:2] == SKIPPED_OPTIONS else args
        mode = os.environ.get('SINTER_QUICK_GIT')
        try:
            _, verb, rest = git_start._split(args)
            if git_start._needs_word(verb, rest) and not more.get('own'):
                raise NotPlain('git_start refuses it')
            if more.get('seconds') is not None and more['seconds'] < 1:
                raise NotPlain('a limit real git may hit')
            if mode == 'off' or env is not None or tree is not None or not MOVES_GIT.isdisjoint(os.environ) \
                    or os.path.getsize(os.environ['GIT_CONFIG_GLOBAL']):
                raise NotPlain('asked otherwise')
            answer = _answer(Store(folder, real), asked, data)
            answer = answer.encode('utf-8', 'surrogateescape') if isinstance(answer, str) else answer
        except (NotPlain, OSError, KeyError, ValueError, IndexError, struct.error, zlib.error):
            return real(folder, *args, data=data, env=env, tree=tree, **more)
        if mode == 'check':
            told = real(folder, *args, data=data, **more)
            if (told.returncode, told.stdout) != (0, answer):
                wrong.append(f'git {asked}: exit {told.returncode} {told.stdout!r}, not {answer!r}')
        return subprocess.CompletedProcess(['git', *args], 0, answer, b'')
    return git
