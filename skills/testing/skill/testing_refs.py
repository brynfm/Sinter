"""What a file path looks like in a markdown line (review ledgers, plans, briefs): a name with a known extension, a
folder ending `/`, or a drive path. `x.py:12-30` and `x.py::test_name` name x.py. Shared by `findings` and
`done-when`; existence is the caller's business."""
from __future__ import annotations

import re

EXTENSIONS = frozenset({'py', 'pyi', 'ts', 'tsx', 'mts', 'cts', 'js', 'mjs', 'cjs', 'jsx', 'md', 'json', 'jsonl', 'txt',
                        'toml', 'yaml', 'yml', 'rs', 'c', 'cc', 'cpp', 'h', 'hpp', 'ps1', 'sh', 'cmd', 'bat', 'html',
                        'css', 'csv', 'ini', 'cfg', 'diff', 'patch', 'xml', 'lock', 'bundle', 'sql', 'db', 'log'})
TOKEN_STRIP = '`\'"()[]{}<>,;*'
LOCATION = re.compile(r'(?:::.*|:\d+(?:[-:]\d+)?)$')
DRIVE = re.compile(r'^[A-Za-z]:[\\/]')
PATH_CHARACTERS = re.compile(r'[\w./~:@+-]+')


def paths_in(text: str) -> list[str]:
    """Path-like tokens, first-seen order, `/` separators."""
    found: list[str] = []
    for raw in text.split():
        token = raw.strip(TOKEN_STRIP).rstrip('.:').strip(TOKEN_STRIP)
        token = LOCATION.sub('', token).replace('\\', '/')
        if not token or '://' in token or not PATH_CHARACTERS.fullmatch(token):
            continue
        name = token.rsplit('/', 1)[-1]
        extension = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
        folder = token.endswith('/') and '/' in token.rstrip('/')
        if (extension in EXTENSIONS or folder or DRIVE.match(token)) and token not in found:
            found.append(token)
    return found
