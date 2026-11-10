"""Pre-push secret scan (j68 T3, spec 2026-11-10 D11): git runs this as the body of the pre-push hook `mode autonomous`
installs, so a session's push is scanned when the user is not looking. Scans the lines a push adds for common keys and
the owner's private names (`<repo root>/private-names.local.txt`). A pattern scan catches common keys, not every secret.

Exit 1 = findings (push refused), 0 = clean, 2 = anything failed (push refused: never 0 on error). The hook runs this
file by absolute path: the skill moved -> file not found -> push refused until `mode autonomous` is run again.
Stdlib only: runs outside the skill's imports, from the pushing repo's root."""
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
    ('private key', re.compile(r'-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----')),
]


class GitFailed(Exception):
    pass


def read_names(root: Path) -> list[str]:
    """Format as cidelib/pack.py `_names` (the source; not importable here): one a line, `name` or
    `name = what text says instead`; `#` a comment. Missing or unreadable file = no names."""
    try:
        lines = (root / PRIVATE_NAMES).read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    names = (line.split('#', 1)[0].split('=', 1)[0].strip() for line in lines)
    return [name for name in names if name]


def private_pattern(names: list[str]) -> re.Pattern | None:
    """As cidelib/pack.py `private_pattern`: `name` any case, whole word; `!name` exact case, whole word; `~name` any
    case, inside a longer word too. None for no names (an empty alternation would match everything)."""
    def part(name: str) -> str:
        if name.startswith('~'):
            return f'(?i:{re.escape(name[1:])})'
        if name.startswith('!'):
            return rf'(?<!\w){re.escape(name[1:])}(?!\w)'
        return rf'(?<!\w)(?i:{re.escape(name)})(?!\w)'
    return re.compile('|'.join(part(name) for name in names)) if names else None


def _kinds(line: str, names_pattern: re.Pattern | None) -> list[str]:
    kinds = [kind for kind, pattern in KEYS if pattern.search(line)]
    if names_pattern is not None and names_pattern.search(line):
        kinds.append('private name')
    return kinds


def scan(text: str, names: list[str]) -> list[str]:
    """`<kind> at line N` for each finding in `text` (lines from 1). The secret itself is never echoed."""
    pattern = private_pattern(names)
    return [f'{kind} at line {number}' for number, line in enumerate(text.splitlines(), 1)
            for kind in _kinds(line, pattern)]


def _git(*args: str) -> str:
    try:
        done = subprocess.run(['git', *args], capture_output=True)
    except OSError as error:
        raise GitFailed(f'git did not start: {error}') from error
    if done.returncode != 0:
        raise GitFailed(f'git {" ".join(args)} failed: {done.stderr.decode("utf-8", "replace").strip()}')
    return done.stdout.decode('utf-8', 'replace')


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


def _diffs(remote: str, local_sha: str, remote_sha: str) -> list[str]:
    if ZEROS.fullmatch(remote_sha):  # new branch: each commit not yet on this remote
        commits = _git('rev-list', local_sha, '--not', f'--remotes={remote}').split()
        return [_git('show', '-U0', '--no-color', '--text', '--format=', sha) for sha in commits]
    return [_git('diff', '-U0', '--no-color', '--text', f'{remote_sha}..{local_sha}')]


def main(argv: list[str]) -> int:
    try:
        remote = argv[1] if len(argv) > 1 else ''
        root = Path(_git('rev-parse', '--show-toplevel').strip())
        pattern = private_pattern(read_names(root))
        findings = []
        for entry in sys.stdin.read().splitlines():
            if not entry.strip():
                continue
            fields = entry.split()
            if len(fields) != 4:
                raise GitFailed(f'pre-push input not understood: {entry!r}')
            _, local_sha, _, remote_sha = fields
            if ZEROS.fullmatch(local_sha):  # branch delete: nothing pushed
                continue
            for diff in _diffs(remote, local_sha, remote_sha):
                findings += [f'{path}: {kind} at line {number}' for path, number, text in added_lines(diff)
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
