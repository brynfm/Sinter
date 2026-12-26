"""What a commit or the index adds, as privacy findings (j277; spec D6, D10, D11, Checks rows 1-7; plan PF5): the
pre-commit and pre-push hook bodies, the gate's `privacy scan` (T7) and landing (T8) call it. No hook I/O: findings
only, never a matched name, term, key or identity value (D20).

Per change: path rules (marked private, machine-only, secret file), then names, run-time terms and keys in the lines
it adds (a text file: lines not in the old blob; any other blob read whole through privacy_scan's readings) and in a
new path. Per commit: author and committer (D6, user list + terms only) and the message. Kinds in WARNING_KINDS never
block: the caller prints them.

Stdlib plus git_start, outside_hook_privacy, privacy_config and privacy_scan; never a sessions module. git runs with
cwd = the repo's top level; GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR dropped so only `root` decides the repo (a hook's own
values name the same repo); GIT_INDEX_FILE kept (a pre-commit hook's index)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import git_start
from outside_hook_privacy import CONFIG, ConfigUnreadable, marks_at, matches, read_config
from privacy_config import identity_refused
from privacy_scan import (GENERIC_TERMS, Finding, Matcher, email_findings, lists_line, load_lists, mask_path,
                          matcher, matcher_of, run_time_terms, scan_text, secret_file, term_forms)
from push_range import AS_SENT, lacks_files

MACHINE_ONLY = ('temp/', '*.local.*', '.env', '.env.*')  # D10: gitignore lines `on` writes; pre-commit refuses them
MACHINE_ONLY_EXCEPTIONS = ('.env.example',)
NOT_FULLY_CHECKED = 'not fully checked'
EMAIL_KIND = 'email address'
WARNING_KINDS = frozenset({NOT_FULLY_CHECKED, EMAIL_KIND})  # Checks: email warns at commit; D19 blocks at publish only
IDENTITY_KIND = 'identity holds a listed name or run-time term'
ALL_PATHS = '--ignore-submodules=none'  # else a setting, or `ignore` in a committed .gitmodules, hides a submodule's path
GITLINK_MODE = '160000'  # a submodule entry: its commit lives in another repo
ZERO_SHA = re.compile(r'0+')
_DROPPED = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_EXTERNAL_DIFF')


class GitFailed(Exception):
    pass


@dataclass(frozen=True)
class Scope:
    """What one hook run checks against, built once (scope_of)."""
    mode: bool
    matcher: Matcher  # every list: lines, messages, paths, ref names
    identities: Matcher  # user list only (D6): a colleague on the project list passes
    terms: tuple[tuple[str, str], ...]  # run-time terms, GENERIC_TERMS dropped
    terms_matcher: Matcher
    allow_paths: tuple[str, ...]
    allow_emails: tuple[str, ...]
    marks: tuple[str, ...]  # `private` mark patterns (P10)
    loaded: str  # privacy_scan.lists_line: how many names, none shown

    def mask(self, text: str) -> str:
        """`text` fit to print: names, terms and keys -> `***`."""
        return mask_path(mask_path(text, self.matcher), self.terms_matcher)


@dataclass(frozen=True)
class Change:
    status: str  # A, C, M, R, T (D never kept)
    path: str  # the new path, `/`-separated
    old: str | None  # blob before; None for an added path
    new: str
    gitlink: bool


def mode_of(config: dict[str, Any] | None) -> bool:
    """privacy.json `mode` (P8): absent file or key = off; not a bool -> ConfigUnreadable (fail closed)."""
    mode = (config or {}).get('mode', False)
    if not isinstance(mode, bool):
        raise ConfigUnreadable(f'{CONFIG}: `mode` is not true or false')
    return mode


def _strings(config: dict[str, Any], key: str) -> tuple[str, ...]:
    allow = config.get('allow', {})
    values = allow.get(key, []) if isinstance(allow, dict) else None
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ConfigUnreadable(f'{CONFIG}: `allow.{key}` is not a list of text')
    return tuple(values)


def scope_of(root: Path, env: Mapping[str, str]) -> Scope:
    """Lists (required when mode is on: D3), run-time terms (no URL, no owner: D4 hooks), allow lists, marks.
    Raises ListsProblem, ConfigUnreadable, ScanFailed: callers refuse."""
    config = read_config(root)
    mode = mode_of(config)
    lists = load_lists(root, env, config, required=mode)
    terms = tuple((kind, value) for kind, value in run_time_terms(env, root, [], owner_terms=False)
                  if value.strip().lower() not in GENERIC_TERMS)
    forms = [form for texts in term_forms(terms).values() for form in texts]
    return Scope(mode, matcher(lists), Matcher(lists.user, lists.allowed_phrases), terms, matcher_of(forms),
                 _strings(config or {}, 'paths'), _strings(config or {}, 'emails'),
                 tuple(mark.pattern for mark in marks_at(root)), lists_line(lists))


# -- git ---------------------------------------------------------------------------------------------------------------

def run_git(root: Path, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    env = {key: value for key, value in os.environ.items() if key.upper() not in _DROPPED}
    env.update(AS_SENT)  # a replace ref must not show a stand-in for what is committed
    try:
        return git_start.git(root, *args, data=stdin, seconds=None, env=env, own=True)  # the chat's own folder
    except OSError as error:
        raise GitFailed(f'git did not start: {error}') from error


def git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    done = run_git(root, *args, stdin=stdin)
    if done.returncode != 0:
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise GitFailed(f'git {args[0]} failed: {first}{lacks_files(root)}')
    return done.stdout


def objects(root: Path, shas: list[str]) -> dict[str, bytes]:
    """Each object's raw bytes, one `cat-file --batch` for all; a missing one raises."""
    unique = list(dict.fromkeys(shas))
    if not unique:
        return {}
    out = git(root, 'cat-file', '--batch', stdin=('\n'.join(unique) + '\n').encode('ascii'))
    found: dict[str, bytes] = {}
    at = 0
    for sha in unique:
        end = out.index(b'\n', at)
        header = out[at:end].split()
        if len(header) != 3:
            raise GitFailed(f'object {sha[:12]} missing{lacks_files(root)}')
        size = int(header[2])
        found[sha] = out[end + 1:end + 1 + size]
        at = end + 1 + size + 1
    return found


