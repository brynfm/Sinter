"""`@path` imports of a CLAUDE.md-family or AGENTS.md file, as Claude Code expands them. Part of knowledge.py.

Imports nothing from knowledge_budget: depth and byte cap are required parameters, KB passes IMPORT_DEPTH and
READ_BYTES_CAP. Rules (code.claude.com/docs/en/memory, read 2026-12-19; rule-budget evidence, start-folders.md):
- `@path` starts a line or follows whitespace; `\\ ` keeps a space in the path; a quoted path is no import.
- Relative paths resolve against the importing file's folder; imports nest up to `depth` hops.
- Code spans and fenced blocks hold no imports.
- Outside the root (`~`, absolute, `../` out, a link out): never opened, returned as written.
- Missing target or not UTF-8 (no text file): skipped. Unreadable: Unreadable naming the path.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from knowledge_budget_files import NotUtf8, Unreadable, inside, read_inside
from knowledge_links import leads_to_network
from knowledge_notes import classified

IMPORT = re.compile(r'(?<!\S)@((?:\\ |[^\s])+)')
BACKTICKS = re.compile(r'`+')
DRIVE = re.compile(r'[A-Za-z]:[/\\]')


def without_code_spans(line: str) -> str:
    """`line` with each code span replaced by one space. Linear: a regex with a backreference backtracks
    polynomially on a long unmatched backtick run, and holds the GIL, so the start child's deadline thread cannot
    preempt it. A run of k backticks closes at the next run of exactly k; none -> that run is literal text."""
    runs = [(match.start(), match.end()) for match in BACKTICKS.finditer(line)]
    by_length: dict[int, list[int]] = {}
    for index, (start, end) in enumerate(runs):
        by_length.setdefault(end - start, []).append(index)
    next_of_length = {length: 0 for length in by_length}
    pieces: list[str] = []
    kept_from = 0
    index = 0
    while index < len(runs):
        start, end = runs[index]
        length = end - start
        candidates = by_length[length]
        pointer = next_of_length[length]
        while pointer < len(candidates) and candidates[pointer] <= index:
            pointer += 1
        next_of_length[length] = pointer
        if pointer == len(candidates):
            index += 1
            continue
        closing = candidates[pointer]
        pieces.append(line[kept_from:start])
        pieces.append(' ')
        kept_from = runs[closing][1]
        index = closing + 1
    pieces.append(line[kept_from:])
    return ''.join(pieces)


def imports_written(text: str) -> list[str]:
    """Each `@path` of `text` outside code spans and fences, as written (no `@`, `\\ ` -> space), in order."""
    found: list[str] = []
    for line, in_code in classified(text):
        if in_code:
            continue
        for match in IMPORT.finditer(without_code_spans(line)):
            written = match.group(1).replace('\\ ', ' ')
            if written[:1] not in ('"', "'", '@'):
                found.append(written)
    return found


def _lexically_inside(path: str, root: Path) -> bool:
    real_root = os.path.normcase(os.path.abspath(root))
    try:
        return os.path.commonpath([os.path.normcase(path), real_root]) == real_root
    except ValueError:  # other drive
        return False


def _target(written: str, importer: Path, root: Path) -> str | None:
    """The import's lexical absolute path, None when outside the root (never touched on disk)."""
    if written.startswith('~') or written.startswith('/') or written.startswith('\\') or DRIVE.match(written):
        return None
    path = os.path.normpath(os.path.join(os.path.abspath(importer.parent), written))
    return path if _lexically_inside(path, root) else None


def resolve(file: Path, root: Path, depth: int, cap: int) -> tuple[list[Path], list[str]]:
    """(in-root files `file` imports, directly or to `depth` hops, once each, `file` itself never; outside imports
    as written, once each). Breadth first, so a file reached at two depths counts at the nearer."""
    seen = {os.path.normcase(os.path.realpath(file))}
    inside_files: list[Path] = []
    outside: list[str] = []
    level = [file]
    for _hop in range(depth):
        following: list[Path] = []
        for importer in level:
            try:
                got = read_inside(importer, root, cap)
            except NotUtf8:
                continue
            except Unreadable:
                raise Unreadable(str(importer)) from None
            if got is None:
                continue
            for written in imports_written(got[0]):
                target = _target(written, importer, root)
                if target is None or leads_to_network(target, root) or (
                        os.path.lexists(target) and not inside(Path(target), root)):
                    if written not in outside:
                        outside.append(written)
                    continue
                key = os.path.normcase(os.path.realpath(target))
                if key in seen or not os.path.isfile(target):
                    continue
                seen.add(key)
                inside_files.append(Path(target))
                following.append(Path(target))
        level = following
    return inside_files, outside
