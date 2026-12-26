"""The two ignore files a setup touches: .graphifyignore (what the graph leaves out) and git's info/exclude (keeps the
graph out of commits). Only our own marked file and lines are ever taken back."""
from __future__ import annotations

import os
from pathlib import Path

import graph_fresh
import graph_install
from graph_install import SetupError

IGNORE_MARKER = '# Sinter code graph: graph.py remove deletes this file'
# Root folders only: a source folder deeper down may be called docs. Build output: upstream leaves it out itself.
IGNORE_TEXT = '\n'.join([IGNORE_MARKER, '/docs/', '/third-party/', '*.min.js', ''])
EXCLUDE_MARKER = b'# Sinter code graph: graph.py remove deletes these lines'
# The user's last line had no line end: we added one, remove takes it back.
EXCLUDE_MARKER_JOINED = EXCLUDE_MARKER + b' (and the line end above)'
EXCLUDE_LINES = (graph_fresh.GRAPH_DIR.encode() + b'/', graph_fresh.IGNORE_FILE.encode())


def exclude_file(main: Path) -> Path:
    # Not --git-path: it answers with links already followed.
    common = graph_fresh.git(main, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    if common is None:
        raise SetupError('git did not name its exclude file; nothing changed', 1)
    path = Path(common.rstrip('\r\n')) / 'info' / 'exclude'
    if linked := next((place for place in (path.parent, path) if graph_fresh.is_link(place)), None):
        raise SetupError(f'{linked} is a link; nothing changed')
    return path


def add_exclude_lines(path: Path) -> bool:
    old = path.read_bytes() if path.exists() else b''
    present = {line.rstrip() for line in old.splitlines()}
    missing = [line for line in EXCLUDE_LINES if line not in present]
    if missing:
        joined = bool(old) and not old.endswith((b'\n', b'\r'))
        block = [EXCLUDE_MARKER_JOINED if joined else EXCLUDE_MARKER, *missing]
        graph_install.write_file(path, old + (b'\n' if joined else b'') + b''.join(line + b'\n' for line in block))
    return bool(missing)


def drop_exclude_lines(path: Path) -> None:
    """Our marker and our lines right under it; every other byte stays, a user's own graphify-out/ line too."""
    if not path.exists():
        return
    lines = path.read_bytes().splitlines(keepends=True)
    kept: list[bytes] = []
    index = 0
    while index < len(lines):
        marker = lines[index].rstrip(b'\r\n')
        index += 1
        if marker not in (EXCLUDE_MARKER, EXCLUDE_MARKER_JOINED):
            kept.append(lines[index - 1])
            continue
        ours = set(EXCLUDE_LINES)
        while index < len(lines) and lines[index].rstrip(b'\r\n') in ours:
            ours.remove(lines[index].rstrip(b'\r\n'))
            index += 1
        if marker == EXCLUDE_MARKER_JOINED and index == len(lines) and kept:
            kept[-1] = kept[-1].removesuffix(b'\n')
    if len(kept) != len(lines):
        graph_install.write_file(path, b''.join(kept))


def add_ignore_file(path: Path) -> bool:
    try:
        with path.open('x', encoding='utf-8', newline='\n') as out:  # x: an existing file or link is left alone
            out.write(IGNORE_TEXT)
    except FileExistsError:
        return False
    return True


def drop_ignore_file(main: Path) -> bool:
    """Only a plain file with our first line that git does not track. False = a file is left."""
    path = main / graph_fresh.IGNORE_FILE
    if not os.path.lexists(path):
        return True
    if graph_fresh.is_link(path) or not path.is_file():
        return False
    with path.open('rb') as handle:
        first = handle.readline().rstrip(b'\r\n')
    if first != IGNORE_MARKER.encode() or graph_fresh.git(main, 'ls-files', '-z', '--', path.name) != '':
        return False
    path.unlink()
    return True
