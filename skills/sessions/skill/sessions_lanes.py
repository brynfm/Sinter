"""batch: the plan parser behind `sessions.py batch <plan.md>`, a read-only check that tasks marked to run at once
(`Batch: Task 1, Task 2`) touch disjoint files and do not depend on each other. This part reads the plan text: task
sections, their Files and Produces blocks, the batch marks, and the glob rules the overlap check uses; then checks B1-B5
over them (batch_problems). Spec of record: the plan-batches plan, Parse rules and Checks (j207). The parser and the
checks are pure functions over text; run_batch (the end of the file) reads the plan, git's file lists and the test map,
prints, and is read-only.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sessions_base import NO_WINDOW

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
    a_glob, b_glob = is_glob(a), is_glob(b)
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


def is_glob(path: str) -> bool:
    """A span holding `*` or `?`."""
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


# Checks B1-B5 (the plan's Checks): whether a batch mark is safe to run as parallel lanes. Pure: the caller gathers
# tracked paths, the spans git ignores and the test targets' path lists.

BATCH_MOST = 3  # members a batch may hold; fixed, not the day's at-once
REFERENCE_START = re.compile(r'(?<![A-Za-z0-9_])(?:T(?=\d)|(?i:tasks?) (?=\d))')
REFERENCE_ID = re.compile(r'(\d+)([a-z]?)')
WORD_CHAR = re.compile(r'[A-Za-z0-9_]')
# a run of , / & + ( and the words and, or, spaces between: `, and`, `and/or`, `(and` (review I2)
LIST_JOINER = r'(?:[ \t]*(?:,|/|&|\+|\(|and(?![A-Za-z0-9_])|or(?![A-Za-z0-9_])))+'
RANGE_JOINER = '-|–|to(?![A-Za-z0-9_])|through(?![A-Za-z0-9_])'  # hyphen, en dash, to, through
REFERENCE_TAIL = re.compile(
    r'[ \t]*(?:(?P<list>' + LIST_JOINER + r')|(?P<range>' + RANGE_JOINER + r'))[ \t]*(?:T(?=\d)|(?i:tasks?) )?'
    r'(?:(?P<number>\d+)(?P<letter>[a-z]?)|(?P<alone>[a-z]))(?![A-Za-z0-9_])')


@dataclass(frozen=True)
class _Reference:
    text: str  # the token as written, tail included
    line: int
    names: tuple[tuple[int, int, str], ...]  # (low, high, letter); letter '' names every <n> and <n><letter>
    fault: str | None  # why the token refuses; None = it reads


def batch_problems(tasks: list[PlanTask], batches: list[Batch], tracked: set[str], ignored: set[str],
                   test_paths: list[list[str]] | None) -> dict[int, list[str]]:
    """Each batch's refusals by its number (every batch keyed; empty = safe). tracked = repo paths git tracks;
    ignored = the spans git ignores; test_paths = each test target's `paths`, None = no map (B5 skipped)."""
    problems: dict[int, list[str]] = {}
    for batch in batches:
        members = [found[0] for found in ([task for task in tasks if task.id == member] for member in batch.members)
                   if len(found) == 1]  # unknown or duplicated ids are B3's; the other checks skip them
        prefix = f'Batch {batch.number}'
        problems[batch.number] = [*_mark_problems(batch, batches, tasks), *_overlaps(prefix, members),
                                  *_dependencies(prefix, members), *_tree_problems(prefix, members, tracked, ignored),
                                  *_target_problems(prefix, members, test_paths)]
    return problems


def _code(text: str) -> str:
    return '`' + text + '`'


