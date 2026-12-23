"""An outside repository, read without a checkout: a bare clone without file contents, then only the contents asked for.

git runs with no configuration but the one given here, no login, no hook, no filter, no submodule and only over https.
What it answers is outside data: refusals name the step, never git's own message, which can hold the server's text.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Iterable, NamedTuple
from urllib.parse import urlsplit

from sinterlib import process
from sinterlib.config import Refusal
from sinterlib.outside_archive import MAX_DOWNLOAD, MAX_FILES, MAX_UNPACKED

STEP_SECONDS = 300
POLL_SECONDS = 0.25
FIXTURE_CONFIG: tuple[str, ...] = ()  # a test lets file: through here and points an address at a local repository
ADDRESS = re.compile(r'https://[A-Za-z0-9.-]+(?::\d+)?(?:/[A-Za-z0-9._~-]+)+/?')
COMMIT = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')
REVERTED = re.compile(r'\bThis reverts commit ([0-9a-f]{7,64})\b')
HEAD = 'refs/batch/head'
SUBMODULE = '160000'
EXECUTABLE_MODE = '100755'
LINK_MODES = ('120000', SUBMODULE)  # a symbolic link's content is where it points, a submodule's number is a commit
OUTSIDE_VARIABLES = ('GIT_', 'GCM_', 'SSH_', 'XDG_')  # may name a login, a configuration or another repository
CONFIG = (
    'credential.helper=', f'core.hooksPath={os.devnull}', f'core.attributesFile={os.devnull}', 'core.fsmonitor=false',
    'core.longpaths=true', 'protocol.allow=never', 'protocol.https.allow=always', 'fetch.recurseSubmodules=false',
    'submodule.recurse=false', 'gc.auto=0', 'maintenance.auto=false', 'log.showSignature=false', 'core.autocrlf=false')

_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)  # by clone: plugins share one
_open: dict[str, Repository] = {}  # by clone; a batch's folder is new, so none is ever another batch's


class File(NamedTuple):
    mode: str
    blob: str


def _environment(home: Path) -> dict[str, str]:
    """`home`: an empty folder, so that no login file of the user's is read either."""
    kept = {name: value for name, value in os.environ.items() if not name.upper().startswith(OUTSIDE_VARIABLES)}
    return {**kept, **process.NO_PROMPT_ENV, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_ATTR_NOSYSTEM': '1', 'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_NO_LAZY_FETCH': '1', 'HOME': str(home),
            'USERPROFILE': str(home)}


def _size(folder: Path) -> int:
    total = 0
    for path in folder.rglob('*'):
        try:
            total += path.stat().st_size
        except OSError:
            pass  # git renames its temp files meanwhile
    return total


def _git(work: Path, args: list[str], given: bytes = b'', allowed: tuple[int, ...] = (0,), growing: Path | None = None,
         failure: str = '') -> tuple[int, bytes]:
    """Exit code and output of one git command, ended at a time, output or download limit."""
    home = work / 'home'
    home.mkdir(parents=True, exist_ok=True)
    settings = [part for entry in CONFIG for part in ('-c', entry)]
    command = ['git', *settings, *FIXTURE_CONFIG, *args]
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as standard_in:
        standard_in.write(given)
        standard_in.seek(0)
        try:
            running = subprocess.Popen(command, stdin=standard_in, stdout=out, stderr=subprocess.DEVNULL, cwd=work,
                                       env=_environment(home), **process.tree_popen_kwargs())
        except (OSError, ValueError, subprocess.SubprocessError):
            raise Refusal('git did not start') from None
        end = time.monotonic() + STEP_SECONDS
        code = None
        try:
            while code is None:
                try:
                    code = running.wait(timeout=POLL_SECONDS)
                except subprocess.TimeoutExpired:
                    if time.monotonic() > end:
                        raise Refusal(f'git took over {STEP_SECONDS} s') from None
                    if os.fstat(out.fileno()).st_size > MAX_UNPACKED:
                        raise Refusal(f'over {MAX_UNPACKED // 1_000_000} MB unpacked') from None
                    if growing and _size(growing) > MAX_DOWNLOAD:
                        raise Refusal(f'a repository over {MAX_DOWNLOAD // 1_000_000} MB') from None
        finally:
            if code is None:
                process.kill_tree(running)
        if code not in allowed:
            raise Refusal(failure or 'git could not read the repository')
        out.seek(0)
        return code, out.read(MAX_UNPACKED + MAX_FILES * 100)


