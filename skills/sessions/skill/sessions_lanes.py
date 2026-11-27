"""batch: the plan parser behind `sessions.py batch <plan.md>`, a read-only check that tasks marked to run at once
(`Batch: Task 1, Task 2`) touch disjoint files and do not depend on each other. This part reads the plan text: task
sections, their Files and Produces blocks, the batch marks, and the glob rules the overlap check uses.
Spec of record: the plan-batches plan, Parse rules (j207). Pure functions over text: no files, no git.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache

WINDOWS = os.name == 'nt'  # globs case-blind there, as testing.py's

TASK_HEADING = re.compile(r'### Task(?![A-Za-z0-9_])')  # a `### Task` heading, id parsed or refused
TASK_ID = re.compile(r'### Task (\d+[a-z]?)(?::|\s|$)')
HEADING = re.compile(r'#{1,3}(?:\s|$)')  # ends a task section
MARK = re.compile(r'Batch: Task (\d+[a-z]?)((?:, Task \d+[a-z]?)*)')
MARK_MEMBER = re.compile(r'\d+[a-z]?')
SPAN = re.compile(r'`([^`]+)`')
VERB = re.compile(r'\b(Create|Modify|Test|Delete|Move)\b')
AS_MODIFY = {'Delete': 'Modify', 'Move': 'Modify'}
LINE_SUFFIX = re.compile(r':\d+(?:-\d+)?$')
TOP_BULLET = re.compile(r'(?:[-*+]|\d+\.)\s')  # at column 0: a new list item, the verb does not carry into it
BULLET = re.compile(r'\s*(?:[-*+]|\d+\.)\s')
STEP = re.compile(r'\s*[-*+]\s+\[[ xX]\]')
DECORATOR = re.compile(r'@[\w.]+(?:\([^)]*\))?\s*')
NAME_END = re.compile(r'[(\s:=\[]')
NAME_LEAST = 4
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')  # a produced name; files are B1's, commands are skipped
CONSUMES = re.compile(r'\s*(?:[-*+]|\d+\.)\s+(?:\*\*)?Consumes')  # a Consumes bullet ends a Produces block


@dataclass(frozen=True)
class FileSpan:
    verb: str  # Create, Modify or Test (Delete and Move read as Modify)
    path: str  # repo-relative path or glob; `:<n>` cut, trailing `/` -> `/**`
    line: int  # 1-based, in the plan as read (BOM stripped, CRLF as LF)


@dataclass(frozen=True)
class PlanTask:
    id: str  # `1`, `2a`
    line: int  # the heading's line
    section: str  # heading through the line before the next level 1-3 heading, LF-joined, fences kept
    files: tuple[FileSpan, ...]
    produces: tuple[str, ...]  # names, in plan order, each once


@dataclass(frozen=True)
class Batch:
    number: int  # mark order from 1, refused marks counted
    line: int
    members: tuple[str, ...]  # task ids as marked


def parse_plan(text: str) -> tuple[list[PlanTask], list[Batch], list[str]]:
    """Tasks, batch marks and refusals (`Line <n>: ...`, in line order) read from a plan's text."""
    lines = _lines(text)
    fenced = _fenced(lines)
    refusals: list[tuple[int, str]] = []
    tasks: list[PlanTask] = []
    batches: list[Batch] = []
    marks = 0
    starts: list[tuple[int, str | None]] = []  # (index, id) of each level 1-3 heading; id None = not a parsed task
    for index, line in enumerate(lines):
        if fenced[index]:
            continue
        if line.startswith('Batch:'):
            marks += 1
            batch = _mark(line, marks, index + 1, refusals)
            if batch is not None:
                batches.append(batch)
        if HEADING.match(line):
            starts.append((index, _task_id(line, index + 1, refusals)))
    for position, (start, task_id) in enumerate(starts):
        if task_id is None:
            continue
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        tasks.append(_task(task_id, lines, fenced, start, end, refusals))
    refusals.sort(key=lambda refusal: refusal[0])
    return tasks, batches, [message for _line, message in refusals]


def glob_match(pattern: str, path: str) -> bool:
    """testing.py's glob translation: whole path; `**` a whole segment, `**/` zero or more folders, a last `**`
    everything below; `*` and `?` within one segment; case-blind on Windows."""
    return _compile(pattern, WINDOWS).fullmatch(path) is not None


def globs_overlap(a: str, b: str) -> bool:
    """Whether two spans can name one file: paths equal; path and glob = the glob matches; two globs = one literal
    prefix (up to the first wildcard) starts the other."""
    a_glob, b_glob = _is_glob(a), _is_glob(b)
    if a_glob and b_glob:
        a_prefix, b_prefix = _fold(_literal_prefix(a)), _fold(_literal_prefix(b))
        return a_prefix.startswith(b_prefix) or b_prefix.startswith(a_prefix)
    if a_glob:
        return glob_match(a, b)
    if b_glob:
        return glob_match(b, a)
    return _fold(a) == _fold(b)


def _lines(text: str) -> list[str]:
    if text.startswith('﻿'):
        text = text[1:]
    return text.replace('\r\n', '\n').replace('\r', '\n').split('\n')


def _fenced(lines: list[str]) -> list[bool]:
    """True for fence lines and the lines between them."""
    marks: list[bool] = []
    inside = False
    for line in lines:
        fence = line.lstrip().startswith('```')
        marks.append(inside or fence)
        if fence:
            inside = not inside
    return marks