def changes(root: Path, *args: str) -> list[Change]:
    """A `--raw -z --no-abbrev` diff (diff-tree, diff-index) as changes; deletions and unmerged entries left out."""
    fields = git(root, *args).decode('utf-8', 'surrogateescape').split('\0')
    found: list[Change] = []
    index = 0
    while index < len(fields):
        meta = fields[index]
        if not meta:
            index += 1
            continue
        parts = meta.lstrip(':').split()
        if not meta.startswith(':') or len(parts) != 5:
            raise GitFailed('git diff output not understood')
        status = parts[4][0]
        width = 3 if status in 'RC' else 2
        path = fields[index + width - 1]
        index += width
        if status in 'DUX':
            continue
        # a submodule replaced by a file (T): the old sha is a commit of another repo, never read here
        old = None if status == 'A' or ZERO_SHA.fullmatch(parts[2]) or parts[0] == GITLINK_MODE else parts[2]
        found.append(Change(status, path, old, parts[3], parts[1] == GITLINK_MODE))
    return found


# -- one change ------------------------------------------------------------------------------------------------------

def _windows() -> bool:
    return sys.platform in ('win32', 'darwin')  # case-folded volumes (P10)


def _covers(pattern: str, relative: str) -> bool:
    try:
        return matches(pattern, relative, _windows())
    except (ValueError, re.error):  # an allow pattern that cannot be read allows nothing
        return False


def machine_only(relative: str) -> bool:
    """D10: under a `temp/` folder, `*.local.*`, `.env`/`.env.*` (not `.env.example`)."""
    folder, _, name = relative.rpartition('/')
    if (name.casefold() if _windows() else name) in MACHINE_ONLY_EXCEPTIONS:
        return False
    return any(_covers(pattern, folder) if pattern.endswith('/') else _covers(pattern, relative)
               for pattern in MACHINE_ONLY)


def path_kinds(path: str, scope: Scope) -> list[str]:
    """D10, D11 rules for a path a change writes. `allow.paths` clears machine-only and secret files, never a mark."""
    relative = path.replace(chr(92), '/').strip('/')
    kinds = ['marked private path'] if any(_covers(pattern, relative) for pattern in scope.marks) else []
    if machine_only(relative) and not any(_covers(pattern, relative) for pattern in scope.allow_paths):
        kinds.append('machine-only path (D10)')
    if secret_file(relative, list(scope.allow_paths)):
        kinds.append('secret file')
    return kinds


def _text_lines(data: bytes | None) -> list[str] | None:
    """A UTF-8 text blob's lines; None for anything else (read whole instead). No blob = no lines."""
    if data is None:
        return []
    if b'\0' in data:
        return None
    try:
        return data.decode('utf-8-sig').splitlines()
    except UnicodeDecodeError:
        return None


def _added(old: list[str], new: list[str]) -> list[tuple[int, str]]:
    """(line number in `new`, text) for each line `new` holds more often than `old`."""
    left = Counter(old)
    found = []
    for number, line in enumerate(new, 1):
        if left[line] > 0:
            left[line] -= 1
        else:
            found.append((number, line))
    return found


def _renumbered(found: list[Finding], added: list[tuple[int, str]], where: str) -> list[Finding]:
    def line(number: int) -> int:
        return added[min(number, len(added)) - 1][0] if number and added else number
    return [replace(finding, path=where, line=line(finding.line)) for finding in found]


