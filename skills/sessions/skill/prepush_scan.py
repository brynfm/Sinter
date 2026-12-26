"""Pre-push secret scan (j68 T3, spec 2026-11-10 D11): git runs this as the body of the pre-push hook `mode autonomous`
installs, so a session's push is scanned when the user is not looking. Scans the lines a push adds for common keys and
the owner's private names (`private-names.local.txt` at the worktree root or the main checkout's root; names count
only on a push to `sinter.sharedUrl` when that key is set, keys always). Every pushed commit is scanned on its own (a key
added then removed in one push is caught), its message and the names of the files it adds or renames too, plus tag
messages and a ref that points at a blob or tree. A pattern scan catches common keys, not every secret.

Exit 1 = findings (push refused), 0 = clean, 2 = anything failed (push refused: never 0 on error). The hook runs this
file by absolute path: the skill moved -> file not found -> push refused until `mode autonomous` is run again.
Three `git show` calls per pushed commit (diff, message, names), no timeout: a push of many commits takes its time; a git that hangs hangs
the push (Ctrl+C stops it, refused). Which commits: push_range, which may ask the server first.
Stdlib plus its sibling privacy_scan (keys, line readings, URL form, the
P15 list-read rule: one source; and what that imports), git_start, push_range and role_fence with role_identity,
role_console and pid_namespace (the role fence):
runs outside the skill's imports, from the pushing repo's root, its own folder first on the path. A list present but
unreadable refuses the push (exit 2, the path named).

j277: `main` is a thin entry: privacy.json `mode` true -> privacy_hooks.pre_push; else this file's own scan
(`run_today`), which also reads the user and project lists when present (P15) and scans ref names. Each push runs
the role fence once: privacy_hooks.pre_push on, here before run_today off. `scan_only`: the scan alone, for a caller
that is no hook."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import git_start
import role_fence
from outside_hook_privacy import read_config
from privacy_scan import KEYS, ListsUnreadable, line_readings, lists_line, load_lists, normalise_url, read_list
from push_range import AS_SENT, NOT_GIVEN, Held, NotGiven, PushAddress, lacks_files

__all__ = ['KEYS', 'ListsUnreadable', 'normalise_url']  # re-exported: callers and tests read them here too

# Windows: an exe in the repo root (the hook's working folder) must not run in place of git.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

PRIVATE_NAMES = 'private-names.local.txt'
NO_LIST = 'No private names list: names are not checked.'  # a user who never made one: no fault, no alarm
ZEROS = re.compile(r'0+')


SHARED_URL_KEY = 'sinter.sharedUrl'  # j205: git config key holding the shared repo's URL
OLD_SHARED_URL_KEY = 'cide.sharedUrl'  # reader: an earlier product name's key, read while SHARED_URL_KEY has no value


class GitFailed(Exception):
    pass


def read_names(root: Path) -> list[str]:
    """Format as sinterlib/pack.py `_names` (the source; not importable here): one a line, `name` or
    `name = what text says instead`; `#` a comment. Missing file = no names; present but unreadable (a folder, an
    OSError, not UTF-8) -> ListsUnreadable naming it (plan P15: fail closed, as landing does)."""
    lines = (read_list(root / PRIVATE_NAMES) or '').splitlines()
    names = (line.split('#', 1)[0].split('=', 1)[0].strip() for line in lines)
    return [name for name in names if name]


def private_pattern(names: list[str]) -> re.Pattern | None:
    """As sinterlib/pack.py `private_pattern`: `name` any case, whole word; `!name` exact case, whole word; `~name` any
    case, inside a longer word too. None for no names (an empty alternation would match everything)."""
    def part(name: str) -> str:
        if name.startswith('~'):
            return f'(?i:{re.escape(name[1:])})'
        if name.startswith('!'):
            return rf'(?<!\w){re.escape(name[1:])}(?!\w)'
        return rf'(?<!\w)(?i:{re.escape(name)})(?!\w)'
    return re.compile('|'.join(part(name) for name in names)) if names else None


def _kinds(line: str, names_pattern: re.Pattern | None) -> list[str]:
    readings = line_readings(line)
    kinds = [kind for kind, pattern in KEYS if any(pattern.search(text) for text in readings)]
    if names_pattern is not None and any(names_pattern.search(text) for text in readings):
        kinds.append('private name')
    return kinds


def scan(text: str, names: list[str]) -> list[str]:
    """`<kind> at line N` for each finding in `text` (lines from 1). The secret itself is never echoed."""
    pattern = private_pattern(names)
    return [f'{kind} at line {number}' for number, line in enumerate(text.splitlines(), 1)
            for kind in _kinds(line, pattern)]


_DROPPED = ('GIT_EXTERNAL_DIFF', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR')


def _git(*args: str, cwd: Path) -> str:
    """git's output in `cwd` (the repo's top level); bytes that are not UTF-8 kept as surrogates (`line_readings`
    recovers them). A file a partial clone lacks is a failure that says what to do. GIT_EXTERNAL_DIFF dropped: an
    external diff would replace the text scanned.
    GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR dropped: `cwd` alone decides the repo (a hook's own name the same one).
    AS_SENT: `git replace` would show a stand-in commit in place of the one pushed."""
    env = {key: value for key, value in os.environ.items() if key.upper() not in _DROPPED}
    env.update(AS_SENT)
    try:
        done = git_start.git(cwd, *args, seconds=None, env=env)
    except OSError as error:
        raise GitFailed(f'git did not start: {error}') from error
    if done.returncode != 0:
        raise GitFailed(f'git {" ".join(args)} failed: {done.stderr.decode("utf-8", "replace").strip()}'
                        + lacks_files(cwd))
    return done.stdout.decode('utf-8', 'surrogateescape')


_HUNK = re.compile(r'@@+ [^@]*?\+(\d+)')


def added_lines(diff: str) -> list[tuple[str, int, str]]:
    """(path, line number in the new file, text) for each line a `-U0` diff adds. Header lines (`+++ b/...`) are
    told apart by position, so an added line that itself starts `++` is still scanned."""
    found, path, number, in_header = [], '?', 0, True
    for line in diff.split('\n'):
        if line.startswith('diff '):
            in_header = True
        elif in_header and line.startswith('+++ '):
            path = line[4:].removeprefix('b/')
        elif line.startswith('@@'):
            in_header = False
            match = _HUNK.match(line)
            number = int(match.group(1)) if match else 0
        elif not in_header and line.startswith('+'):
            found.append((path, number, line[1:]))
            number += 1
    return found


# User config must not change the text scanned: no external diff, no textconv, every path, plain colourless text.
# `-m --first-parent`: a merge shows all it brings against its first parent, its conflict resolution included;
# `log.diffMerges=separate`: `-m` means what that setting says, `off` too.
# `--ignore-submodules=none`: the setting, or `ignore` in a committed .gitmodules, hides a submodule's path.
# `--root`: a root commit shows its files even under `log.showRoot=false`.
# `core.quotePath=false`: a non-ASCII path is named as written, not in octal: the session needs it to remove the key.
SHOW = ['-c', 'core.quotePath=false', '-c', 'log.diffMerges=separate', 'show', '--no-ext-diff', '--no-textconv',
        '--no-relative', '--ignore-submodules=none', '-U0', '--no-color', '--text', '--format=',
        '-m', '--first-parent', '--root']
# Each path a commit adds, changes or renames to (F4): an empty file or a pure rename has no added line naming it.
# Modified and deleted paths left out: their names are already on the remote (M2). `-z`: names unquoted.
NAMES = ['-c', 'log.diffMerges=separate', 'show', '--no-ext-diff', '--no-relative', '--ignore-submodules=none',
         '--format=', '--name-only', '-z', '--diff-filter=ACR', '-m', '--first-parent', '--root']


def _content(label: str, text: str) -> list[tuple[str, int, str]]:
    """Every line of a whole object (blob, tag) as (label, line number, text)."""
    return [(label, number, line) for number, line in enumerate(text.split('\n'), 1)]


def _pushed_lines(server: PushAddress, ref: str, local_sha: str, root: Path) -> list[tuple[str, int, str]]:
    """(path, line number, text) for each line the ref update carries: the added lines of every new commit, a tag's
    whole text (each tag in a chain), a blob's or tree's whole content."""
    found: list[tuple[str, int, str]] = []
    sha, kind = local_sha, _git('cat-file', '-t', local_sha, cwd=root).strip()
    while kind == 'tag':
        text = _git('cat-file', '-p', sha, cwd=root)
        found += _content(f'{ref} (tag message)', text)
        target = re.match(r'object ([0-9a-f]+)', text)
        if target is None:
            raise GitFailed(f'tag {sha} names no object')
        sha = target.group(1)
        kind = _git('cat-file', '-t', sha, cwd=root).strip()
    if kind == 'commit':
        for commit in server.lacks(sha):
            found += added_lines(_git(*SHOW, commit, cwd=root))
            # As stored, and as read by the encoding its header names: a wrong header hides text from the second.
            stored = _git('cat-file', 'commit', commit, cwd=root).partition('\n\n')[2]
            shown = _git('show', '-s', '--encoding=UTF-8', '--format=%B', commit, cwd=root)
            for message in dict.fromkeys((stored.strip(), shown.strip())):
                found += _content(f'{commit[:8]} (commit message)', message)
            names = _git(*NAMES, commit, cwd=root)  # to tell a rename git compares files
            found += [(f'{path} (file name)', 1, path) for path in names.split('\0') if path]
    elif kind == 'blob':
        found += _content(ref, _git('cat-file', 'blob', sha, cwd=root))
    elif kind == 'tree':
        for entry in _git('-c', 'core.quotePath=false', 'ls-tree', '-r', '-z', sha, cwd=root).split('\0'):
            info, _, path = entry.partition('\t')
            fields = info.split(' ')
            if len(fields) == 3 and fields[1] == 'blob':
                found += _content(f'{ref}:{path}', _git('cat-file', 'blob', fields[2], cwd=root))
    else:
        raise GitFailed(f'{ref} points at a {kind or "missing object"}: not scanned')
    return found


def list_names(root: Path) -> list[str]:
    """Says how many on stderr. Every list present (P15, D3 mode off): the user list, the project list (privacy.json
    `id`), the compat `private-names.local.txt` at the worktree's root and the main checkout's (a push from a linked
    worktree still reads it). Absent = no names; present but unreadable -> ListsUnreadable naming it."""
    lists = load_lists(root, os.environ, None, required=False)
    print(f'pre-push scan: {lists_line(lists) if lists.has_file else NO_LIST}', file=sys.stderr)
    return [entry.text for entry in (*lists.user, *lists.project, *lists.compat)]


def names_apply(push_url: str, root: Path | None = None) -> bool:
    """Names count only on a push to the shared repo (the private repo may hold them). Key SHARED_URL_KEY (else, only
    while it is unset, OLD_SHARED_URL_KEY) unset, or only blank values -> every push, as before; set -> the push URL
    must normalise to one of its values.
    Match is by normalised URL spelling only: an ssh host alias, an `ssh://host:port` form or a local path to the
    shared repo counts as not shared. Any other git failure raises: the push is refused, never waved through."""
    values: list[str] = []
    env = {key: value for key, value in os.environ.items() if key.upper() not in _DROPPED}
    for key in dict.fromkeys((SHARED_URL_KEY, OLD_SHARED_URL_KEY)):
        done = git_start.git(root or Path(), 'config', '--get-all', key, seconds=None, env=env)
        if done.returncode == 1:  # key not set
            continue
        if done.returncode != 0:
            raise GitFailed(f'git config {key} failed: {done.stderr.decode("utf-8", "replace").strip()}')
        values = [value for value in done.stdout.decode('utf-8', 'replace').splitlines() if value.strip()]
        break  # set, even blank: the old key is never read past it
    if not values:  # unset, or a blank value = misconfigured: fail closed
        return True
    target = normalise_url(push_url)
    if not target:  # no URL to compare: cannot clear it
        return True
    return any(normalise_url(value) == target for value in values)


def _shown(path: str) -> str:
    return path.encode('utf-8', 'surrogateescape').decode('utf-8', 'replace')


def _ref_shown(ref: str, pattern: re.Pattern | None) -> str:
    """A ref name fit to print: listed names and keys -> `***`."""
    for hide in ([pattern] if pattern is not None else []) + [key for _, key in KEYS]:
        ref = hide.sub('***', ref)
    return _shown(ref)


def scan_push(root: Path, remote: str, url: str, lines: list[str],
              held: Held | NotGiven = NOT_GIVEN) -> list[str]:
    """Privacy mode off: a finding line for each key (always) and listed name (only on a push to the shared repo) in
    what the push carries and in its ref names. `held`: the ids the push address named (push_range). Raises on any
    failure."""
    names = list_names(root) if names_apply(url, root) else []
    pattern = private_pattern(list(dict.fromkeys(names)))
    findings: list[str] = []
    server = PushAddress(root, url, lines, held)
    for entry in lines:
        if not entry.strip():
            continue
        fields = entry.split()
        if len(fields) != 4:
            raise GitFailed(f'pre-push input not understood: {entry!r}')
        local_ref, local_sha, remote_ref, _ = fields
        if ZEROS.fullmatch(local_sha):  # ref delete: nothing pushed
            continue
        findings += [f'{_ref_shown(ref, pattern)} (ref name): {kind}'
                     for ref in dict.fromkeys((local_ref, remote_ref)) for kind in _kinds(ref, pattern)]
        findings += [f'{_ref_shown(path, pattern)}: {kind} at line {number}'  # a label holds paths, ref names: masked
                     for path, number, text in _pushed_lines(server, local_ref, local_sha, root)
                     for kind in _kinds(text, pattern)]
    return findings


def run_today(root: Path, remote: str, url: str, lines: list[str], held: Held | NotGiven = NOT_GIVEN) -> int:
    """scan_push with its exit: 0 clean, 1 findings, 2 any failure (the push is refused, never waved through)."""
    try:
        findings = scan_push(root, remote, url, lines, held)
    except Exception as error:  # any failure refuses the push
        print(f'pre-push scan failed, push refused: {error}', file=sys.stderr)
        return 2
    if findings:
        print('pre-push scan: push refused; remove these and commit again:', file=sys.stderr)
        for finding in dict.fromkeys(findings):
            print(f'  {finding}', file=sys.stderr)
        return 1
    return 0


def scan_only(root: Path, remote: str, url: str, lines: list[str], held: Held | NotGiven = NOT_GIVEN) -> int:
    """The scan the project's privacy mode asks for, its exit and words as the hook's, without the role fence: for
    sessions_push, which asks before the tests, by what the push address holds. The push's own hook still asks the
    fence."""
    try:
        mode_on = (read_config(root) or {}).get('mode', False) is not False
    except Exception as error:  # any failure refuses the push
        print(f'pre-push scan failed, push refused: {error}', file=sys.stderr)
        return 2
    if mode_on:
        import privacy_hooks
        return privacy_hooks.scan_only(root, remote, url, lines, held=held)
    return run_today(root, remote, url, lines, held=held)


def top_level() -> Path:
    """The repo's top level as git sees it from this folder (a hook's own GIT_DIR honoured)."""
    try:
        done = git_start.git(Path(), 'rev-parse', '--show-toplevel', seconds=None, env=os.environ)
    except OSError as error:
        raise GitFailed(f'git did not start: {error}') from error
    if done.returncode != 0:
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise GitFailed(f'no git work tree here: {first}')
    return Path(done.stdout.decode('utf-8', 'surrogateescape').strip())


def stdin_lines() -> list[str]:
    """git's pre-push input as UTF-8 (a ref name as written, whatever the console code page)."""
    stream = getattr(sys.stdin, 'buffer', None)
    return (stream.read().decode('utf-8', 'surrogateescape') if stream is not None else sys.stdin.read()).splitlines()


def main(argv: list[str]) -> int:
    # findings name paths as written: UTF-8 on stderr whatever the shell's code page (a tool reading it decodes UTF-8)
    reconfigure = getattr(sys.stderr, 'reconfigure', None)
    if reconfigure is not None:
        reconfigure(encoding='utf-8', errors='replace')
    remote, url = (argv[1] if len(argv) > 1 else ''), (argv[2] if len(argv) > 2 else '')
    try:
        root = top_level()
        lines = stdin_lines()
        if (read_config(root) or {}).get('mode', False) is not False:  # on, or not a bool: privacy_hooks decides
            import privacy_hooks  # only then: a copy of this file with its scan siblings alone runs mode off
            return privacy_hooks.pre_push(root, remote, url, lines)  # the role fence runs there
        refused = role_fence.push_gate(root, os.environ, lines, remote, url)
        if refused:
            return refused
    except Exception as error:  # any failure refuses the push
        print(f'pre-push scan failed, push refused: {error}', file=sys.stderr)
        return 2
    return run_today(root, remote, url, lines)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
