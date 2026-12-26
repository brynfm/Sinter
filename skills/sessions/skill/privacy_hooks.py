"""Bodies of the privacy git hooks (j277 T5; spec D6, D10, D11, Checks rows 1-7; plan P15): pre-commit, commit-msg,
pre-push. Exit 0 clean, 1 findings, 2 any failure (fail closed: never 0 on an error). Output holds no list entry,
run-time term, identity value or key (D20): masked path, line, kind, `U<n>`/`P<n>`; a list problem names the list's
path (its fix needs it).

The shim (T6, privacy_hooks_install: installed there, its names re-exported here) runs `python privacy_hooks.py <hook>
[git's arguments]` in the repo; prepush_scan's entry calls pre_push. privacy.json absent or `mode` false: the commit
hooks pass, pre-push runs prepush_scan's path (P15). pre-push runs the role fence first (j508 D7: role_fence). Stdlib
plus git_start / privacy_* / outside_hook_privacy / prepush_scan / push_range / role_fence / role_identity /
role_console / pid_namespace only: never a sessions module.

`privacy_hooks.py renew`, run by a person in a project: our hooks there are written again; exit 0, or 1 when refused."""
from __future__ import annotations

import os
import re
import sys
from dataclasses import replace
from pathlib import Path

import prepush_scan
import role_fence
from outside_hook_privacy import read_config
from privacy_commits import (EMAIL_KIND, WARNING_KINDS, ZERO_SHA, GitFailed, Scope, git, mode_of, objects,
                             path_kinds, scan_commits, scope_of, staged, tag_findings)
from privacy_config import identity_ok, real_identity
from privacy_hooks_install import (CHAIN_LINE, CHANGED, FIX, GUARDED_LINE, HOOKS, HOOKS_PY, MARKER,  # noqa: F401
                                   RENEW, SHARED, Change, HooksRefused, NotShell, SharedHooks, apply_changes,
                                   chain_block, diff_text,
                                   guard_block, hook_state, hooks_active, install, install_plan, is_ours, place_of,
                                   renew, sh_quoted, shim_text, uninstall)
from privacy_scan import Finding, scan_text, shown
from push_range import NOT_GIVEN, Held, NotGiven, PushAddress

SCISSORS = re.compile(rb'^\S{1,2} -{24} >8 -{24}\r?$', re.MULTILINE)  # git's cut line (commit -v): no message below
# commit -v writes its diff below the cut line; `commit -m` keeps a cut-shaped line as message (cleanup whitespace)
VERBOSE_DIFF = re.compile(rb'^diff --git ', re.MULTILINE)
NOT_PROJECT_IDENTITY = 'identity is neither the privacy.json identity nor the accepted real pair'
LEGEND = 'no name is shown; U<n>/P<n> = line n of your names list / the project list'


def pre_commit(root: Path) -> int:
    """Checks rows 1, 2, 4 and the email warning: what the index adds, its paths, the commit identity."""
    scope = None
    try:
        if not mode_of(read_config(root)):
            return 0
        scope = scope_of(root, os.environ)
        found = staged(root, scope) + _identity(root)
    except Exception as error:  # fail closed: any failure refuses the commit
        return _failed('pre-commit', error, scope)
    return _report('pre-commit', 'commit refused', found)


def commit_msg(root: Path, message_file: Path) -> int:
    """Checks rows 2, 6: names, terms, keys in the message (above git's scissors line); the commit identity again
    (`--author` reaches only this hook)."""
    scope = None
    try:
        if not mode_of(read_config(root)):
            return 0
        scope = scope_of(root, os.environ)
        data = Path(message_file).read_bytes()
        cut = SCISSORS.search(data)
        if cut is not None and VERBOSE_DIFF.search(data, cut.end()) is None:  # no diff below: git keeps it all
            cut = None
        found = [replace(finding, path='commit message')
                 for finding in scan_text('', data[:cut.start()] if cut else data, scope.matcher, scope.terms)]
        found += _identity(root)
    except Exception as error:
        return _failed('commit-msg', error, scope)
    return _report('commit-msg', 'commit refused', found)


def pre_push(root: Path, remote: str, url: str, stdin_lines: list[str]) -> int:
    """Checks row 7: each commit the remote lacks (lines, message, paths, author + committer), tags, blobs and
    trees pushed, ref names. Mode off: prepush_scan's path, lists when present (P15). The role fence first: refused
    -> its exit, nothing scanned."""
    refused = role_fence.push_gate(root, os.environ, stdin_lines, remote, url)
    return refused or scan_only(root, remote, url, stdin_lines)


def scan_only(root: Path, remote: str, url: str, stdin_lines: list[str],
              held: Held | NotGiven = NOT_GIVEN) -> int:
    """pre_push after its fence."""
    scope = None
    try:
        if not mode_of(read_config(root)):
            return prepush_scan.run_today(root, remote, url, stdin_lines, held=held)
        scope = scope_of(root, os.environ)
        print(f'privacy pre-push: {scope.loaded}', file=sys.stderr)
        found = push_findings(root, url, stdin_lines, scope, real_identity(root), held=held)
    except Exception as error:
        return _failed('pre-push', error, scope)
    return _report('pre-push', 'push refused', found)