def _mark_problems(batch: Batch, batches: list[Batch], tasks: list[PlanTask]) -> list[str]:
    """B3: member count, unknown and duplicated ids, a task in two marks, members apart in plan order."""
    prefix = f'Batch {batch.number} (line {batch.line})'
    problems: list[str] = []
    count = len(batch.members)
    if count < 2 or count > BATCH_MOST:
        problems.append(f'{prefix}: {count} member{"" if count == 1 else "s"}; a batch holds 2 to {BATCH_MOST} '
                        f'tasks.')
    positions: list[int] = []
    for member in batch.members:
        found = [index for index, task in enumerate(tasks) if task.id == member]
        if not found:
            problems.append(f'{prefix}: Task {member} has no task heading in the plan.')
        elif len(found) > 1:
            lines = ', '.join(str(tasks[index].line) for index in found)
            problems.append(f'{prefix}: Task {member} has {len(found)} headings (lines {lines}).')
        else:
            positions.append(found[0])
        for other in batches:
            if other is not batch and member in other.members:
                problems.append(f'{prefix}: Task {member} is also in Batch {other.number} (line {other.line}).')
    if positions and len(positions) == count:
        between = [task.id for index, task in enumerate(tasks)
                   if min(positions) < index < max(positions) and index not in positions]
        if between:
            names = ', '.join(f'Task {member}' for member in batch.members)
            gap = ', '.join(f'Task {task_id}' for task_id in between)
            problems.append(f'{prefix}: {names} are not next to each other in plan order; {gap} '
                            f'sit{"s" if len(between) == 1 else ""} between.')
    return problems


def _overlaps(prefix: str, members: list[PlanTask]) -> list[str]:
    """B1: two members' spans that can name one file."""
    problems: list[str] = []
    for position, first in enumerate(members):
        for second in members[position + 1:]:
            for a in first.files:
                for b in second.files:
                    if globs_overlap(a.path, b.path):
                        problem = (f"{prefix}: Task {first.id}'s {_code(a.path)} (line {a.line}) and "
                                   f"Task {second.id}'s {_code(b.path)} (line {b.line}) can name the same file.")
                        if problem not in problems:
                            problems.append(problem)
    return problems


def _dependencies(prefix: str, members: list[PlanTask]) -> list[str]:
    """B2: a member's section naming another member, or using a name another member produces."""
    problems: list[str] = []
    for member in members:
        named: set[str] = set()
        for reference in _references(member):
            if reference.fault is not None:
                problem = (f"{prefix}: Task {member.id}'s section line {reference.line}: {_code(reference.text)} "
                           f"{reference.fault}")
                if problem not in problems:
                    problems.append(problem)
                continue
            for other in members:
                if other.id != member.id and other.id not in named and _names(reference, other.id):
                    named.add(other.id)
                    problems.append(f"{prefix}: Task {member.id}'s section names Task {other.id} at line "
                                    f"{reference.line} ({_code(reference.text)}).")
    for producer in members:
        for name in producer.produces:
            word = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])')
            for user in members:
                line = next((number for number, text in _scanned_lines(user) if word.search(text)), None)
                if user is not producer and line is not None:
                    problems.append(f"{prefix}: Task {user.id}'s section uses {_code(name)} at line {line}, which "
                                    f"Task {producer.id} produces.")
    return problems


def _scanned_lines(task: PlanTask) -> list[tuple[int, str]]:
    """The section's lines with their plan line numbers, batch marks left out (a mark names its members)."""
    lines = task.section.split('\n')
    fenced = _fenced(lines)
    return [(task.line + index, line) for index, line in enumerate(lines)
            if fenced[index] or not line.startswith('Batch:')]


def _references(task: PlanTask) -> list[_Reference]:
    found: list[_Reference] = []
    for line_number, line in _scanned_lines(task):
        position = 0
        while (start := REFERENCE_START.search(line, position)) is not None:
            reference, position = _reference(line, start.start(), start.end(), line_number)
            found.append(reference)
    return found