def _mark(line: str, number: int, line_number: int, refusals: list[tuple[int, str]]) -> Batch | None:
    found = MARK.fullmatch(line.rstrip())
    if found is None:
        refusals.append((line_number, f'Line {line_number}: a batch mark reads "Batch: Task <id>, Task <id>" and '
                                      f'nothing else: {line.strip()}'))
        return None
    members = (found.group(1), *MARK_MEMBER.findall(found.group(2)))
    twice = sorted({member for member in members if members.count(member) > 1})
    if twice:
        refusals.append((line_number, f'Line {line_number}: Task {twice[0]} twice in one batch mark: {line.strip()}'))
        return None
    return Batch(number, line_number, members)


def _task_id(line: str, line_number: int, refusals: list[tuple[int, str]]) -> str | None:
    if not TASK_HEADING.match(line):
        return None
    found = TASK_ID.match(line)
    if found is None:
        refusals.append((line_number, f'Line {line_number}: a task heading reads "### Task <number>[letter]": '
                                      f'{line.strip()}'))
        return None
    return found.group(1)


def _task(task_id: str, lines: list[str], fenced: list[bool], start: int, end: int,
          refusals: list[tuple[int, str]]) -> PlanTask:
    files: list[FileSpan] = []
    produces: list[str] = []
    index = start + 1
    while index < end:
        line = lines[index]
        if fenced[index]:
            index += 1
        elif '**Files:**' in line:
            index = _files_block(task_id, lines, fenced, index, end, files, refusals)
        elif 'Produces' in line:
            index = _produces_block(lines, fenced, index, end, produces)
        else:
            index += 1
    return PlanTask(task_id, start + 1, '\n'.join(lines[start:end]), tuple(files), tuple(dict.fromkeys(produces)))


def _block_ends(line: str) -> bool:
    """Blank, `**`, or a checkbox step (`- [ ] Step 1`: plans often put steps straight under the Files line)."""
    return not line.strip() or line.lstrip().startswith('**') or STEP.match(line) is not None


def _files_block(task_id: str, lines: list[str], fenced: list[bool], start: int, end: int, files: list[FileSpan],
                 refusals: list[tuple[int, str]]) -> int:
    """Reads the block from its `**Files:**` line; returns the index after it."""
    verb: str | None = None
    index = start
    while index < end:
        line = lines[index]
        if index == start:
            text = line.split('**Files:**', 1)[1]
        elif fenced[index] or _block_ends(line):
            break
        else:
            text = line
            if TOP_BULLET.match(line):
                verb = None
        verb = _spans_with_verbs(task_id, text, verb, index + 1, files, refusals)
        index += 1
    return index


def _spans_with_verbs(task_id: str, text: str, verb: str | None, line_number: int, files: list[FileSpan],
                      refusals: list[tuple[int, str]]) -> str | None:
    """Adds each backticked span on one line with the last verb word before it; returns the verb carried on."""
    position = 0
    for found in SPAN.finditer(text):
        words = VERB.findall(text[position:found.start()])
        if words:
            verb = AS_MODIFY.get(words[-1], words[-1])
        position = found.end()
        span = found.group(1).strip()
        if verb is None:
            refusals.append((line_number, f'Line {line_number}: Task {task_id}\'s Files name {span} with no '
                                          f'Create, Modify, Test, Delete or Move word before it'))
            continue
        files.append(FileSpan(verb, _file_path(span), line_number))
    words = VERB.findall(text[position:])
    return AS_MODIFY.get(words[-1], words[-1]) if words else verb


def _file_path(span: str) -> str:
    path = LINE_SUFFIX.sub('', span)
    return path + '**' if path.endswith('/') else path


def _produces_block(lines: list[str], fenced: list[bool], start: int, end: int, produces: list[str]) -> int:
    """Reads the line holding `Produces` and the bullet lines after it; returns the index after them."""
    index = start
    while index < end:
        line = lines[index]
        if index != start and (fenced[index] or _block_ends(line) or not BULLET.match(line)
                               or CONSUMES.match(line)):
            break
        for found in SPAN.finditer(line):
            name = _produced_name(found.group(1))
            if name is not None:
                produces.append(name)
        index += 1
    return index


def _produced_name(span: str) -> str | None:
    name = DECORATOR.sub('', span.strip(), count=1) if span.strip().startswith('@') else span.strip()
    for keyword in ('class ', 'def '):
        if name.startswith(keyword):
            name = name[len(keyword):].lstrip()
    cut = NAME_END.search(name)
    if cut is not None:
        rest = name[cut.start():]
        if rest[0].isspace() and ('/' in rest or rest.lstrip().startswith('-')):
            return None  # a command line, not a name
        name = name[:cut.start()]
    return name if len(name) >= NAME_LEAST and IDENTIFIER.fullmatch(name) else None


def _is_glob(path: str) -> bool:
    return '*' in path or '?' in path


def _literal_prefix(glob: str) -> str:
    cut = re.search(r'[*?]', glob)
    return glob[:cut.start()] if cut else glob


def _fold(text: str) -> str:
    return text.casefold() if WINDOWS else text


@lru_cache(maxsize=None)
def _compile(pattern: str, case_blind: bool) -> re.Pattern[str]:
    """testing.py compile_glob's translation, lenient: a plan span is never refused for its shape (a `**` inside a
    segment reads as `*`, an empty segment as itself)."""
    segments = pattern.split('/')
    last = len(segments) - 1
    parts: list[str] = []
    for index, segment in enumerate(segments):
        if segment == '**':
            parts.append('.+' if index == last else '(?:[^/]+/)*')
            continue
        parts.append(''.join('[^/]*' if ch == '*' else '[^/]' if ch == '?' else re.escape(ch) for ch in segment))
        if index != last:
            parts.append('/')
    flags = re.DOTALL | re.IGNORECASE if case_blind else re.DOTALL
    return re.compile(''.join(parts), flags)