class Repository:
    """A bare clone whose names are ours: upstream's branch and tag names never become files."""

    def __init__(self, work: Path, url: str, folder: Path):
        self.work, self.url, self.folder = work, url, folder
        self._present: set[str] = set()
        self._files: dict[str, dict[str, File]] = {}
        self._head = ''

    def _run(self, *args: str, given: bytes = b'', allowed: tuple[int, ...] = (0,)) -> tuple[int, bytes]:
        return _git(self.work, ['--git-dir', str(self.folder), *args], given, allowed)

    def fetch(self, wanted: list[str], given: bytes = b'') -> None:
        host = urlsplit(self.url).hostname
        # Files asked for by number: say nothing of the commits here, or the server takes their files as sent.
        quiet = ['-c', 'fetch.negotiationAlgorithm=noop'] if given else []
        _git(self.work, [*quiet, '--git-dir', str(self.folder), 'fetch', '--quiet', '--no-tags', '--no-write-fetch-head',
                         '--filter=blob:none', *(['--stdin'] if given else []), 'upstream', *wanted], given,
             growing=self.folder, failure=f'could not reach {host}')

    def has(self, commit: str) -> bool:
        if commit not in self._present and COMMIT.fullmatch(commit) and \
                self._run('cat-file', '-e', f'{commit}^{{commit}}', allowed=(0, 1, 128))[0] == 0:
            self._present.add(commit)
        return commit in self._present

    def bring(self, commit: str) -> bool:
        """Whether the commit is here, asked for by its number when the head's history does not hold it."""
        if not COMMIT.fullmatch(commit):
            return False
        with _locks[str(self.folder)]:
            if not self.has(commit):
                try:
                    self.fetch([f'+{commit}:refs/batch/{commit}'])
                except Refusal:
                    return False
        return self.has(commit)

    def head(self) -> str:
        self._head = self._head or self._run('rev-parse', '--verify', f'{HEAD}^{{commit}}')[1].decode('ascii').strip()
        return self._head

    def last_change(self, folder: str) -> str:
        found = self._run('log', '-1', '--format=%H', HEAD, '--', f':(literal){folder}')[1].decode('ascii').strip()
        if not COMMIT.fullmatch(found):
            raise Refusal('its folder is not in the repository')
        return found

    def is_ancestor(self, older: str, newer: str) -> bool:
        return older == newer or self._run('merge-base', '--is-ancestor', older, newer, allowed=(0, 1))[0] == 0

    def files(self, commit: str) -> dict[str, File]:
        """Every path of the commit's own list, an export-ignore one too. A name that is no UTF-8 keeps its odd bytes
        as lone surrogates, which no safe name holds."""
        if commit in self._files:
            return self._files[commit]
        found: dict[str, File] = {}
        entries = self._run('ls-tree', '-r', '-z', '--full-tree', commit)[1].split(b'\0')
        if len(entries) > MAX_FILES:
            raise Refusal(f'over {MAX_FILES} files in the repository')
        for entry in filter(None, entries):
            about, _, name = entry.partition(b'\t')
            mode, _, blob = about.decode('ascii').split()
            found[name.decode('utf-8', 'surrogateescape')] = File(mode, blob)
        self._files[commit] = found
        return found

    def subjects(self, older: str, newer: str, paths: Iterable[str], limit: int) -> tuple[str, ...]:
        """Newest first, of the commits after `older` that touch `paths`."""
        out = self._run('log', '-z', '--no-color', f'--max-count={limit}', '--format=%s', f'{older}..{newer}', '--',
                        *_pathspecs(paths))[1]
        return tuple(line.decode('utf-8', 'replace') for line in out.split(b'\0') if line)

    def reverted(self, older: str, newer: str, paths: Iterable[str]) -> set[str]:
        """The commits, as far as named, that later messages say they take back."""
        out = self._run('log', '-z', '--no-color', '--format=%b', f'{older}..{newer}', '--', *_pathspecs(paths))[1]
        return set(REVERTED.findall(out.decode('utf-8', 'replace')))

    def commits(self, older: str, newer: str) -> list[str]:
        return self._run('rev-list', f'{older}..{newer}')[1].decode('ascii').split()

    def contents(self, blobs: Iterable[str]) -> dict[str, bytes]:
        """The files' bytes; the missing ones come in one request, their sizes are known before any is read."""
        wanted = sorted(set(blobs))
        if not wanted:
            return {}
        with _locks[str(self.folder)]:
            missing = [name for name, size in self._sizes(wanted).items() if size is None]
            if missing:
                self.fetch([], ('\n'.join(missing) + '\n').encode('ascii'))
        sizes = self._sizes(wanted)
        if None in sizes.values():
            raise Refusal('a file of the repository could not be fetched')
        if sum(sizes.values()) > MAX_UNPACKED:
            raise Refusal(f'over {MAX_UNPACKED // 1_000_000} MB of changed files')
        out = self._run('cat-file', '--batch', given=('\n'.join(wanted) + '\n').encode('ascii'))[1]
        found, place = {}, 0
        for name in wanted:
            start = out.index(b'\n', place) + 1
            if out[place:start] != f'{name} blob {sizes[name]}\n'.encode('ascii'):
                raise Refusal('git gave another file than asked for')
            place = start + sizes[name] + 1
            found[name] = out[start:place - 1]
        return found

    def _sizes(self, blobs: list[str]) -> dict[str, int | None]:
        out = self._run('cat-file', '--batch-check=%(objectname) %(objectsize)', given='\n'.join(blobs).encode('ascii'))[1]
        answers = (line.split() for line in out.decode('ascii').splitlines())
        return {name: int(size) if size.isdigit() else None for name, size in answers}