def _reference(line: str, start: int, id_start: int, line_number: int) -> tuple[_Reference, int]:
    """One token from its start (`T`, `Task `, `Tasks `) through its tail; returns it and the index after it."""
    head = REFERENCE_ID.match(line, id_start)
    assert head is not None  # the start's lookahead saw a digit
    end = head.end()
    if end < len(line) and WORD_CHAR.match(line, end):
        stop = _word_end(line, end)
        return _Reference(line[start:stop], line_number, (), 'does not read as a task reference.'), stop
    last = (int(head.group(1)), head.group(2))
    names = [(last[0], last[0], last[1])]
    fault: str | None = None
    while (tail := REFERENCE_TAIL.match(line, end)) is not None:
        if tail['alone'] and not last[1]:
            break  # `T2 - a note`: prose after the id
        number, letter = (last[0], tail['alone']) if tail['alone'] else (int(tail['number']), tail['letter'])
        end = tail.end()
        if tail['range'] is not None:
            if last[1] or letter:
                fault = 'is a range with a lettered end; name each task.'
            names.append((min(last[0], number), max(last[0], number), ''))
        else:
            names.append((number, number, letter))
        last = (number, letter)
    return _Reference(line[start:end], line_number, () if fault else tuple(names), fault), end


def _word_end(line: str, index: int) -> int:
    while index < len(line) and WORD_CHAR.match(line, index):
        index += 1
    return index


def _names(reference: _Reference, task_id: str) -> bool:
    found = REFERENCE_ID.fullmatch(task_id)
    if found is None:
        return False
    number, letter = int(found.group(1)), found.group(2)
    return any(low <= number <= high and named in ('', letter) for low, high, named in reference.names)


def _tree_problems(prefix: str, members: list[PlanTask], tracked: set[str], ignored: set[str]) -> list[str]:
    """B4: each member's spans against the tracked tree and git's ignore rules."""
    files = {_fold(path) for path in tracked}
    folders = {_fold(path[:index]) for path in tracked for index, char in enumerate(path) if char == '/'}
    problems: list[str] = []
    for member in members:
        if not member.files:
            problems.append(f'{prefix}: Task {member.id} (line {member.line}) names no files; a batch member lists '
                            f'its files under **Files:**.')
        for span in member.files:
            fault = _span_fault(span, tracked, files, folders, ignored)
            if fault is not None:
                problems.append(f"{prefix}: Task {member.id}'s {span.verb} {_code(span.path)} (line {span.line})"
                                f"{fault}")
    return problems


def _span_fault(span: FileSpan, tracked: set[str], files: set[str], folders: set[str],
                ignored: set[str]) -> str | None:
    """The text after a span's name in its refusal, or None when the span is sound."""
    path = span.path
    if '/' not in path:
        return ' has no folder; name it from the repo root.'
    if path in ignored:
        return ' is ignored by git.'
    if span.verb == 'Create':
        if is_glob(path):  # its folder = the path up to the first wildcard segment, which must exist (review m1)
            segments = path.split('/')
            literal = segments[:next(index for index, segment in enumerate(segments) if is_glob(segment))]
            parent = '/'.join(literal)
        elif _fold(path) in files:
            return ' is already tracked; list it under Modify.'
        else:
            parent = path.rsplit('/', 1)[0]
        if parent and _fold(parent) not in folders:
            return f': folder {_code(parent)} holds no tracked file.'
        return None
    if is_glob(path):
        return None if any(glob_match(path, tracked_path) for tracked_path in tracked) else ' matches no tracked file.'
    if _fold(path) in files:
        return None
    return ' is not a tracked file' + ('; new file: list it under Create.' if span.verb == 'Test' else '.')


def _target_problems(prefix: str, members: list[PlanTask], test_paths: list[list[str]] | None) -> list[str]:
    """B5: two members' spans under one test target's paths; a target whose paths hold the exact pattern `**` is a
    catch-all check, not a component, and is skipped (`dir/**` is a component; review I1).
    No map -> nothing checked (the caller says so)."""
    problems: list[str] = []
    for patterns in test_paths or []:
        if '**' in patterns:
            continue
        under = [(member, span) for member in members
                 for span in [next((span for span in member.files
                                    if any(globs_overlap(span.path, pattern) for pattern in patterns)), None)]
                 if span is not None]
        listed = ', '.join(_code(pattern) for pattern in patterns)
        for position, (first, a) in enumerate(under):
            for second, b in under[position + 1:]:
                problems.append(f"{prefix}: Task {first.id}'s {_code(a.path)} (line {a.line}) and Task {second.id}'s "
                                f"{_code(b.path)} (line {b.line}) fall under one test target (paths {listed}).")
    return problems


