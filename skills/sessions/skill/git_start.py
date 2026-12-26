"""One way to start git. Each part that stands alone holds this file, word for word (tests/test_git_start.py
keeps them equal; tests/test_repo_scans.py finds a git started another way).

What a folder's own config, hooks and attributes name, git runs. So a verb that only reads starts with all of that
off. Any other needs the caller's word on whose folder it is, but for a few named ones: `tree=Tree(main, folder)`,
judged by the main tree's record, or `own=True`. Left on: the filters the main tree's config names, in `status` and
`diff` (git-crypt and a local git-lfs need them), and the files a config names to be read (`include.path`)."""
from __future__ import annotations

import collections
import functools
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

# Start nothing (a console host and Git for Windows' wrapper are two thirds of such a start): straight, no console.
QUESTIONS = frozenset(('rev-parse', 'rev-list', 'merge-base', 'ls-files', 'ls-tree', 'cat-file', 'show-ref',
                       'for-each-ref', 'symbolic-ref', 'check-attr', 'check-ignore', 'log', 'show', 'diff-tree',
                       'patch-id', 'version'))
SHOWS_CHANGES = frozenset(('log', 'show', 'diff-tree', 'diff', 'diff-index', 'diff-files'))
READS = QUESTIONS | SHOWS_CHANGES | {'status', 'blame', 'archive', 'merge-tree', 'hash-object', 'grep', 'describe',
                                  'cherry'}
# Need no word on whose folder it is, in these forms alone: a branch or a tag made or gone runs a hook, an editor, gpg;
# fetch and push run what the folder's `remote` names.
FREE = {'worktree': ('list', 'prune'), 'config': ('--get', '--get-all', '--get-regexp', '--list'),
        'branch': ('--list',), 'tag': ('--list',), 'reflog': ('show', 'exists'), 'stash': ('list',)}
LISTS = frozenset(('branch', 'tag', 'reflog', 'stash'))  # these forms of theirs read commits
NOWHERE = os.path.abspath(__file__) + '/none'  # under a file: nothing can lie there
OFF = ('core.fsmonitor=false', f'core.hooksPath={NOWHERE}',
       *(f'{part}={NOWHERE}' for part in ('gpg.program', 'gpg.ssh.program', 'gpg.x509.program')),
       'log.showSignature=false', 'format.pretty=medium', 'log.diffMerges=separate', 'diff.submodule=short',
       'status.submoduleSummary=false', 'i18n.logOutputEncoding=UTF-8',
       'core.commitGraph=false')  # `objects/info/commit-graph` too gives a commit other parents, unchecked
# NO_LAZY_FETCH: an object a partial clone lacks is fetched by a program its config names; ALLOW_PROTOCOL: for a git
# that does not know the first. GRAFT_FILE, NO_REPLACE: `.git/info/grafts` and `refs/replace` give a commit parents it
# does not have.
QUIET = {'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': '', 'GIT_OPTIONAL_LOCKS': '0', 'GIT_GRAFT_FILE': NOWHERE,
         'GIT_NO_REPLACE_OBJECTS': '1'}
# Set inside a git hook: they lead away from the folder asked about.
LEADING_AWAY = frozenset(('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
                          'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_ATTR_SOURCE', 'GIT_EXTERNAL_DIFF',
                          'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS'))
# Each starts a program again: a filter, a signature check, a merge driver. Git takes a shortened option too.
NEVER = ('--filters', '--textconv', '--batch-command', '--ext-diff', '--show-signature', '--remerge-diff',
         '--submodule', '--alternate-refs', '--open-files-in-pager', '--diff-merges=remerge', '--diff-merges=r')
WRITES = '--output'  # a file, over whatever is there
OTHERS = frozenset(('--filter', '--text', '--batch'))  # whole options of their own, not one of those cut short
SIGNATURE = re.compile(r'%G|%\(\*?signature')
# A name git does not know is the config's to define (`pretty.<name>`), a signature check in it too.
FORMATS = frozenset(('oneline', 'short', 'medium', 'full', 'fuller', 'reference', 'email', 'mboxrd', 'raw'))
DETACHED_PROCESS, CREATE_NO_WINDOW = 0x00000008, getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # 0: not on Windows

starts: collections.Counter[str] = collections.Counter()  # verb -> programs started; tests and measuring read it


class NoRecord(OSError):
    """The main tree has no record of this folder as its worktree, or one that is not plain: nothing was started."""


