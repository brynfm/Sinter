"""Which commits a push adds, by what the push address itself holds. Tracking refs (`refs/remotes/*`) are never
believed: one can name a commit that server lacks (branch deleted there; fetch and push addresses differ), and a scan
that trusts it lets that commit through unread. Stdlib and git_start only: prepush_scan runs outside the skill's
imports."""
from __future__ import annotations

import enum
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final

import git_start

_DROPPED = ('GIT_EXTERNAL_DIFF', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR')
_OBJECT_ID = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')  # anything else on rev-list's stdin could be an option
# What a push sends, never what the repository shows in its place: no stand-in commit, no parent it does not have.
AS_SENT = {'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_GRAFT_FILE': os.path.abspath(__file__) + '/none'}  # under a file: never there
SHALLOW = ('this is a shallow clone: the commits it leaves out cannot be checked. Run `git fetch --unshallow`, then push '
           'again. Still refused: `.git/shallow` names a commit the server does not have.')
ASK_SECONDS = 60  # a person may have a passphrase to type
NO_ANSWER = 'pre-push scan: the server could not be asked what it has already: every commit it may lack is scanned.'


class NotGiven(enum.Enum):
    """The caller never asked the push address. Not None: None = asked, no answer -> every commit."""
    HELD = enum.auto()


NOT_GIVEN: Final = NotGiven.HELD
Held = Sequence[str] | None


class RangeUnknown(Exception):
    pass


def commits_lacking(root: Path | None, sha: str, held: Held) -> list[str]:
    """Commits reachable from `sha` and from none of `held` (object ids the push address named). An id unknown here,
    or that peels to no commit, subtracts nothing. None or empty -> every commit of `sha`. git failing raises, and a
    shallow clone: any commit can be named in its `.git/shallow` to hide those before it."""
    if not _OBJECT_ID.fullmatch(sha):
        raise RangeUnknown(f'not an object id: {sha!r}')
    if _git(root, 'rev-parse', '--is-shallow-repository', given=()).strip() == 'true':
        raise RangeUnknown(SHALLOW)
    lines = [sha, *(f'^{commit}' for commit in _commits_here(root, held or ()))]
    return _git(root, 'rev-list', '--stdin', given=lines).split()


class PushAddress:
    """What the server a push goes to lacks, for a scan of git's pre-push input `lines`."""

    def __init__(self, root: Path, address: str, lines: Sequence[str], held: Held | NotGiven = NOT_GIVEN) -> None:
        """`held`: the ids a caller had from that server; they alone count then, and it is not asked here."""
        self._root, self._address, self._held = root, address, held
        # Each ref's old value comes from the server itself, in the push under way
        self._old = [fields[3] for line in lines if held is NOT_GIVEN and len(fields := line.split()) == 4]
        self._known: list[str] | None = None  # the commits here among what it holds: looked up once for all refs

    def lacks(self, sha: str) -> list[str]:
        """The server is asked at most once a push, and only when a tracking ref holds one of the commits: else all are
        scanned, so a clone without tracking refs scans more than it must."""
        if self._held is NOT_GIVEN:
            new = commits_lacking(self._root, sha, self._old)
            if not self._is_tracked(sha, new):
                return new
            self._held = held_by(self._root, self._address)
            if self._held is None:
                print(NO_ANSWER, file=sys.stderr, flush=True)
        if self._known is None:
            self._known = _commits_here(self._root, [*self._old, *(self._held or ())])
        return commits_lacking(self._root, sha, self._known)

    def _is_tracked(self, sha: str, commits: Sequence[str]) -> bool:
        untracked = set(_git(self._root, 'rev-list', sha, '--not', '--remotes', given=()).split())
        return any(commit not in untracked for commit in commits)


def held_by(root: Path, address: str) -> Held:
    """Every id the branches and tags of the server at `address` have (its other refs can be very many); None: no
    answer. git keeps the user's terminal, to ask for a passphrase as the push did."""
    def asked(*args: str) -> list[bytes]:
        # Not by git_start: a pipe that a left-over ssh holds open would outlast the limit, and ssh may ask on stderr
        with tempfile.TemporaryFile() as answer:
            subprocess.run(['git', 'ls-remote', *args, '--', address], cwd=root, env=_environment(), stdout=answer,
                           stdin=subprocess.DEVNULL, timeout=ASK_SECONDS, check=True)
            answer.seek(0)
            return answer.read().splitlines()
    try:
        # Another name than the address itself: `url.*.insteadOf` would send the question on to another server
        if not address or asked('--get-url') != [os.fsencode(address)]:
            return None
        return [line.split(b'\t')[0].decode('ascii', 'replace') for line in asked('--heads', '--tags')]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _commits_here(root: Path | None, ids: Sequence[str]) -> list[str]:
    """Each id's commit in this repository, a tag peeled."""
    asked = [f'{name}^{{commit}}' for name in dict.fromkeys(ids) if _OBJECT_ID.fullmatch(name)]
    if not asked:
        return []
    answers = _git(root, 'cat-file', '--batch-check=%(objectname)', given=asked).splitlines()
    return [answer for answer in answers if _OBJECT_ID.fullmatch(answer)]  # else `<name> missing`


PARTIAL = ('; this partial clone lacks files, and a check fetches none. Once, in the repository: `git config --unset '
           'remote.{remote}.partialclonefilter`, then `git fetch --refetch --no-filter {remote}`; then again')


def lacks_files(root: Path | None) -> str:
    """What to add to a git failure: git_start fetches no object, so a partial clone's owner must. The filter goes
    first, or the next fetch leaves files out again."""
    said = git_start.text(root or Path(), 'config', '--get-regexp', '--name-only', r'^remote\..*\.promisor$') or ''
    names = [key.removeprefix('remote.').removesuffix('.promisor') for key in said.splitlines()]
    plain = next((name for name in names if re.fullmatch(r'[\w./-]+', name) and name[0] != '-'), '<remote>')
    return PARTIAL.format(remote=plain) if names else ''


def _environment() -> dict[str, str]:
    """The scans' own: the folder alone decides the repository, commits are read as sent, and a partial clone does
    not fetch each id it lacks, one connection apiece."""
    kept = {key: value for key, value in os.environ.items() if key.upper() not in _DROPPED}
    return {**kept, **AS_SENT, 'GIT_NO_LAZY_FETCH': '1'}


def _git(root: Path | None, *args: str, given: Sequence[str]) -> str:
    try:
        done = git_start.git(root or Path(), *args, data='\n'.join([*given, '']).encode('ascii'), seconds=None,
                             env=_environment())
    except OSError as error:
        raise RangeUnknown(f'git did not start: {error}') from error
    if done.returncode != 0:
        raise RangeUnknown(f'git {args[0]} failed: {done.stderr.decode("utf-8", "replace").strip()}')
    return done.stdout.decode('ascii', 'replace')