# -- the command: `sessions.py batch <plan.md>` --------------------------------------------------------------------

GIT_SECONDS = 60
NO_BATCH = 'No batch: every task runs in order.'
NO_MAP = ' Component independence not checked.'


class _Stop(Exception):
    """A usage or environment fault: printed, exit 2."""


def run_batch(folder: Path, plan: Path) -> int:
    """`batch <plan>`: parse the plan, prove each Batch mark against git's files and the test map, print. Exit 0 = every
    mark safe (each pass line, then its run-and-land steps; no mark = `No batch`); 1 = refusals (all listed, each good
    batch's pass line, no steps); 2 = usage: not a repo, unreadable plan, malformed `.claude/tests.json`."""
    try:
        top = _top(folder)
        plan_path = plan if plan.is_absolute() else folder / plan
        try:
            text = plan_path.read_bytes().decode('utf-8')
        except (OSError, UnicodeDecodeError) as error:
            raise _Stop(f'Cannot read the plan {plan}: {error}') from None
        tasks, batches, parse_refusals = parse_plan(text)
        members = [task for batch in batches for member in batch.members for task in tasks if task.id == member]
        tracked = _tracked(top)
        ignored = _ignored(top, [span.path for task in members for span in task.files])
        test_paths = _test_paths(top)
    except _Stop as stop:
        print(str(stop))
        return 2
    problems = batch_problems(tasks, batches, tracked, ignored, test_paths)
    if not batches and not parse_refusals:
        print(NO_BATCH)
        return 0
    refused = bool(parse_refusals) or any(problems.values())
    lines: list[str] = list(parse_refusals)
    for batch in batches:
        if problems[batch.number]:
            lines.extend(problems[batch.number])
            continue
        lines.append(_pass_line(batch, tasks, test_paths))
        if not refused:
            lines.extend(procedure(batch, plan_path, top))
    print('\n'.join(lines))
    return 1 if refused else 0


LANE_USAGE = 'Usage: sessions.py batch --lane-paths <plan.md> <task id> <base>..<head> [--repo <path>]'


def run_batch_command(folder: Path, plan: Path, lane_paths: bool, task_id: str | None, range_text: str | None,
                      repo: str | None) -> int:
    """The `batch` dispatch: `--lane-paths` -> run_lane_paths, else run_batch; extra words or `--repo` without it = 2."""
    if lane_paths:
        return run_lane_paths(folder, plan, task_id or '', range_text or '', Path(repo) if repo else None)
    if task_id or range_text or repo:
        print(LANE_USAGE)
        return 2
    return run_batch(folder, plan)


def outside_paths(task: PlanTask, changed: Iterable[str]) -> list[str]:
    """The changed paths no Files span of the task names (a plain span = that path, a glob span = glob_match), sorted."""
    def inside(path: str) -> bool:
        return any(glob_match(span.path, path) if is_glob(span.path) else _fold(span.path) == _fold(path)
                   for span in task.files)
    return sorted({path for path in changed if not inside(path)})


def run_lane_paths(folder: Path, plan: Path, task_id: str, range_text: str, repo: Path | None) -> int:
    """`batch --lane-paths`: every path any commit of `<base>..<head>` touched (git log, so a file added then deleted
    still counts; plus the two-dot diff) must lie within the task's Files. Exit 0 = `Within Task <id>'s files: <k>
    paths.`; 1 = `Outside Task <id>'s files:` and each path a line; 2 = usage, unknown or twice-headed task, bad or three-dot range, not a repo."""
    if not task_id or not range_text or range_text.startswith('-') or '..' not in range_text or '...' in range_text:
        print(LANE_USAGE)
        return 2
    try:
        plan_path = plan if plan.is_absolute() else folder / plan
        try:
            text = plan_path.read_bytes().decode('utf-8')
        except (OSError, UnicodeDecodeError) as error:
            raise _Stop(f'Cannot read the plan {plan}: {error}') from None
        found = [task for task in parse_plan(text)[0] if task.id == task_id]
        if not found:
            raise _Stop(f'Task {task_id} is not in the plan {plan}.')
        if len(found) > 1:
            lines = ' and '.join(str(task.line) for task in found)
            raise _Stop(f'Task {task_id} has two headings in the plan {plan} (lines {lines}): which Files list?')
        top = _top(folder if repo is None else (repo if repo.is_absolute() else folder / repo))
        changed = _changed(top, range_text)
    except _Stop as stop:
        print(str(stop))
        return 2
    outside = outside_paths(found[0], changed)
    if outside:
        print(chr(10).join([f"Outside Task {task_id}'s files:", *outside]))
        return 1
    print(f"Within Task {task_id}'s files: {len(changed)} paths.")
    return 0


