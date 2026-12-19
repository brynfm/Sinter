"""fits (spec C1, D5): prices a rule-file change set against the per-file cap before it is saved. Part of knowledge.py.

One change set: every named file priced before (at REF; absent there = absent) and after (its proposed text: on disk,
or a `--text-file`; neither = a deletion). Fails only when a named file goes from under or absent to over the cap (D5
per-file, settled): a file already over may grow; reads and always-loaded are the gate's (`budget`). A pure rename in
the set (old name gone from disk, same text under a new name) is no crossing (ruling R4). No file list: git reads only
the named files' blobs and ignore state, through knowledge_budget_files (hardened). Prices a body as the gate does
(`knowledge_budget.rule_tokens`), so `fits` and `budget` agree on what over means.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import knowledge_budget as budget
from knowledge_budget_files import (BudgetFilesError, CannotList, NoGit, NotUtf8, UnknownRef, Unreadable, blob, git,
                                    is_ignored, read_inside, read_named, ref_exists)

LIMIT_NAME = 'RULE_FILE_TOKENS'
REFUSED = ('refused: make room in the same file (history -> docs/evidence/, fold duplicates) or report the finding '
           'to the user')  # D1's outcome, the exit-1 last line
RULES_FOLDER = ('.claude', 'rules')
NO_GIT, UNBORN, AT_REF = 'no git', 'unborn', 'at ref'  # what the before side can read


class _Stop(Exception):
    """Its text is the one exit-2 line."""


@dataclass
class _Entry:
    path: str  # root-relative posix
    positional: bool  # named alone: proposed text on disk
    text_file: Path | None = None  # read from here (joined to the cwd)
    text_shown: str = ''  # F as given: error lines print it
    new: bool = False
    proposed: tuple[str, int] | None = None  # the text file's (text, st_size)
    before: int | None = None  # tokens; None = absent
    before_text: str | None = None  # text at REF, for a rename's match
    after: int | None = None
    after_text: str | None = None


def _rule_path(root_real: str, name: str) -> str:
    """`name` (`/` or `\\`, relative to the project root or absolute) as its root-relative posix path; `not a rule
    file` when it leaves the root, is not under a `.claude/rules/` folder or is not `.md`."""
    real = os.path.realpath(os.path.join(root_real, name.replace('\\', '/')))
    try:
        inside = os.path.commonpath([os.path.normcase(real), os.path.normcase(root_real)]) == \
            os.path.normcase(root_real)
    except ValueError:  # another drive
        inside = False
    if not inside:
        raise _Stop(f'not a rule file: {name}')
    relative = os.path.relpath(real, root_real).replace(os.sep, '/')
    parts = relative.split('/')
    folders = parts[:-1]
    under_rules = any(tuple(folders[index:index + 2]) == RULES_FOLDER for index in range(len(folders) - 1))
    if not under_rules or not parts[-1].endswith('.md'):
        raise _Stop(f'not a rule file: {relative}')
    return relative


def _entries(root_real: str, named: list[str], texts: list[tuple[str, str | Path]], new: list[str],
             cwd: Path) -> list[_Entry]:
    """The change set in the order named: positional, `--text-file`, then `--new` names not already in it. One file
    named twice in any spelling (positional and `--text-file` included; `--new` twice) -> `named twice`."""
    entries: list[_Entry] = []
    seen: dict[str, _Entry] = {}

    def add(entry: _Entry) -> None:
        key = os.path.normcase(entry.path)
        if key in seen:
            raise _Stop(f'named twice: {entry.path}')
        seen[key] = entry
        entries.append(entry)

    for name in named:
        add(_Entry(_rule_path(root_real, name), positional=True))
    for name, text_file in texts:
        add(_Entry(_rule_path(root_real, name), positional=False, text_file=Path(cwd, text_file),
                   text_shown=str(text_file)))
    marked: set[str] = set()
    for name in new:
        path = _rule_path(root_real, name)
        key = os.path.normcase(path)
        if key in marked:
            raise _Stop(f'named twice: {path}')
        marked.add(key)
        if key in seen:
            seen[key].new = True
        else:
            add(_Entry(path, positional=False, new=True))
    return entries


def _read_text_file(entry: _Entry, cap: int) -> None:
    assert entry.text_file is not None
    try:
        got = read_named(entry.text_file, cap)
    except NotUtf8:
        raise _Stop(f'not UTF-8: {entry.text_shown}') from None
    except Unreadable:
        raise _Stop(f'unreadable: {entry.text_shown}') from None
    if got is None:  # missing, a folder, a FIFO
        raise _Stop(f'unreadable: {entry.text_shown}')
    entry.proposed = got


def _disk(root: Path, path: str, cap: int) -> tuple[str, int] | None:
    try:
        return read_inside(root / path, root, cap)
    except NotUtf8:
        raise _Stop(f'not UTF-8: {path}') from None
    except Unreadable:
        raise _Stop(f'unreadable: {path}') from None


def _git_state(root: Path, ref: str, timeout: float) -> str:
    """AT_REF: REF names a commit. NO_GIT: no git or not a work tree: every before absent, nothing ignored. UNBORN:
    HEAD on a branch with no commit yet: every before absent, the ignored-file guard still holds. `unknown REF`
    otherwise."""
    try:
        if ref_exists(root, ref, timeout):
            return AT_REF
    except NoGit:
        return NO_GIT
    except CannotList as error:
        raise _Stop(f'unreadable: {ref} ({error})') from None
    if ref == 'HEAD' and _unborn(root, timeout):
        return UNBORN
    raise _Stop(f'unknown REF: {ref}')


def _unborn(root: Path, timeout: float) -> bool:
    """HEAD symbolic while it names no commit: a branch with no commit yet."""
    try:
        git(root, 'symbolic-ref', '-q', 'HEAD', timeout=timeout)
    except BudgetFilesError:
        return False
    return True


def _price_before(root: Path, entry: _Entry, ref: str, state: str, cap: int, timeout: float) -> None:
    """Before at REF; absent stays None. A file absent at REF but git-ignored has no before in git: its disk text is
    the before when the proposed text comes in a text file, else `no before`."""
    if entry.new or state == NO_GIT:
        return
    try:
        got = blob(root, ref, entry.path, timeout, cap) if state == AT_REF else None
        if got is not None:
            entry.before_text = got[0]
            entry.before = budget.rule_tokens(got[0], got[1], cap)
            return
        ignored = is_ignored(root, entry.path, timeout)
    except UnknownRef:
        raise _Stop(f'unknown REF: {ref}') from None
    except NotUtf8:
        raise _Stop(f'not UTF-8: {ref}:{entry.path}') from None
    except NoGit:
        return
    except BudgetFilesError as error:
        raise _Stop(f'unreadable: {ref}:{entry.path} ({error})') from None
    if not ignored:
        return
    if entry.positional:
        raise _Stop(f'no before: pass --text-file: {entry.path}')
    on_disk = _disk(root, entry.path, cap)
    if on_disk is not None:
        entry.before = budget.rule_tokens(on_disk[0], on_disk[1], cap)


def _price_after(root: Path, entry: _Entry, cap: int) -> None:
    got = entry.proposed if entry.proposed is not None else _disk(root, entry.path, cap)
    if got is None:
        if entry.new or entry.before is None:
            raise _Stop(f'no such file: {entry.path}')
        return
    entry.after_text = got[0]
    entry.after = budget.rule_tokens(got[0], got[1], cap)


def _renames(entries: list[_Entry]) -> None:
    """Ruling R4: a named file gone from disk whose REF text a named new file now holds unchanged was renamed: that
    file's before is the old file's size. Each old file matches one new file at most."""
    added = [entry for entry in entries if entry.before is None and entry.after_text is not None]
    for old in entries:
        if old.after is not None or old.before_text is None:
            continue
        match = next((entry for entry in added if entry.after_text == old.before_text), None)
        if match is not None:
            match.before = old.before
            added.remove(match)


def fits(root: Path, named: list[str], texts: list[tuple[str, str | Path]], new: list[str], ref: str = 'HEAD',
         limit: int | None = None, *, cwd: Path | None = None, cap: int | None = None,
         timeout: float | None = None) -> tuple[int, list[str]]:
    """(exit, stdout lines), spec C1 exit table: 0 `fits: ok` per file; 1 `over:` lines then REFUSED; 2 one line.
    Rule-file names relative to `root` (or absolute); a text file F relative to `cwd` (default: the process cwd),
    printed as given (pass the string the caller typed).
    Limits default to KB's constants as read now."""
    limit = budget.RULE_FILE_TOKENS if limit is None else limit
    cap = budget.READ_BYTES_CAP if cap is None else cap
    timeout = budget.GIT_SECONDS if timeout is None else timeout
    cwd = Path.cwd() if cwd is None else cwd
    try:
        entries = _entries(os.path.realpath(root), named, texts, new, cwd)
        for entry in entries:
            if entry.text_file is not None:
                _read_text_file(entry, cap)
        state = _git_state(root, ref, timeout) if entries else NO_GIT
        for entry in entries:
            _price_before(root, entry, ref, state, cap, timeout)
            _price_after(root, entry, cap)
    except _Stop as stop:
        return 2, [str(stop)]
    _renames(entries)
    over = [entry for entry in entries
            if entry.after is not None and entry.after > limit and (entry.before is None or entry.before <= limit)]
    if over:
        return 1, [f'over: {entry.path} before ~{entry.before or 0:,}, after ~{entry.after:,}, {LIMIT_NAME} {limit:,}'
                   for entry in over] + [REFUSED]
    return 0, [f'fits: ok {entry.path} ~{entry.before or 0:,} -> ~{entry.after or 0:,}' for entry in entries]
