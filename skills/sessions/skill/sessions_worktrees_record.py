"""What git's own record of a worktree (`.git/worktrees/<name>`) alone holds: it goes with the worktree, and with the
entry of one whose folder is missing, without a word from git. Every cleaner asks here (sessions_worktrees, _one, by
_holds the others, hooks/worktree-remove.py). Part of sessions.py, one module per area."""
from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable, Sequence
from pathlib import Path

import git_start
from sessions_worktrees import COMMIT_ID, Entry, _amended, _failed, _git, _listed, _real

OWN_REFS = ('refs/worktree', 'refs/bisect', 'refs/rewritten')
PUT_ASIDE = ('MERGE_AUTOSTASH', 'rebase-merge/autostash', 'rebase-apply/autostash')  # edits git took away for a while
ONLY_HERE = ("only git's record of that worktree names this, and it goes with it: {names}. Keep what is wanted with git "
             'tag NAME ID in {main} (each of them; a tag nobody needs can go afterwards), then again')
UNREADABLE = ('its own references cannot be read ({why}): look by hand; once nothing there is wanted, the user types git '
              'worktree remove {path} in a terminal of theirs')
MODULES = ('Its folder is missing, and git still holds submodule commits for it that may be nowhere else. If its drive is '
           'only away, mount it; else ask the user.')
LEFT_BEHIND = re.compile(r'checkout: moving from ([0-9a-f]{40}|[0-9a-f]{64}) to ')
REPLAYED = re.compile(r'rebase|pull .*\((?:start|pick|continue|edit|reword|squash|fixup|skip|abort|finish)\): ')


def records_of(main: Path, tree: Path) -> list[Path]:
    """The records git keeps of the tree, its folder there or not; a bare repository's too."""
    store = git_start.text(main, 'rev-parse', '--git-common-dir')
    kept = Path(os.path.join(main, store or '.git', 'worktrees'))
    found = []
    for record in kept.iterdir() if kept.is_dir() else ():
        told = _record_text(record / 'gitdir')
        if told and _real(os.path.dirname(os.path.join(record, told))) == _real(tree):
            found.append(record)
    return found


def entry_holds(main: Path, tree: Path) -> list[str]:
    """Why git's entry of a tree whose folder is missing stays; [] = nothing in it that is not elsewhere."""
    if any(os.path.lexists(record / 'modules') for record in records_of(main, tree)):
        return [MODULES]
    return own_work(main, tree) + off_branch(main, tree) + only_staged(main, tree)


def own_work(main: Path, tree: Path) -> list[str]:
    """Why the tree's record stays: a reference in it, or edits git put aside, that no branch, tag or stash holds."""
    rows: list[tuple[str, str, str]] = []
    for record in records_of(main, tree):
        if _may_hold_refs(record):
            listed = _in_record(main, tree, 'for-each-ref', '--format=%(objectname) %(objecttype) %(refname)', *OWN_REFS)
            if listed.returncode != 0:
                return [UNREADABLE.format(why=listed.stderr.strip()[:120], path=tree.as_posix())]
            for line in listed.stdout.split('\n'):  # splitlines also cuts at U+2028, which a name may hold
                if line:
                    held, kind, name = line.split(' ', 2)
                    rows.append((held, kind, name))
        for name in PUT_ASIDE:
            aside = _record_text(record / name)
            if not aside and '/' not in name and _is_reftable(record):
                aside = _in_record(main, tree, 'rev-parse', '--verify', '--quiet', name).stdout.strip()
            if COMMIT_ID.fullmatch(aside):
                rows.append((aside, 'commit', f'edits put aside in {name}'))
    if not rows:
        return []
    alone = _on_no_branch(main, [held for held, kind, _ in rows if kind == 'commit'])
    if isinstance(alone, str):
        return [alone]
    elsewhere = _lines(_git(main, 'log', '-g', '--format=%H', 'refs/stash'))
    if any(kind != 'commit' for _, kind, _ in rows):
        elsewhere |= _lines(_git(main, 'for-each-ref', '--format=%(objectname)', 'refs/tags'))
    return _only_here(main, [f'{name} ({held[:12]})' for held, kind, name in rows
                             if held not in elsewhere and (kind != 'commit' or held in alone)])


def off_branch(main: Path, tree: Path) -> list[str]:
    """Why the tree's record stays: a commit only its HEAD log names, on no branch. Not a replaced one (amend, rebase),
    nor one that a branch's own log, which stays, or a copy with the same change on main's branch holds."""
    made: list[str] = []
    for record in records_of(main, tree):
        entries, head = _head_entries(main, tree, record)
        if entries is None:
            return [f'its HEAD history cannot be read: look by hand ({record.as_posix()})']
        replaced = _amended(entries)
        made += [head] if COMMIT_ID.fullmatch(head) else []
        for sha, _, subject in entries:
            if left := LEFT_BEHIND.match(subject):  # a detached HEAD, whatever made it: a rebase, an amend undone
                made.append(left.group(1))
            if sha not in replaced and not REPLAYED.match(subject):
                made.append(sha)
    alone = _on_no_branch(main, made)
    if alone:
        alone = _on_no_branch(main, made, _lines(_git(main, 'log', '-g', '--format=%H', '--branches')))
    if isinstance(alone, str):
        return [alone]
    if alone:
        from sessions_worktrees_landed import _rebased_copies  # call time: it imports _holds, which imports this file
        alone -= _rebased_copies(main, ('HEAD',), sorted(alone)) or set()
    names = [sha for sha in dict.fromkeys(made) if sha in alone]
    tops = _lines(_git(main, 'merge-base', '--independent', *names)) if len(names) > 1 else set()
    return _only_here(main, [sha[:12] for sha in names if not tops or sha in tops], 'commits on no branch: ')