def _changed(top: Path, range_text: str) -> set[str]:
    """Paths touched in the range: the union of its commits' names and the two-dot diff, renames as delete + add."""
    changed: set[str] = set()
    for args in (('log', '-z', '--name-only', '--no-renames', '--format=', range_text, '--'),
                 ('diff', '-z', '--name-only', '--no-renames', range_text, '--')):
        ran = _git(top, *args)
        if ran.returncode != 0:
            raise _Stop(f'Bad range {range_text}: {_text(ran.stderr)}')
        changed |= _nul_list(ran.stdout)
    return changed


def _pass_line(batch: Batch, tasks: list[PlanTask], test_paths: list[list[str]] | None) -> str:
    names = ', '.join(f'Task {member}' for member in batch.members)
    paths = {span.path for task in tasks if task.id in batch.members for span in task.files}
    return (f'Batch {batch.number}: {names}: disjoint ({len(paths)} paths), no dependency.'
            + (NO_MAP if test_paths is None else ''))


def procedure(batch: Batch, plan: Path, main_tree: Path | None = None) -> list[str]:
    """Spec D3 steps 1-6 for one batch, with its real task ids and the plan's path; the only copy of this text.
    main_tree = the repo's top (report and output files go under its temp/); omitted -> `<main tree>`."""
    names = ', '.join(f'Task {member}' for member in batch.members)
    tree = main_tree.as_posix() if main_tree is not None else '<main tree>'
    shown = _shown(plan, main_tree)
    prefix = f'Batch {batch.number}'
    arrows = '; '.join(f'Task {member} -> agent <agent id>' for member in batch.members)
    files = '; '.join(f'Task {member}: {tree}/temp/batch{batch.number}-task-{member}-report.md and '
                      f'{tree}/temp/batch{batch.number}-task-{member}-run.txt' for member in batch.members)
    order = ', then '.join(f'Task {member}' for member in batch.members)
    return [
        f'Run and land {prefix} ({names}):',
        f'1. Ledger (SDD progress.md) line before dispatch: `{prefix}: BASE <main HEAD sha>; status <status hash>; '
        f'{arrows}` (agent id added once dispatched). Status hash, in the main tree: `git status --porcelain -- . '
        f'":(exclude){shown}" ":(exclude)<ledger path>" | git hash-object --stdin`. handoff.md names the open batch.',
        f'2. Dispatch {names} in one message: `lean-worker`, `isolation: "worktree"`. Briefs: the task brief; tests via '
        f'`testing.py run --one ...` only (never the tiered run: its locks and busy gate would pause the lanes); report '
        f'and output files at absolute paths under the main tree, the task id in each name ({files}); commits with '
        f'`git -c gc.auto=0`; no sessions.py state commands.',
        f'3. Land one at a time, plan order ({order}), controller only: lane tree clean (`git -C <tree> status '
        f"--porcelain` empty, else resume its builder); main status hash = the ledger's snapshot; `git -C <tree> rebase "
        f'<main HEAD>` (conflict: abort, resume the builder to repair in its tree, land it last); then in the main '
        f'tree `sessions.py batch --lane-paths {shown} <task id> <main HEAD>..<branch>` (exit 1 = not landed, resume '
        f'the builder); in the lane tree `testing.py run --since <main HEAD>`: exit 0 lands; 75 = hold, ledger line, '
        f'the user told once; 2 or 3 = not landed, reported; `LAND_BASE` = main HEAD, then `git merge --ff-only <branch>` in the main tree; '
        f'ledger line `Task <id>: landed <LAND_BASE>..<head>`.',
        "4. Task review on `LAND_BASE..HEAD`; the review brief quotes the landing run's record line "
        "(`testing.py status --json`). Fix rounds resume the lane's builder in its tree; each round lands again by "
        'step 3.',
        '5. Task closed: `sessions.py worktrees --clean agent-<id>`. A lane given up: its task is rebuilt in order after '
        'the batch; then `git worktree unlock` and `remove`, and `git branch -D worktree-agent-<id>` after '
        '`git log main..<branch>` shows only the given-up commits (ledger line). Builder gone without a report: '
        'resume it (usage-limit rule); else a fresh builder in the same tree.',
        '6. After a controller compaction an open Batch line in the ledger means: inspect each lane (`git -C <tree> '
        'status`, `git log BASE..<branch>`), never re-dispatch. During a batch the controller commits nothing to main '
        'but landings.',
    ]