@dataclass(frozen=True)
class Tree:
    """`folder`, the main tree itself or a worktree of it. Git runs by the record in the main tree: what the folder's
    own `.git` says is never read, whoever can write there."""
    main: Path | str
    folder: Path | str

    def place(self) -> tuple[list[str], dict[str, str]]:
        """Git's options and environment for it; `NoRecord`."""
        main, folder = _same(self.main), _same(self.folder)
        store = os.path.join(os.path.abspath(self.main), '.git')
        if os.path.islink(store) or _is_junction(store) or not os.path.isdir(store):
            raise NoRecord(f'{self.main} is no main work tree')
        if main == folder:
            return [f'--git-dir={store}', f'--work-tree={os.path.abspath(self.folder)}'], {}
        if _has_worktree_config(store):  # then git reads a config from the record, put there at any moment
            raise NoRecord(f'{self.main} has extensions.worktreeConfig on')
        record = self.record()
        # The record itself is the worktree's chat's to write. COMMON_DIR settles which config is read; git finds the
        # branches by the file all the same.
        if os.path.lexists(os.path.join(record, 'config.worktree')) or _common_of(record) != _same(store):
            raise NoRecord(f'the record of {self.folder} names a config or a store of its own')
        return [f'--git-dir={record}', f'--work-tree={os.path.abspath(self.folder)}'], {'GIT_COMMON_DIR': store}

    def record(self) -> str:
        """The one record that names the folder; `NoRecord`. A second one, in any form, is another chat's word: git
        reads that file more strictly, and would delete by the record this passed over."""
        folder, naming = _same(self.folder), []
        records = os.path.join(os.path.abspath(self.main), '.git', 'worktrees')
        for name in os.listdir(records) if os.path.isdir(records) else ():
            record = os.path.join(records, name)
            try:
                with open(os.path.join(record, 'gitdir'), encoding='utf-8', errors='surrogateescape') as held:
                    told = os.path.join(record, held.read().strip().rstrip('/\\'))
                if _is_share(told) and not _is_share(_same(self.main)):
                    continue
                is_plain = os.path.basename(told) == '.git'
                if folder == _same(os.path.dirname(told)) or not is_plain and folder == _same(told):
                    naming.append((record, is_plain))
            except (OSError, ValueError):  # ValueError: a null byte in the path
                continue
        if len(naming) > 1:
            raise NoRecord(f'{len(naming)} records of {self.main} name {self.folder}')
        if not naming or not naming[0][1]:
            raise NoRecord(f'{self.folder} is no worktree of {self.main}')
        return naming[0][0]


@dataclass(frozen=True)
class Place:
    """The folder's own word, all three: whoever writes or deletes by them checks first that they are what it meant."""
    top: Path     # --show-toplevel
    common: Path  # --git-common-dir: the main tree's store
    own: Path     # --absolute-git-dir: this work tree's own part