def change_findings(change: Change, blobs: Mapping[str, bytes], scope: Scope, *, label: str = '',
                    emails: bool = False) -> list[Finding]:
    """One change's findings; `label` (a commit) prefixes the path as `label:path`; `emails` adds EMAIL_KIND."""
    where = f'{label}:' * bool(label) + scope.mask(change.path)
    found = [Finding(where, 0, kind, None) for kind in path_kinds(change.path, scope)]
    new_path = change.status in 'ACR'
    if change.gitlink:
        scanned = scan_text(change.path, b'', scope.matcher, scope.terms) if new_path else []
        return found + [replace(finding, path=where) for finding in scanned]
    new, old = blobs[change.new], blobs[change.old] if change.old else None
    old_lines, new_lines = _text_lines(old), _text_lines(new)
    if old_lines is not None and new_lines is not None:
        added = _added(old_lines, new_lines)
        text = '\n'.join(line for _, line in added)
        scanned = _renumbered(scan_text(change.path, text.encode('utf-8', 'surrogateescape'), scope.matcher,
                                        scope.terms), added, where)
        if emails:
            scanned += _renumbered(email_findings(text, list(scope.allow_emails)), added, where)
    else:
        scanned = [replace(finding, path=where) for finding in scan_text(change.path, new, scope.matcher,
                                                                           scope.terms)]
    return found + [finding for finding in scanned
                    if finding.line or new_path or finding.kind == NOT_FULLY_CHECKED]


def _blobs(root: Path, found: list[Change]) -> dict[str, bytes]:
    return objects(root, [sha for change in found if not change.gitlink
                          for sha in (change.new, change.old) if sha])


# -- the index, commits ----------------------------------------------------------------------------------------------

def staged(root: Path, scope: Scope) -> list[Finding]:
    """pre-commit: what the index adds against HEAD (the empty tree before a first commit), emails included."""
    base = 'HEAD' if run_git(root, 'rev-parse', '--verify', '-q', 'HEAD^{commit}').returncode == 0 else \
        git(root, 'hash-object', '-t', 'tree', '--stdin', stdin=b'').decode('ascii').strip()
    found = changes(root, 'diff-index', '--cached', ALL_PATHS, '-z', '--no-abbrev', '-M', base)
    blobs = _blobs(root, found)
    return [finding for change in found for finding in change_findings(change, blobs, scope, emails=True)]


def identity_findings(label: str, header: bytes, scope: Scope, accepted: str | None) -> list[Finding]:
    """D6 at push, gate, landing: each `author`/`committer`/`tagger` line of an object header."""
    found = []
    for line in header.split(b'\n'):
        role, _, value = line.partition(b' ')
        if role in (b'author', b'committer', b'tagger') and identity_refused(
                value.decode('utf-8', 'replace'), scope.identities, scope.terms, accepted):
            found.append(Finding(f'{label} ({role.decode()})', 0, IDENTITY_KIND, None))
    return found


def tag_findings(label: str, text: bytes, scope: Scope, accepted: str | None) -> list[Finding]:
    """A tag object (a pushed tag, a merge commit's `mergetag`): its `tag <name>` line and message scanned at
    `label (tag)`, the tagger an identity only (D6: an accepted real pair passes). Other header lines blanked, so
    line numbers stay the object's."""
    header, blank, message = text.partition(b'\n\n')
    kept = b'\n'.join(line if line.startswith(b'tag ') else b'' for line in header.split(b'\n'))
    found = [replace(finding, path=f'{label} (tag)')
             for finding in scan_text('', kept + blank + message, scope.matcher, scope.terms)]
    return found + identity_findings(label, header, scope, accepted)


def _mergetags(header: bytes) -> list[bytes]:
    """Each `mergetag` header's tag object (a merged signed tag); its continuation lines start with one space."""
    tags: list[list[bytes]] = []
    inside = False
    for line in header.split(b'\n'):
        if line.startswith(b'mergetag '):
            tags.append([line[len(b'mergetag '):]])
        elif inside and line.startswith(b' '):
            tags[-1].append(line[1:])
        inside = line.startswith(b'mergetag ') or (inside and line.startswith(b' '))
    return [b'\n'.join(lines) for lines in tags]


def scan_commits(root: Path, commits: list[str], accepted: str | None, *,
                 scope: Scope | None = None) -> list[Finding]:
    """Each commit on its own: author and committer (`accepted` = `privacy_config.real_identity(root)` passes on an
    exact match), each `mergetag` (tag_findings), message, and what it adds against its first parent (a root commit
    against nothing). `root` = the repo's top level. `scope` None -> scope_of(root, os.environ). Callers treat
    WARNING_KINDS as warnings."""
    scope = scope if scope is not None else scope_of(root, os.environ)
    found: list[Finding] = []
    raw = objects(root, commits)
    for commit in dict.fromkeys(commits):
        label = commit[:12]
        header, _, message = raw[commit].partition(b'\n\n')
        found += identity_findings(label, header, scope, accepted)
        for tag in _mergetags(header):
            found += tag_findings(f'{label} mergetag', tag, scope, accepted)
        found += [replace(finding, path=f'{label} (commit message)')
                  for finding in scan_text('', message, scope.matcher, scope.terms)]
        parents = [line.split()[1].decode('ascii') for line in header.split(b'\n') if line.startswith(b'parent ')]
        args = [parents[0], commit] if parents else ['--root', commit]
        listed = changes(root, 'diff-tree', '--no-commit-id', '-r', ALL_PATHS, '-z', '--no-abbrev', '-M', *args)
        blobs = _blobs(root, listed)
        found += [finding for change in listed for finding in change_findings(change, blobs, scope, label=label)]
    return found