def only_staged(main: Path, tree: Path) -> list[str]:
    """Why the entry of a missing folder stays: its index names a file's content that no commit holds."""
    names: list[str] = []
    around = {key: value for key, value in os.environ.items() if key.upper() not in git_start.LEADING_AWAY}
    for record in records_of(main, tree):
        _, head = _head_entries(main, tree, record)
        if not os.path.lexists(record / 'index'):
            continue
        try:  # by its index alone: git refuses to run by the record of a bare repository's tree
            listed = git_start.git(main, 'ls-files', '-s', '-z', seconds=None,
                                   env={**around, 'GIT_INDEX_FILE': str(record / 'index')})
        except OSError as error:
            return [UNREADABLE.format(why=error, path=tree.as_posix())]
        if listed.returncode != 0:
            return [UNREADABLE.format(why=listed.stderr.decode('utf-8', 'replace').strip()[:120], path=tree.as_posix())]
        rows = [row.partition('\t')[::2] for row in listed.stdout.decode('utf-8', 'replace').split('\0') if row]
        staged = [(path, facts.split(' ')[1]) for facts, path in rows if not facts.startswith('160000')]
        committed = _git(main, 'ls-tree', '-r', '-z', head.removeprefix('ref: '))
        known = {row.split('\t')[0].split(' ')[-1] for row in committed.stdout.split('\0') if row}
        if {blob for _, blob in staged} <= known:
            continue
        held = _git(main, 'rev-list', '--objects', '--branches', '--tags', '--remotes')  # seconds: asked last
        if held.returncode != 0:
            return [_failed(held, 'git rev-list')]
        known |= {line.split(' ', 1)[0] for line in held.stdout.split('\n')}
        names += [f'{path}, only staged ({blob[:12]})' for path, blob in staged if blob not in known]
    return _only_here(main, names)


def _only_here(main: Path, names: Sequence[str], what: str = '') -> list[str]:
    return [ONLY_HERE.format(names=what + _listed(names), main=main.as_posix())] if names else []


def _on_no_branch(main: Path, commits: Iterable[str], but: Iterable[str] = ()) -> set[str] | str:
    """Of `commits` and what they stand on: those no branch, tag, remote branch or commit of `but` reaches; or why git
    could not tell. One that git no longer has is lost already."""
    asked = [*dict.fromkeys(commits)]
    if not asked:
        return set()
    lines = '\n'.join([*asked, *(f'^{sha}' for sha in dict.fromkeys(but))]) + '\n'
    try:
        ran = git_start.git(main, 'rev-list', '--ignore-missing', '--not', '--branches', '--tags', '--remotes', '--not',
                            '--stdin', data=lines.encode('ascii'), seconds=None)
    except OSError as error:
        return f'git rev-list failed ({error}): look by hand'
    if ran.returncode != 0:
        return f"git rev-list failed ({ran.stderr.decode('utf-8', 'replace').strip()[:120]}): look by hand"
    return set(ran.stdout.decode('ascii').split())


def _head_entries(main: Path, tree: Path, record: Path) -> tuple[list[Entry] | None, str]:
    """(the record's HEAD log, newest first; None: not to be read as one, HEAD as its file has it). From the files, where
    git keeps files: git itself refuses to run by the record of a bare repository's tree."""
    if _is_reftable(record):
        logged = _in_record(main, tree, 'log', '-g', '--format=%H%x09%gs', 'HEAD')
        named = _in_record(main, tree, 'symbolic-ref', '--quiet', 'HEAD').stdout.strip()
        head = f'ref: {named}' if named else _in_record(main, tree, 'rev-parse', '--verify', '--quiet', 'HEAD').stdout.strip()
        pairs = [line.partition('\t')[::2] for line in logged.stdout.split('\n') if line]
    else:
        head = _record_text(record / 'HEAD')
        try:
            text = (record / 'logs' / 'HEAD').read_text(encoding='utf-8', errors='replace')
        except FileNotFoundError:
            text = ''
        except OSError:
            return None, head
        rows = [line.partition('\t')[::2] for line in reversed(text.split('\n')) if line]
        pairs = [((ids.split(' ') + [''])[1], subject) for ids, subject in rows]
    if not head or '\0' in head or not all(COMMIT_ID.fullmatch(sha) for sha, _ in pairs):
        return None, head
    return [(sha, None, subject) for sha, subject in pairs if sha.strip('0')], head


def _in_record(main: Path, tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """git by the tree's record, started in the main tree: the folder may be missing."""
    try:
        ran = git_start.git(main, *args, seconds=None, tree=git_start.Tree(main, tree))
    except OSError as error:
        return subprocess.CompletedProcess(['git', *args], -1, '', str(error))
    return subprocess.CompletedProcess(ran.args, ran.returncode, ran.stdout.decode('utf-8', 'replace'),
                                       ran.stderr.decode('utf-8', 'replace'))


def _lines(ran: subprocess.CompletedProcess[str]) -> set[str]:
    return set(ran.stdout.split()) if ran.returncode == 0 else set()


def _record_text(path: Path) -> str:
    """'' when it is not there or cannot be read."""
    try:
        return path.read_text(encoding='utf-8', errors='surrogateescape').strip()
    except OSError:
        return ''


def _is_reftable(record: Path) -> bool:
    return os.path.lexists(record / 'reftable')


def _may_hold_refs(record: Path) -> bool:
    """Spares a git start: a new worktree's record has no reference file. True when that cannot be told."""
    if _is_reftable(record):
        return True
    unread: list[OSError] = []
    return any(files for _, _, files in os.walk(record / 'refs', onerror=unread.append)) or any(
        not isinstance(error, FileNotFoundError) for error in unread)