def _shown(plan: Path, main_tree: Path | None) -> str:
    """The plan's path as printed: relative to the main tree when inside it (the commands run there)."""
    if main_tree is not None:
        try:
            return plan.resolve().relative_to(main_tree.resolve()).as_posix()
        except (ValueError, OSError):
            pass
    return plan.as_posix()


def _git(folder: Path, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(['git', *args], cwd=folder, capture_output=True, input=data, timeout=GIT_SECONDS,
                              stdin=None if data is not None else subprocess.DEVNULL,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _Stop(f'git {args[0]} failed: {error}') from None


def _text(raw: bytes) -> str:
    return raw.decode('utf-8', errors='replace').strip()


def _top(folder: Path) -> Path:
    ran = _git(folder, 'rev-parse', '--show-toplevel')
    if ran.returncode != 0 or not _text(ran.stdout):
        raise _Stop(f'Not a git repository: {folder}')
    return Path(_text(ran.stdout))


def _nul_list(raw: bytes) -> set[str]:
    return {path for path in raw.decode('utf-8', errors='replace').split(chr(0)) if path}


def _tracked(top: Path) -> set[str]:
    ran = _git(top, 'ls-files', '-z')
    if ran.returncode != 0:
        raise _Stop(f'git ls-files failed: {_text(ran.stderr)}')
    return _nul_list(ran.stdout)


def _inside_repo(path: str) -> bool:
    """Whether git check-ignore can take it: a relative path that stays under the top (else it exits 128)."""
    return bool(path) and not path.startswith(('/', '..')) and not re.match(r'[A-Za-z]:', path)


def _ignored(top: Path, paths: list[str]) -> set[str]:
    """The given spans (exact strings) git ignores: `git check-ignore --stdin -z`."""
    asked = sorted({path for path in paths if _inside_repo(path)})
    if not asked:
        return set()
    ran = _git(top, 'check-ignore', '--stdin', '-z', data=(chr(0).join(asked) + chr(0)).encode('utf-8'))
    if ran.returncode not in (0, 1):
        raise _Stop(f'git check-ignore failed: {_text(ran.stderr)}')
    return _nul_list(ran.stdout)


def _test_paths(top: Path) -> list[list[str]] | None:
    """Each test target's `paths` from `.claude/tests.json`; None = the file is absent (no map)."""
    path = top / '.claude' / 'tests.json'
    try:
        data = json.loads(path.read_bytes().decode('utf-8-sig'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise _Stop(f'.claude/tests.json cannot be read: {error}') from None
    targets = data.get('targets', []) if isinstance(data, dict) else None
    if not isinstance(targets, list):
        raise _Stop('.claude/tests.json: targets must be a list.')
    found: list[list[str]] = []
    for index, target in enumerate(targets):
        paths = target.get('paths') if isinstance(target, dict) else None
        if not isinstance(paths, list) or not all(isinstance(item, str) for item in paths):
            raise _Stop(f'.claude/tests.json: targets[{index}].paths must be a list of strings.')
        found.append(list(paths))
    return found