def push_findings(root: Path, url: str, lines: list[str], scope: Scope, accepted: str | None,
                  held: Held | NotGiven = NOT_GIVEN) -> list[Finding]:
    """Findings for git's pre-push input lines (`<local ref> <sha> <remote ref> <sha>`); a delete pushes nothing.
    `held`: the ids the push address named (push_range)."""
    found: list[Finding] = []
    commits: list[str] = []
    server = PushAddress(root, url, lines, held)
    for entry in lines:
        if not entry.strip():
            continue
        fields = entry.split()
        if len(fields) != 4:
            raise ValueError('pre-push input not understood: four fields a line expected')
        local_ref, local_sha, remote_ref, _ = fields
        if ZERO_SHA.fullmatch(local_sha):
            continue
        for ref in dict.fromkeys((local_ref, remote_ref)):
            found += [replace(finding, path=f'{finding.path} (ref name)')
                      for finding in scan_text(ref, b'', scope.matcher, scope.terms)]
        label, sha = scope.mask(local_ref), local_sha
        kind = _type(root, sha)
        while kind == 'tag':  # each tag of a chain: name line and message scanned, tagger an identity (D6)
            text = objects(root, [sha])[sha]
            found += tag_findings(label, text, scope, accepted)
            target = re.match(rb'object ([0-9a-f]+)', text)
            if target is None:
                raise GitFailed(f'{label}: the tag names no object')
            sha = target.group(1).decode('ascii')
            kind = _type(root, sha)
        if kind == 'commit':
            commits += server.lacks(sha)
        elif kind == 'blob':
            found += _whole(f'{label} (blob)', objects(root, [sha])[sha], scope)
        elif kind == 'tree':  # each entry: path name, D10/D11 path rules, a blob's contents
            for entry_line in git(root, 'ls-tree', '-r', '-z', sha).decode('utf-8', 'surrogateescape').split('\0'):
                info, _, path = entry_line.partition('\t')
                parts = info.split(' ')
                if len(parts) != 3 or not path:
                    continue
                where = f'{label}:{scope.mask(path)}'
                data = objects(root, [parts[2]])[parts[2]] if parts[1] == 'blob' else b''
                found += [Finding(where, 0, kind_found, None) for kind_found in path_kinds(path, scope)]
                found += [replace(finding, path=where) for finding in scan_text(path, data, scope.matcher, scope.terms)]
        else:
            raise GitFailed(f'{label} points at a {kind or "missing object"}: not scanned')
    return found + scan_commits(root, list(dict.fromkeys(commits)), accepted, scope=scope)


def _whole(where: str, data: bytes, scope: Scope) -> list[Finding]:
    return [replace(finding, path=where) for finding in scan_text('', data, scope.matcher, scope.terms)]


def _type(root: Path, sha: str) -> str:
    return git(root, 'cat-file', '-t', sha).decode('ascii', 'replace').strip()


def _identity(root: Path) -> list[Finding]:
    """D6 pre-commit, commit-msg: author and committer as git would write them now (env and config)."""
    found = []
    for role in ('author', 'committer'):
        ident = git(root, 'var', f'GIT_{role.upper()}_IDENT').decode('utf-8', 'replace').strip()
        if not identity_ok(root, ident):
            found.append(Finding(f'commit {role}', 0, NOT_PROJECT_IDENTITY, None))
    return found


def _report(hook: str, verb: str, found: list[Finding]) -> int:
    for finding in dict.fromkeys(finding for finding in found if finding.kind in WARNING_KINDS):
        hint = 'add it to allow.emails or remove it' if finding.kind == EMAIL_KIND else 'part of it could not be read'
        print(f'privacy {hook}: warning: {shown(finding)} ({hint})', file=sys.stderr)
    blocking = list(dict.fromkeys(finding for finding in found if finding.kind not in WARNING_KINDS))
    if not blocking:
        return 0
    print(f'privacy {hook}: {verb}; fix these and try again ({LEGEND}):', file=sys.stderr)
    for finding in blocking:
        print(f'  {shown(finding)}', file=sys.stderr)
    return 1


def _failed(hook: str, error: Exception, scope: Scope | None) -> int:
    """One line naming why; masked once the lists are known (a list problem names its path: scope is None then)."""
    text = ' '.join(str(error).split()) or type(error).__name__
    print(f'privacy {hook}: refused, the check could not run: {scope.mask(text) if scope else text}', file=sys.stderr)
    return 2


def _renew() -> int:
    try:
        lines = renew(prepush_scan.top_level())
    except Exception as error:
        print(f'git hooks not written: {error}', file=sys.stderr)
        return 1
    print('\n'.join(lines) or "This project has no git hooks of Sinter's: nothing written.")
    return 0


def main(argv: list[str]) -> int:
    os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')  # Windows: an exe in the repo never runs as git
    reconfigure = getattr(sys.stderr, 'reconfigure', None)
    if reconfigure is not None:
        reconfigure(encoding='utf-8', errors='replace')
    if argv[1:] == [RENEW]:
        return _renew()
    hook = argv[1] if len(argv) > 1 else ''
    try:
        if hook not in HOOKS or (hook != 'pre-commit' and len(argv) < 3):
            raise ValueError(f'run as: privacy_hooks.py {" | ".join(HOOKS)} with git\'s arguments')
        root = prepush_scan.top_level()
        if hook == 'pre-commit':
            return pre_commit(root)
        if hook == 'commit-msg':
            return commit_msg(root, Path.cwd() / argv[2])
        return pre_push(root, argv[2], argv[3] if len(argv) > 3 else '', prepush_scan.stdin_lines())
    except Exception as error:
        return _failed(hook if hook in HOOKS else 'hook', error, None)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