def _pathspecs(paths: Iterable[str]) -> list[str]:
    return [f':(top,icase){path}' for path in paths]


def repository(work: Path, url: str) -> Repository:
    """The clone of `url` for this batch, made once; its head = refs/batch/head."""
    if not ADDRESS.fullmatch(url) or '/..' in url or '/.git/' in url:
        raise Refusal('not an address a repository is fetched from')
    folder = work / f'{hashlib.sha256(url.encode()).hexdigest()[:16]}.git'
    with _locks[str(folder)]:
        if str(folder) not in _open:
            found = Repository(work, url, folder)
            _git(work, ['init', '--quiet', '--bare', '--template=', str(folder)])
            follows = 'initial' if urlsplit(url).hostname == 'github.com' else 'false'  # there a move is looked up
            with open(folder / 'config', 'a', encoding='ascii', newline='\n') as config:  # ADDRESS lets no quote through
                config.write(f'[remote "upstream"]\n\turl = {url}\n\tpromisor = true\n\tpartialclonefilter = blob:none\n'
                             f'[http]\n\tfollowRedirects = {follows}\n')
            found.fetch([f'+HEAD:{HEAD}'])
            _open[str(folder)] = found
        return _open[str(folder)]


def text_diffs(work: Path, pairs: list[tuple[str, str]], around: int) -> list[list[str]]:
    """Per pair of texts its unified diff's lines with `around` lines of context, by git: difflib has no bound on hostile
    text. A lone CR ends a line and stays in it: one put in place of a line end is a difference."""
    if not pairs:
        return []
    with tempfile.TemporaryDirectory(dir=work) as made:
        for side in (0, 1):
            folder = Path(made, 'ab'[side])
            folder.mkdir()
            for number, pair in enumerate(pairs):
                text = pair[side].replace('\r', '\r\n')
                text += '\n' if text and not text.endswith('\n') else ''
                (folder / f'{number}.txt').write_bytes(text.encode('utf-8', 'replace'))
        out = _git(Path(made), ['diff', '--no-index', '--no-color', '--no-ext-diff', '--no-textconv', '--no-renames', '--text',
                                f'-U{around}', '--no-prefix', 'a', 'b'], allowed=(0, 1))[1]
    diffs: list[list[str]] = [[] for _ in pairs]
    number, inside = 0, False
    for line in out.decode('utf-8', 'replace').split('\n'):
        if line.startswith('diff --git '):  # a text line has a mark before it
            number, inside = int(line.rsplit('/', 1)[1].removesuffix('.txt')), False
        elif line.startswith('@@ '):
            inside = True
            diffs[number].append(line[:line.index(' @@', 3) + 3])  # after it git quotes a line of the text
        elif inside and line:
            diffs[number].append(line)
    return diffs
