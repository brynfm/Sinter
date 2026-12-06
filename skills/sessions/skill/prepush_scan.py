"""Pre-push secret scan (j68 T3, spec 2026-11-10 D11): git runs this as the body of the pre-push hook `mode autonomous`
installs, so a session's push is scanned when the user is not looking. Scans the lines a push adds for common keys and
the owner's private names (`private-names.local.txt` at the worktree root or the main checkout's root; names count
only on a push to `sinter.sharedUrl` when that key is set, keys always). Every pushed commit is scanned on its own (a key
added then removed in one push is caught), its message and the names of the files it adds or renames too, plus tag
messages and a ref that points at a blob or tree. A pattern scan catches common keys, not every secret.

Exit 1 = findings (push refused), 0 = clean, 2 = anything failed (push refused: never 0 on error). The hook runs this
file by absolute path: the skill moved -> file not found -> push refused until `mode autonomous` is run again.
Three `git show` calls per pushed commit (diff, message, names), no timeout: a push of many commits takes its time; a git that hangs hangs
the push (Ctrl+C stops it, refused). Stdlib only: runs outside the skill's imports, from the pushing repo's root."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

# Windows: an exe in the repo root (the hook's working folder) must not run in place of git.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

PRIVATE_NAMES = 'private-names.local.txt'
ZEROS = re.compile(r'0+')
KEYS = [
    ('AWS access key', re.compile(r'AKIA[0-9A-Z]{16}')),
    ('GitHub token', re.compile(r'ghp_[A-Za-z0-9]{36}')),
    ('GitHub fine-grained token', re.compile(r'github_pat_[A-Za-z0-9_]{22,}')),
    ('Anthropic key', re.compile(r'sk-ant-[A-Za-z0-9_-]{20,}')),
    ('Slack token', re.compile(r'xox[bpas]-[A-Za-z0-9-]{10,}')),
    ('private key', re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY( BLOCK)?-----')),  # RSA, EC, DSA, ENCRYPTED, PGP
    ('GitLab token', re.compile(r'glpat-[A-Za-z0-9_-]{20,}')),
    ('GitHub OAuth or app token', re.compile(r'gh[ousr]_[A-Za-z0-9]{36,}')),  # OAuth, user, server, refresh
    ('Google API key', re.compile(r'AIza[0-9A-Za-z_-]{35}')),
    ('Stripe live key', re.compile(r'[sr]k_live_[0-9A-Za-z]{24,}')),  # sk_test_ is a test key: not a secret
    ('OpenAI key', re.compile(r'sk-proj-[A-Za-z0-9_-]{20,}')),
    ('npm token', re.compile(r'npm_[A-Za-z0-9]{36}')),
    ('PyPI token', re.compile(r'pypi-AgE[A-Za-z0-9_-]{50,}')),  # a macaroon: base64 always starts AgE
]


SHARED_URL_KEY = 'sinter.sharedUrl'  # j205: git config key holding the shared repo's URL
OLD_SHARED_URL_KEY = 'cide.sharedUrl'  # reader: an earlier product name's key, read while SHARED_URL_KEY has no value
_SCHEME = re.compile(r'[a-z][a-z0-9+.-]*://')
_SCP = re.compile(r'(?:[^/@:]+@)?([^/:]{2,}):')  # git@host:path; one letter before `:` is a Windows drive


def normalise_url(url: str) -> str:
    """One form per remote (j205), so two spellings of one repo compare equal: lowercase; no scheme, no user info
    (`git@`, `user:token@`); scp form `git@host:path` -> `host/path`; no trailing `/` or `.git`."""
    text = url.strip().lower()
    scheme = _SCHEME.match(text)
    if scheme:
        text = re.sub(r'^[^/]*@', '', text[scheme.end():])
    else:
        scp = _SCP.match(text)
        if scp:
            text = f'{scp.group(1)}/{text[scp.end():]}'
    return text.rstrip('/').removesuffix('.git').rstrip('/')

class GitFailed(Exception):
    pass


def read_names(root: Path) -> list[str]:
    """Format as sinterlib/pack.py `_names` (the source; not importable here): one a line, `name` or
    `name = what text says instead`; `#` a comment. Missing or unreadable file = no names."""
    try:
        lines = (root / PRIVATE_NAMES).read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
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


def _readings(line: str) -> list[str]:
    """The line as text, plus, when it holds NUL bytes, its UTF-16 LE and BE readings: git splits a UTF-16 file at
    the `\n` byte, so a LE line after the first starts with the newline's `\0`, a BE line ends with the next one's."""
    raw = line.encode('utf-8', 'surrogateescape')
    if b'\x00' not in raw:
        return [line]
    odd = len(raw) % 2 == 1
    little = raw[1:] if odd and raw.startswith(b'\x00') else raw
    big = raw[:-1] if odd and raw.endswith(b'\x00') else raw
    return [line, little.decode('utf-16-le', 'replace'), big.decode('utf-16-be', 'replace')]


def _kinds(line: str, names_pattern: re.Pattern | None) -> list[str]:
    readings = _readings(line)
    kinds = [kind for kind, pattern in KEYS if any(pattern.search(text) for text in readings)]
    if names_pattern is not None and any(names_pattern.search(text) for text in readings):
        kinds.append('private name')
    return kinds


def scan(text: str, names: list[str]) -> list[str]:
    """`<kind> at line N` for each finding in `text` (lines from 1). The secret itself is never echoed."""
    pattern = private_pattern(names)
    return [f'{kind} at line {number}' for number, line in enumerate(text.splitlines(), 1)
            for kind in _kinds(line, pattern)]


def _git(*args: str) -> str:
    """git's output; bytes that are not UTF-8 kept as surrogates (`_readings` recovers them). GIT_EXTERNAL_DIFF
    dropped: an external diff would replace the text scanned. Replace refs off: `git replace` would show a stand-in
    commit in place of the one pushed."""
    env = {key: value for key, value in os.environ.items() if key.upper() != 'GIT_EXTERNAL_DIFF'}
    env['GIT_NO_REPLACE_OBJECTS'] = '1'
    try:
        done = subprocess.run(['git', *args], capture_output=True, env=env)
    except OSError as error:
        raise GitFailed(f'git did not start: {error}') from error
    if done.returncode != 0:
        raise GitFailed(f'git {" ".join(args)} failed: {done.stderr.decode("utf-8", "replace").strip()}')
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
# `-m --first-parent`: a merge shows all it brings against its first parent, its conflict resolution included.
# `--root`: a root commit shows its files even under `log.showRoot=false`.
# `core.quotePath=false`: a non-ASCII path is named as written, not in octal: the session needs it to remove the key.
SHOW = ['-c', 'core.quotePath=false', 'show', '--no-ext-diff', '--no-textconv', '--no-relative', '-U0', '--no-color',
        '--text', '--format=', '-m', '--first-parent', '--root']
# Each path a commit adds, changes or renames to (F4): an empty file or a pure rename has no added line naming it.
# Modified and deleted paths left out: their names are already on the remote (M2). `-z`: names unquoted.
NAMES = ['show', '--no-ext-diff', '--no-relative', '--format=', '--name-only', '-z', '--diff-filter=ACR', '-m',
         '--first-parent', '--root']


def _content(label: str, text: str) -> list[tuple[str, int, str]]:
    """Every line of a whole object (blob, tag) as (label, line number, text)."""
    return [(label, number, line) for number, line in enumerate(text.split('\n'), 1)]


def _commits(local_sha: str, remote_sha: str, remote: str) -> list[str]:
    """Each commit the push adds: past the remote's old value (a force push included), or for a new ref each not
    yet on this remote."""
    if ZEROS.fullmatch(remote_sha):
        return _git('rev-list', local_sha, '--not', f'--remotes={remote}').split()
    return _git('rev-list', f'{remote_sha}..{local_sha}').split()


def _pushed_lines(remote: str, ref: str, local_sha: str, remote_sha: str) -> list[tuple[str, int, str]]:
    """(path, line number, text) for each line the ref update carries: the added lines of every new commit, a tag's
    whole text (each tag in a chain), a blob's or tree's whole content."""
    found: list[tuple[str, int, str]] = []
    sha, kind = local_sha, _git('cat-file', '-t', local_sha).strip()
    while kind == 'tag':
        text = _git('cat-file', '-p', sha)
        found += _content(f'{ref} (tag message)', text)
        target = re.match(r'object ([0-9a-f]+)', text)
        if target is None:
            raise GitFailed(f'tag {sha} names no object')
        sha = target.group(1)
        kind = _git('cat-file', '-t', sha).strip()
    if kind == 'commit':
        for commit in _commits(sha, remote_sha, remote):
            found += added_lines(_git(*SHOW, commit))
            found += _content(f'{commit[:8]} (commit message)', _git('show', '-s', '--format=%B', commit))
            found += [(f'{path} (file name)', 1, path) for path in _git(*NAMES, commit).split('\0') if path]
    elif kind == 'blob':
        found += _content(ref, _git('cat-file', 'blob', sha))
    elif kind == 'tree':
        for entry in _git('-c', 'core.quotePath=false', 'ls-tree', '-r', '-z', sha).split('\0'):
            info, _, path = entry.partition('\t')
            fields = info.split(' ')
            if len(fields) == 3 and fields[1] == 'blob':
                found += _content(f'{ref}:{path}', _git('cat-file', 'blob', fields[2]))
    else:
        raise GitFailed(f'{ref} points at a {kind or "missing object"}: not scanned')
    return found


def _names_roots() -> list[Path]:
    """The worktree's root and the main checkout's (parent of the common git dir): the gitignored names file sits in
    the main checkout, so a push from a linked worktree still reads it."""
    top = Path(_git('rev-parse', '--show-toplevel').strip())
    common = Path(_git('rev-parse', '--path-format=absolute', '--git-common-dir').strip())
    return list(dict.fromkeys([top, common.parent]))


def names_apply(push_url: str) -> bool:
    """Names count only on a push to the shared repo (the private repo may hold them). Key SHARED_URL_KEY (else, only
    while it is unset, OLD_SHARED_URL_KEY) unset, or only blank values -> every push, as before; set -> the push URL
    must normalise to one of its values.
    Match is by normalised URL spelling only: an ssh host alias, an `ssh://host:port` form or a local path to the
    shared repo counts as not shared. Any other git failure raises: the push is refused, never waved through."""
    values: list[str] = []
    for key in dict.fromkeys((SHARED_URL_KEY, OLD_SHARED_URL_KEY)):
        done = subprocess.run(['git', 'config', '--get-all', key], capture_output=True)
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


def main(argv: list[str]) -> int:
    # findings name paths as written: UTF-8 on stderr whatever the shell's code page (a tool reading it decodes UTF-8)
    reconfigure = getattr(sys.stderr, 'reconfigure', None)
    if reconfigure is not None:
        reconfigure(encoding='utf-8', errors='replace')
    try:
        remote = argv[1] if len(argv) > 1 else ''
        counted = names_apply(argv[2] if len(argv) > 2 else '')
        names = [name for root in _names_roots() for name in read_names(root)] if counted else []
        pattern = private_pattern(list(dict.fromkeys(names)))
        findings = []
        for entry in sys.stdin.read().splitlines():
            if not entry.strip():
                continue
            fields = entry.split()
            if len(fields) != 4:
                raise GitFailed(f'pre-push input not understood: {entry!r}')
            local_ref, local_sha, _, remote_sha = fields
            if ZEROS.fullmatch(local_sha):  # ref delete: nothing pushed
                continue
            findings += [f'{_shown(path)}: {kind} at line {number}'
                         for path, number, text in _pushed_lines(remote, local_ref, local_sha, remote_sha)
                         for kind in _kinds(text, pattern)]
    except Exception as error:  # any failure refuses the push
        print(f'pre-push scan failed, push refused: {error}', file=sys.stderr)
        return 2
    if findings:
        print('pre-push scan: push refused; remove these and commit again:', file=sys.stderr)
        for finding in dict.fromkeys(findings):
            print(f'  {finding}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