def _same(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _is_share(path: str) -> bool:
    """`//host/...`: to look at it, Windows signs in there."""
    return sys.platform == 'win32' and path.replace('\\', '/').startswith('//')


def _has_worktree_config(store: str) -> bool:
    config = os.path.join(store, 'config')
    with open(config, encoding='utf-8', errors='replace') as held:
        if 'worktreeconfig' not in held.read().lower():
            return False
    said = git(store, 'config', '--get', '--type=bool', '--file', config, 'extensions.worktreeConfig')
    return said.returncode != 1 and said.stdout.strip() != b'false'  # 1: not set, the word is a branch's name


def _common_of(record: str) -> str | None:
    try:
        with open(os.path.join(record, 'commondir'), encoding='utf-8', errors='surrogateescape') as held:
            told = os.path.join(record, held.read().rstrip('\r\n'))
            return None if _is_share(told) and not _is_share(_same(record)) else _same(told)
    except OSError:
        return None


def holds_another(tree: Tree, seconds: float | None = 60, env: Mapping[str, str] | None = None) -> bool:
    """A submodule with something in its folder: `status` with `tree` is silent about work in there. `git worktree add`
    leaves the folder empty. True too when it cannot be read."""
    held = git(tree.folder, 'ls-files', '-s', '-z', seconds=seconds, env=env, tree=tree)
    if held.returncode:
        return True
    for row in held.stdout.split(b'\0'):
        if row.startswith(b'160000 '):
            try:
                if os.listdir(os.path.join(os.path.abspath(tree.folder), os.fsdecode(row.partition(b'\t')[2]))):
                    return True
            except FileNotFoundError:
                continue
            except OSError:
                return True
    return False


def _is_junction(path: str) -> bool:  # os.path.isjunction: Python 3.12
    try:
        return bool(getattr(os.lstat(path), 'st_file_attributes', 0) & 0x400)
    except OSError:
        return False


def find_program(name: str, path: str | None = None) -> str | None:
    """shutil.which, less the starting folder: a program there is the project's, never the user's. Python 3.10 and 3.11
    on Windows put `.` first on a PATH without it, whatever the environment says; so it goes last, and a hit there is
    none. A name with a folder part is the caller's own choice."""
    if os.path.dirname(name):
        return shutil.which(name, path=path)
    entries = (os.environ.get('PATH', os.defpath) if path is None else path).split(os.pathsep)
    others = [entry for entry in entries if os.path.normpath(entry) != os.curdir]  # an empty entry is that folder too
    found = shutil.which(name, path=os.pathsep.join([*others, os.curdir]))
    return None if found is None or os.path.normpath(os.path.dirname(found)) == os.curdir else found


@functools.lru_cache(maxsize=8)
def _programs(path: str | None) -> tuple[str, str, bool]:
    """(git as found, git itself, whether that is sure). Git for Windows puts a wrapper on PATH, `<Git>/cmd` or
    `<Git>/bin`: it sets the PATH that hooks and ssh need, starts the real git and waits. A question needs none of
    that."""
    # a git.cmd first on PATH would hand every argument to a shell
    found = find_program('git.exe' if sys.platform == 'win32' else 'git', path)
    if found is None:
        raise FileNotFoundError('git is not on PATH')
    found = os.path.abspath(found)
    folder = Path(found).parent
    builds = ('mingw64', 'clangarm64', 'mingw32')
    if sys.platform == 'win32' and folder.name.lower() in ('cmd', 'bin') and folder.parent.name.lower() not in builds:
        for build in builds:
            real = folder.parent / build / 'bin' / 'git.exe'
            if real.is_file():
                return found, str(real), True
    return found, found, folder.parent.name.lower() in builds


def _split(args: Sequence[str]) -> tuple[list[str], str, list[str]]:
    """(options before the verb, the verb, the rest)."""
    at = 0
    while at < len(args) and args[at].startswith('-'):
        if args[at] not in ('-c', '--literal-pathspecs', '--no-optional-locks', '--no-pager'):
            raise ValueError(f'git {args[at]}: not before the verb here')
        at += 2 if args[at] == '-c' else 1
    if at >= len(args):
        raise ValueError('git: no verb')
    return list(args[:at]), args[at], list(args[at + 1:])


def _needs_word(verb: str, rest: Sequence[str]) -> bool:
    """Whether git may put a file of the work tree through a filter, or run a hook or a merge driver."""
    options = rest[:rest.index('--')] if '--' in rest else rest
    if verb == 'ls-files':
        return any(re.fullmatch(r'-[a-zA-Z]*m[a-zA-Z]*|--mod.*|--rec.*', word) for word in options)
    if verb == 'symbolic-ref':  # with two names it writes
        return len([word for word in options if not word.startswith('-')]) > 1 or bool({'-d', '--delete'} & {*options})
    if verb in QUESTIONS:
        return False
    if verb == 'hash-object':
        return '--no-filters' not in options and ('--stdin' not in options or any('--pa' in word for word in options))
    if verb == 'describe':
        return any(word.startswith(('--d', '--b')) for word in options)
    if verb in ('diff-index', 'diff-files'):  # a file as new as the index is read, whatever the options
        return '--cached' not in options
    if verb == 'diff' and '--no-index' not in options:
        named = [word for word in options if not word.startswith('-')]
        # without `--` a word may be a path, one with `..` too
        return not ({'--cached', '--staged'} & {*options}
                    or '--' in rest and (len(named) == 2 or len(named) == 1 and '..' in named[0]))
    return not rest or rest[0] not in FREE.get(verb, ())


def _is_refused(rest: Sequence[str]) -> bool:
    for word in rest[:rest.index('--')] if '--' in rest else rest:
        name, _, value = word.partition('=')
        if SIGNATURE.search(word) or word.startswith('-O') or word.startswith('--') and word not in OTHERS and any(
                never.startswith(word) or word.startswith(never) for never in NEVER if len(word) > 3):
            return True
        if len(name) > 3 and WRITES.startswith(name):
            return True
        if name in ('--format', '--pretty') and value and '%' not in value and value not in FORMATS:
            return True
    return False


def git(folder: Path | str, *args: str, data: bytes | None = None, seconds: float | None = 60,
        env: Mapping[str, str] | None = None, tree: Tree | None = None,
        own: bool = False) -> subprocess.CompletedProcess[bytes]:
    """Runs git in `folder`; its exit code is the caller's to read. `env`: the whole environment. `seconds=None`: no
    limit, for what must not be killed half done. `OSError` (no git, no folder, `NoRecord`) and
    `subprocess.TimeoutExpired` pass through. `own`: the caller runs this folder's code anyway, or a person chose it; a
    folder another chat can write is never that. `ValueError`: a call that needs `tree` or `own` and has neither.
    Without `env` what git sets for a hook is dropped (LEADING_AWAY): code that judges the commit being made passes
    `env=os.environ`, or it reads another index. With `tree` status and diff do not see edits inside a submodule: its
    config would count. `worktree remove` runs in the main tree with `tree` = the one to go; without `--force` git looks
    inside it by the folder's word, so ask `status` first, then force."""
    before, verb, rest = _split(args)
    asks_more = _needs_word(verb, rest)
    reads = verb in READS and not (verb == 'symbolic-ref' and asks_more) or verb in LISTS and not asks_more
    options, extra = (tree.place() if tree else ([], {}))
    if asks_more and not tree and not own:
        raise ValueError(f'git {verb} can run what the folder names: say whose it is, tree= or own=')
    if tree and verb == 'worktree':
        if '--force' not in rest:
            raise ValueError('git worktree remove: ask status first, then --force')
        named = [_same(os.path.join(folder, word)) for word in rest[1:] if not word.startswith('-')]
        if rest[0] != 'remove' or named != [_same(tree.folder)] or _same(folder) != _same(tree.main):
            raise ValueError('git worktree with tree=: only remove, of that folder, in its main tree')
        if holds_another(tree, seconds, env):  # git without --force refuses such a one too
            raise NoRecord(f'{tree.folder} holds another repository: work in it is not seen here')
        record = options[0].partition('=')[2]
        try:  # a submodule taken out of the index leaves its git folder, and the commits in it, there
            is_left = 'modules' in os.listdir(record)
        except OSError as error:
            raise NoRecord(f'the record of {tree.folder} cannot be read ({error})') from error
        if is_left:
            raise NoRecord(f'the record of {tree.folder} holds the git folder of a submodule')
        options, extra = [], {}
    around = {key: value for key, value in (os.environ if env is None else env).items()
              if env is not None or key.upper() not in LEADING_AWAY}
    if reads:
        if _is_refused(rest):
            raise ValueError(f'git {verb}: an option that starts a program the folder names, or writes a file')
        options += [part for setting in OFF for part in ('-c', setting)]
        extra = {**extra, **QUIET}
        at = 1 if rest[:1] in (['show'], ['list']) and verb in LISTS else 0  # both are `log`, with its options
        rest = [*rest[:at], *(('--no-ext-diff', '--no-textconv') if at or verb in SHOWS_CHANGES else
                              ('--no-textconv',) if verb == 'blame' else ()),
                *(('--ignore-submodules=dirty',) if verb in ('status', 'diff') and not own else ()), *rest[at:]]
    question = reads and verb in QUESTIONS and not asks_more
    path = next((value for key, value in around.items() if key.upper() == 'PATH'), None) if env is not None else None
    how: dict[str, Any] = {'input': data} if data is not None else {'stdin': subprocess.DEVNULL}
    found, itself, sure = _programs(path or os.environ.get('PATH'))
    if sys.platform == 'win32':  # without a console what a launcher, a hook or a filter starts would open a window
        how['creationflags'] = DETACHED_PROCESS if question and sure else CREATE_NO_WINDOW
    starts[verb] += 1
    return subprocess.run([itself if question else found, *before, *options, verb, *rest], cwd=folder,
                          capture_output=True, timeout=seconds, env={**around, **extra}, **how)


def text(folder: Path | str, *args: str, **more: Any) -> str | None:
    """What git prints, less the last line end; None: exit not 0, or it could not be started."""
    try:
        done = git(folder, *args, **more)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode('utf-8', 'replace').rstrip('\r\n') if done.returncode == 0 else None


_places: dict[str, Place] = {}


def place(folder: Path | str) -> Place | None:
    """Where `folder`'s repository is: one start, kept for the process. None: no work tree, or one whose config says it
    lies elsewhere. A command that makes or removes repositories calls `forget_places()` after. Branch, HEAD, index and
    status are never kept."""
    key = os.path.abspath(folder)
    if key not in _places:
        told = text(folder, 'rev-parse', '--show-toplevel', '--git-common-dir', '--absolute-git-dir')
        lines = told.splitlines() if told else []
        if len(lines) != 3:
            return None
        top, common, own = (Path(os.path.realpath(os.path.join(os.path.realpath(folder), line))) for line in lines)
        inside, over = _same(folder), _same(top)
        if inside != over and not inside.startswith(over.rstrip(os.sep) + os.sep):
            return None
        _places[key] = Place(top, common, own)
    return _places[key]


def forget_places() -> None:
    _places.clear()
