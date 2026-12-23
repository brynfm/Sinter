"""batch: the plan parser behind `sessions.py batch <plan.md>`, a read-only check that tasks marked to run at once
(`Batch: Task 1, Task 2`) touch disjoint files and do not depend on each other. This part reads the plan text: task
sections, their Files and Produces blocks, the batch marks, and the glob rules the overlap check uses; then checks B1-B5
over them (batch_problems). Spec of record: the plan-batches plan, Parse rules and Checks (j207). Pure functions over
text; the command (sessions_batch) reads the plan, git's file lists and the test map, and prints.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import combinations, product
from pathlib import Path

WINDOWS = os.name == 'nt'  # globs case-blind there, as testing.py's

# a `### Task` or `### T<digit>` heading, id parsed or refused
TASK_HEADING = re.compile(r'### (?:Task(?![A-Za-z0-9_])|(?P<short>T)(?=\d))')
TASK_ID = re.compile(r'### (?:Task |T)(\d+[a-z]?)(?::|\.(?=\s|$)|\s|$)')
HEADING = re.compile(r'#{1,3}(?:\s|$)')  # ends a task section
FENCE = re.compile(r'[ \t]*(`{3,}|~{3,})(.*)')  # a fence run and the rest of its line
MARK = re.compile(r'Batch: (?:Task |T)(\d+[a-z]?)((?:, (?:Task |T)\d+[a-z]?)*)')
MARK_MEMBER = re.compile(r'\d+[a-z]?')
# reads as a mark once indent, a quote, a bullet and bold are stripped, any case: refused unless it starts `Batch:`
NEAR_MARK = re.compile(r'[ \t>]*(?:(?:[-*+]|\d+[.)])[ \t]+)?[*_ \t]*(?i:batch)[*_ \t]*:')
SPAN = re.compile(r'`([^`]+)`')
VERB = re.compile(r'\b(Create|Modify|Test|Delete|Move)\b')
ANY_VERB = re.compile(r'\b(Create|Modify|Tests?|Delete|Move)\b', re.IGNORECASE)  # in a plain `Files:` block
PLAIN_FILES = 'Files:'  # starts its line; `**Files:**` stands anywhere in one
BRACES = re.compile(r'\{([^{}]*)\}')
READ_AS = {'Delete': 'Modify', 'Move': 'Modify', 'Tests': 'Test'}
LINE_SUFFIX = re.compile(r':\d+(?:-\d+)?$')
TOP_BULLET = re.compile(r'(?:[-*+]|\d+\.)\s')  # at column 0: a new list item, the verb does not carry into it
BULLET = re.compile(r'\s*(?:[-*+]|\d+\.)\s')
STEP = re.compile(r'\s*[-*+]\s+\[[ xX]\]')
RISKY_LINE = re.compile(r'\s*(?:(?:[-*+]|\d+\.|#{1,6})\s+)?[*_]*risky(?![A-Za-z0-9_])', re.IGNORECASE)
RISKY = re.compile(RISKY_LINE.pattern + r'[*_]*:[*_\s]*(yes|no)(?![A-Za-z0-9])', re.IGNORECASE)  # any reason after it
PATH_WORD = re.compile(r'[\w.*-]*(?:[/.][\w.*-]+)+')
DECORATOR = re.compile(r'@[\w.]+(?:\([^)]*\))?\s*')
NAME_END = re.compile(r'[(\s:=\[]')
NAME_LEAST = 4
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')  # a produced name; files are B1's, commands are skipped
DOTTED = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:[.][A-Za-z_][A-Za-z0-9_]*)+')  # `pack.names_file`: the last part
BEFORE_PAREN = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)[ \t]*$')  # the identifier a `(` follows
KEYWORDS = ('class', 'def', 'async', 'function', 'export', 'default', 'const', 'let', 'var', 'fn', 'pub', 'struct',
            'enum', 'trait', 'interface', 'type', 'static', 'impl', 'public', 'private', 'protected', 'abstract')
LEADING_KEYWORD = re.compile(r'(?:' + '|'.join(KEYWORDS) + r')(?:[(][^)]*[)])?[ \t]+')  # `pub(crate) fn` too
LABEL = r'\s*(?:(?:[-*+]|\d+\.)\s+)?[*_]*'  # before a label word: a bullet, bold
INTERFACES = r'interfaces(?=\s*[:,(—–]|\s+-|\*\*|__)'  # the label, never the word in prose
CONSUMES = re.compile(r'\s*(?:[-*+]|\d+\.)\s+(?:(?:\*\*)?Consumes'  # a Consumes bullet ends a Produces block
                      r'|(?i:[*_]*' + INTERFACES + r'(?!.*\bproduces\b).*\bconsumes\b))')
PRODUCES = re.compile(r'.*Produces|(?i:' + LABEL + r'(?:produces\b|' + INTERFACES + r'.*\bproduces\b))')
INTERFACE_LINE = re.compile(LABEL + r'(?:produces\b|consumes\b|' + INTERFACES + ')', re.IGNORECASE)
SLASHED = re.compile(r'[^\s()]*/[^\s()]*')
RISKY_HEADING = re.compile(r'#.*[(\[]risky', re.IGNORECASE)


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
    # read by `batch --ready` only:
    risky: bool = False  # `Risky: yes`, or `(risky` or `[risky` in the heading
    unread: bool = False  # its Files hold a refused line
    loose: tuple[str, ...] = ()  # words of its Files outside backticks with a `/` or `.` inside
    code_names: bool = False  # a code block follows a produces label: its names are not read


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
        elif NEAR_MARK.match(line):
            refusals.append((index + 1, f'Line {index + 1}: a batch mark starts its line: '
                                        f'`Batch: Task <id>, Task <id>`: {line.strip()}'))
        if HEADING.match(line):
            starts.append((index, _task_id(line, index + 1, refusals)))
    for position, (start, task_id) in enumerate(starts):
        if task_id is None:
            continue
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        tasks.append(_task(task_id, lines, fenced, start, end, refusals))
    refusals.sort(key=lambda refusal: refusal[0])
    return tasks, batches, [message for _line, message in refusals]


def has_mark(text: str) -> bool:
    """Whether the plan holds a batch mark, good, bad or a near miss (`**Batch:**`): an unfenced line starting `Batch:`
    or matching NEAR_MARK (spec D2: none = no batch, whatever else the parser refuses; review N1, N2)."""
    lines = _lines(text)
    return any(line.startswith('Batch:') or NEAR_MARK.match(line)
               for line, fenced in zip(lines, _fenced(lines)) if not fenced)


def risky_lists(text: str, first_line: int) -> tuple[set[str], list[str]]:
    """The tasks `Risky` lines and headings name, and those lines not surely read whole (`Line <n>: ...`). A section's
    `Risky: yes` and `no` are its task's own; another line in it may mean that task, so it is reported too, unless the
    task is done (its heading stands before `first_line`)."""
    lines = _lines(text)
    fenced = _fenced(lines)
    tasks = parse_plan(text)[0]
    held: set[str] = set()
    unread: list[str] = []
    for number, line in enumerate(lines, 1):
        if fenced[number - 1] or not RISKY_LINE.match(line):
            continue
        inside = next((task for task in tasks if task.line <= number <= task.line + task.section.count(chr(10))), None)
        found = RISKY.match(line)
        if inside is not None and found is not None:
            continue
        whole = False
        if found is None or found.group(1).lower() == 'yes':
            named, whole = _risky_named(lines, fenced, number, tasks)
            held |= named
        if not whole or (inside is not None and inside.line >= first_line):
            unread.append(f'Line {number}: {line.strip()}')
    return held, unread


def _risky_named(lines: list[str], fenced: list[bool], number: int, tasks: list[PlanTask]) -> tuple[set[str], bool]:
    """The tasks the list from line `number` names, and whether that is surely all: at least one, no range, no unknown
    id, none by place, no bare id left over, no code block straight after. The list: its paragraph, and past a blank
    line while a bullet or an indented line follows (after a heading: any line)."""
    end = number
    heading = lines[number - 1].startswith('#')
    while end < len(lines) and not fenced[end] and not HEADING.match(lines[end]):
        if not lines[end].strip():
            after = next((line for line in lines[end:] if line.strip()), '')
            if not (BULLET.match(after) or after[:1].isspace() or (end == number and heading)):
                break
        end += 1
    paragraph = PlanTask('', number, chr(10).join(lines[number - 1:end]), (), ())
    text = chr(10).join(line for _number, line in _joined_lines(paragraph))
    named: set[str] = set()
    whole = RELATIVE.search(text) is None and not (end < len(lines) and fenced[end])
    for reference in _references(paragraph):
        named |= {task.id for task in tasks if _names(reference, task.id)}
        known = all(any(_names(replace(reference, names=(name,)), task.id) for task in tasks)
                    for name in reference.names)
        ranged = any(low != high for low, high, _letter in reference.names)
        whole = whole and reference.fault is None and known and not ranged
        text = text.replace(reference.text, ' ', 1)
    return named, whole and bool(named) and BARE_ID.search(text) is None


def without_lines(text: str, first: int, last: int) -> str:
    """The plan with lines first..last blanked, the numbers of the others kept."""
    return chr(10).join('' if first <= number <= last else line for number, line in enumerate(_lines(text), 1))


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


@dataclass(frozen=True)
class LaneRules:
    """`.claude/lane-rules.json` (j208, spec G6): derived = (file, from entries) rows, a lane whose Files span meets an
    entry owns the file too; unwatched = globs the landing gate ignores."""
    derived: tuple[tuple[str, tuple[str, ...]], ...]
    unwatched: tuple[str, ...]


def load_lane_rules(top: Path) -> LaneRules:
    """The rules of the repo at `top`; no file = no rules. ValueError(one line naming the fault) on a bad file."""
    path = top / '.claude' / 'lane-rules.json'
    try:
        text = path.read_bytes().decode('utf-8-sig')
    except FileNotFoundError:
        return LaneRules((), ())
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f'cannot be read: {error}'.replace(chr(10), ' ')) from None
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ValueError(f'is not valid JSON: {error}'.replace(chr(10), ' ')) from None
    if not isinstance(data, dict):
        raise ValueError('must be a JSON object holding derived and unwatched')
    for key in data:
        if key not in ('derived', 'unwatched'):
            raise ValueError(f'unknown key {key!r}; only derived and unwatched')
    derived = data.get('derived', [])
    if not isinstance(derived, list):
        raise ValueError('derived must be a list')
    rows = [_derived_row(index, row) for index, row in enumerate(derived)]
    unwatched = data.get('unwatched', [])
    if not isinstance(unwatched, list) or not all(isinstance(item, str) for item in unwatched):
        raise ValueError('unwatched must be a list of strings')
    return LaneRules(tuple(rows), tuple(unwatched))


def _derived_row(index: int, row: object) -> tuple[str, tuple[str, ...]]:
    name = f'derived[{index}]'
    if not isinstance(row, dict) or set(row) != {'file', 'from'}:
        raise ValueError(f'{name} must be an object holding exactly file and from')
    file, sources = row['file'], row['from']
    if not isinstance(file, str):
        raise ValueError(f'{name}.file must be a string')
    if not isinstance(sources, list) or not sources or not all(isinstance(item, str) for item in sources):
        raise ValueError(f'{name}.from must be a non-empty list of strings')
    if '/' not in file or any(char in file for char in '*?['):
        raise ValueError(f'{name}.file {file!r} must be one path with a folder: a / and no * ? [')
    return file, tuple(sources)


def with_derived(task: PlanTask, rules: LaneRules) -> PlanTask:
    """The task with each derived file its Files meet added as `Modify <file>` at the meeting span's line. Rows apply in
    order over the grown list; a file a span already covers (same path or a glob over it) is not added."""
    files = list(task.files)
    for file, sources in rules.derived:
        if any(globs_overlap(span.path, file) for span in files):
            continue
        meeting = next((span for span in files if any(globs_overlap(span.path, entry) for entry in sources)), None)
        if meeting is not None:
            files.append(FileSpan('Modify', file, meeting.line))
    return replace(task, files=tuple(files))


def _lines(text: str) -> list[str]:
    if text.startswith(chr(0xFEFF)):  # a BOM, never an invisible literal a tool may strip
        text = text[1:]
    return text.replace('\r\n', '\n').replace('\r', '\n').split('\n')


def _fenced(lines: list[str]) -> list[bool]:
    """True for fence lines and the lines between them. CommonMark's rule (review I3): a run of 3 or more backticks
    (no backtick after it on the line) or tildes opens; only a run of the same character, at least as long, with
    nothing but spaces after, closes; unclosed runs to the end."""
    marks: list[bool] = []
    opener: str | None = None
    for line in lines:
        found = FENCE.match(line)
        if opener is None:
            opens = found is not None and not (found.group(1)[0] == '`' and '`' in found.group(2))
            marks.append(opens)
            if opens and found is not None:
                opener = found.group(1)
            continue
        marks.append(True)
        if (found is not None and found.group(1)[0] == opener[0] and len(found.group(1)) >= len(opener)
                and not found.group(2).strip(' \t')):
            opener = None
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
    heading = TASK_HEADING.match(line)
    if heading is None:
        return None
    found = TASK_ID.match(line)
    if found is None:
        form = '### T<number>[letter]:' if heading['short'] else '### Task <number>[letter]'
        refusals.append((line_number, f'Line {line_number}: a task heading reads "{form}": '
                                      f'{line.strip()}'))
        return None
    return found.group(1)


def _task(task_id: str, lines: list[str], fenced: list[bool], start: int, end: int,
          refusals: list[tuple[int, str]]) -> PlanTask:
    files: list[FileSpan] = []
    produces: list[str] = []
    refused: list[tuple[int, str]] = []
    loose: list[str] = []
    code_names = False
    index = start + 1
    while index < end:
        line = lines[index]
        if fenced[index]:
            index += 1
        elif '**Files:**' in line or line.startswith(PLAIN_FILES):
            block = index
            index = _files_block(task_id, lines, fenced, block, end, files, refused)
            loose += [word.rstrip('.') for text in lines[block:index]
                      for word in PATH_WORD.findall(SPAN.sub(' ', text))]
        elif PRODUCES.match(line):
            index = _produces_block(lines, fenced, index, end, produces)
            code_names = code_names or _code_follows(lines, fenced, index, end)
        else:
            index += 1
    refusals += refused
    marks = [RISKY.match(lines[index]) for index in range(start + 1, end) if not fenced[index]]
    risky = RISKY_HEADING.match(lines[start]) is not None or any(
        mark is not None and mark.group(1).lower() == 'yes' for mark in marks)
    return PlanTask(task_id, start + 1, '\n'.join(lines[start:end]), tuple(files), tuple(dict.fromkeys(produces)),
                    risky, bool(refused), tuple(loose), code_names)


def _code_follows(lines: list[str], fenced: list[bool], index: int, end: int) -> bool:
    """Whether the text at `index`, a produces label's wrapped rest and blank lines passed over, is a code block."""
    while index < end and not fenced[index] and not _block_ends(lines[index]) and not BULLET.match(lines[index]):
        index += 1
    while index < end and not lines[index].strip():
        index += 1
    return index < end and fenced[index]


def _block_ends(line: str) -> bool:
    """Blank, `**`, or a checkbox step (`- [ ] Step 1`: plans often put steps straight under the Files line)."""
    return not line.strip() or line.lstrip().startswith('**') or STEP.match(line) is not None


def _files_block(task_id: str, lines: list[str], fenced: list[bool], start: int, end: int, files: list[FileSpan],
                 refusals: list[tuple[int, str]]) -> int:
    """Reads the block from its `**Files:**` or plain `Files:` line; returns the index after it. A plain one ends at an
    INTERFACE_LINE too, a path in that line's bullet still counted; the bold one reads on, as the plans already proven
    with it."""
    plain = '**Files:**' not in lines[start]
    verb: str | None = None
    index = start
    while index < end:
        line = lines[index]
        if index == start:
            text = line.split(PLAIN_FILES if plain else '**Files:**', 1)[1]
        elif fenced[index] or _block_ends(line):
            break
        elif plain and INTERFACE_LINE.match(line):
            if BULLET.match(line):
                files += [FileSpan('Modify', _file_path(path), index + 1) for span in SPAN.findall(line)
                          if SLASHED.fullmatch(span.strip()) for path in _braces_out(span.strip())]
            break
        else:
            text = line
            if TOP_BULLET.match(line):
                verb = None
        verb = _spans_with_verbs(task_id, text, verb, index + 1, files, refusals, plain)
        index += 1
    return index


def _spans_with_verbs(task_id: str, text: str, verb: str | None, line_number: int, files: list[FileSpan],
                      refusals: list[tuple[int, str]], plain: bool) -> str | None:
    """Adds each backticked span on one line with the last verb word before it; returns the verb carried on. A plain
    block takes verbs in either case and one path per word of a `{a,b}`."""
    position = 0
    for found in SPAN.finditer(text):
        verb = _last_verb(text[position:found.start()], plain) or verb
        position = found.end()
        span = found.group(1).strip()
        if verb is None:
            refusals.append((line_number, f'Line {line_number}: Task {task_id}\'s Files name {span} with no '
                                          f'Create, Modify, Test, Delete or Move word before it'))
            continue
        files += [FileSpan(verb, _file_path(path), line_number) for path in (_braces_out(span) if plain else [span])]
    return _last_verb(text[position:], plain) or verb


def _last_verb(text: str, plain: bool) -> str | None:
    words = (ANY_VERB if plain else VERB).findall(text)
    if not words:
        return None
    word = words[-1].capitalize()
    return READ_AS.get(word, word)


def _braces_out(span: str) -> list[str]:
    """`pkg/{a,b}.py` -> `pkg/a.py`, `pkg/b.py`: left whole it would meet no other task's file."""
    found = BRACES.search(span)
    if found is None or ',' not in found.group(1):
        return [span]
    return [path for word in found.group(1).split(',')
            for path in _braces_out(span[:found.start()] + word.strip() + span[found.end():])]


def _file_path(span: str) -> str:
    path = LINE_SUFFIX.sub('', span)
    return path + '**' if path.endswith('/') else path


def _produces_block(lines: list[str], fenced: list[bool], start: int, end: int, produces: list[str]) -> int:
    """Reads the line PRODUCES matches and the bullet lines after it; returns the index after them."""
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
    """The name a Produces span declares (review I2): decorators and leading keywords stripped; a span holding `(` ->
    the identifier right before it (`pack.names_file(...)` -> `names_file`); else the first word, a dotted chain ->
    its last part. None: a command line, a path, a keyword, shorter than NAME_LEAST."""
    text = span.strip()
    while text.startswith('@') and (decorator := DECORATOR.match(text)) is not None:
        text = text[decorator.end():]
    while (keyword := LEADING_KEYWORD.match(text)) is not None:
        text = text[keyword.end():]
    head = text.split('(', 1)[0]
    cut = NAME_END.search(head)
    if cut is not None and head[cut.start()].isspace():
        rest = head[cut.start():]
        if '/' in rest or rest.lstrip().startswith('-'):
            return None  # a command line, not a name
    if '(' in text:
        before = BEFORE_PAREN.search(head)
        name = before.group(1) if before is not None and '/' not in head else ''
    else:
        name = head[:cut.start()] if cut is not None else head
        name = name.rsplit('.', 1)[-1] if DOTTED.fullmatch(name) and '/' not in text else name
    if name in KEYWORDS or len(name) < NAME_LEAST or not IDENTIFIER.fullmatch(name):
        return None
    return name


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
REFERENCE_START = re.compile(r'(?<![A-Za-z0-9_])(?:T(?=\d)|(?i:tasks?)[ \t]+(?=\d))')
REFERENCE_ID = re.compile(r'(\d+)([a-z]?)')
WORD_CHAR = re.compile(r'[A-Za-z0-9_]')
# a run of , / & + ( ) and the words and, or, spaces between: `, and`, `and/or`, `(and`, `((or) 2` (reviews I2, m3)
LIST_JOINER = r'(?:[ \t]*(?:,|/|&|\+|\(|\)|and(?![A-Za-z0-9_])|or(?![A-Za-z0-9_])))+'
RANGE_JOINER = '-|–|to(?![A-Za-z0-9_])|through(?![A-Za-z0-9_])'  # hyphen, en dash, to, through
REFERENCE_TAIL = re.compile(
    r'[ \t]*(?:(?P<list>' + LIST_JOINER + r')|(?P<range>' + RANGE_JOINER + r'))[ \t]*(?:T(?=\d)|(?i:tasks?)[ \t]+)?'
    r'(?:(?P<number>\d+)(?P<letter>[a-z]?)|(?P<alone>[a-z]))(?![A-Za-z0-9_])')
ASIDE = re.compile(r'[ \t]*\(([^()]*)\)')  # `Tasks 3 (parser) and 1`: skipped when it holds no reference
RELATIVE = re.compile(r'(?<![A-Za-z0-9_])(?i:(?:previous|prior|preceding|next|following|earlier|later|last)[ \t]+tasks?'
                      r'|tasks?[ \t]+(?:above|below))(?![A-Za-z0-9_])')  # a task named by its place (review N5)


# what references leave over that may be a task: `5` in `T3 (with T4), 5.`, `t5`, the `b` of `T2a: locks, b`
BARE_ID = re.compile(r'(?<!\w)(?<!\d\.)t?\d+[a-z]?(?!\w|\.\w)|[,;/&+]\s*[b-z](?!\w)')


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


def shared_paths(members: list[PlanTask]) -> Iterator[tuple[PlanTask, FileSpan, PlanTask, FileSpan]]:
    """B1 by pair: two members' spans that can name one file."""
    for first, second in combinations(members, 2):
        for a, b in product(first.files, second.files):
            if globs_overlap(a.path, b.path):
                yield first, a, second, b


def _overlaps(prefix: str, members: list[PlanTask]) -> list[str]:
    return list(dict.fromkeys(
        f"{prefix}: Task {first.id}'s {_code(a.path)} (line {a.line}) and Task {second.id}'s {_code(b.path)} "
        f"(line {b.line}) can name the same file." for first, a, second, b in shared_paths(members)))


def _dependencies(prefix: str, members: list[PlanTask]) -> list[str]:
    return list(dict.fromkeys(f'{prefix}: {words}' for *_pair, words in dependencies(members)))


def dependencies(members: list[PlanTask]) -> Iterator[tuple[str, str | None, bool, str]]:
    """B2 by pair: (member, the other, whether the other produces a name the member uses, the refusal's words). A
    member's section naming another member, or using a name another produces; other None = a reference that names no
    id (by place, unreadable)."""
    for member in members:
        named: set[str] = set()
        for reference in _references(member):
            if reference.fault is not None:
                yield member.id, None, False, (f"Task {member.id}'s section line {reference.line}: "
                                               f"{_code(reference.text)} {reference.fault}")
                continue
            for other in members:
                if other.id != member.id and other.id not in named and _names(reference, other.id):
                    named.add(other.id)
                    yield member.id, other.id, False, (f"Task {member.id}'s section names Task {other.id} at line "
                                                       f"{reference.line} ({_code(reference.text)}).")
        for line_number, line in _joined_lines(member):
            for found in RELATIVE.finditer(line):
                yield member.id, None, False, (f"Task {member.id}'s section line {line_number}: "
                                               f"{_code(found.group(0))} names a task by its place; name the task "
                                               f"by its id.")
    for producer in members:
        for name in producer.produces:
            word = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])')
            for user in members:
                used = next((number for number, text in _scanned_lines(user) if word.search(text)), None)
                if user is not producer and used is not None:
                    yield user.id, producer.id, True, (f"Task {user.id}'s section uses {_code(name)} at line {used}, "
                                                       f"which Task {producer.id} produces.")


def _scanned_lines(task: PlanTask) -> list[tuple[int, str]]:
    """The section's lines with their plan line numbers, batch marks left out (a mark names its members)."""
    lines = task.section.split('\n')
    fenced = _fenced(lines)
    return [(task.line + index, line) for index, line in enumerate(lines)
            if fenced[index] or not line.startswith('Batch:')]


def _joined_lines(task: PlanTask) -> list[tuple[int, str]]:
    """_scanned_lines with each continuation line joined to the one before by one space, numbered by the first
    (review I1: a wrap between `Task` and its number still reads). A continuation: not blank, a bullet, a heading, a
    fence run or a `**` start; the line before not blank, a heading, a fence run or a batch mark. A wrong join only
    refuses."""
    lines = task.section.split(chr(10))
    fenced = _fenced(lines)
    joined: list[tuple[int, str]] = []
    joinable = False
    for index, line in enumerate(lines):
        if not fenced[index] and line.startswith('Batch:'):
            joinable = False  # a mark names its members: never scanned, never joined across
            continue
        fence = FENCE.match(line) is not None
        if joinable and not (BULLET.match(line) or fence or line.lstrip().startswith('**') or not line.strip()):
            first, before = joined[-1]
            joined[-1] = (first, before.rstrip() + ' ' + line.lstrip())
        else:
            joined.append((task.line + index, line))
        joinable = bool(line.strip()) and not fence and not HEADING.match(line)
    return joined


def _references(task: PlanTask) -> list[_Reference]:
    found: list[_Reference] = []
    for line_number, line in _joined_lines(task):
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
    while (tail := _tail(line, end)) is not None:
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


def _tail(line: str, end: int) -> re.Match[str] | None:
    """The joiner and next id after `end`; past a parenthetical that holds no reference (its own are found apart)."""
    tail = REFERENCE_TAIL.match(line, end)
    if tail is None and (aside := ASIDE.match(line, end)) is not None and not REFERENCE_START.search(aside.group(1)):
        tail = REFERENCE_TAIL.match(line, aside.end())
    return tail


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
    if '\\' in path:  # one file two ways on Windows (review N4)
        return ' holds a backslash; write it with / from the repo root.'
    if path.startswith('/'):
        return ' starts with /; name it from the repo root.'
    if '..' in path.split('/'):
        return ' holds a .. segment; name it from the repo root.'
    if '/' not in path and _fold(path) not in files:  # a tracked root file names itself (j500 A1)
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


SHARED = '; a structural check over every test file: mark its target `batch_shared: true` in .claude/tests.json.'


def shared_targets(members: list[PlanTask], test_paths: list[list[str]] | None
                   ) -> Iterator[tuple[list[str], PlanTask, FileSpan, PlanTask, FileSpan]]:
    """B5 by pair: two members' spans under one test target's paths; a target whose paths hold the exact pattern `**`
    is a catch-all check, not a component, and is skipped (`dir/**` is a component; review I1).
    No map -> nothing checked (the caller says so)."""
    for patterns in test_paths or []:
        if '**' in patterns:
            continue
        under = [(member, span) for member in members
                 for span in [next((span for span in member.files
                                    if any(globs_overlap(span.path, pattern) for pattern in patterns)), None)]
                 if span is not None]
        for (first, a), (second, b) in combinations(under, 2):
            yield patterns, first, a, second, b


def _target_problems(prefix: str, members: list[PlanTask], test_paths: list[list[str]] | None) -> list[str]:
    return [f"{prefix}: Task {first.id}'s {_code(a.path)} (line {a.line}) and Task {second.id}'s {_code(b.path)} "
            f"(line {b.line}) fall under one test target (paths {', '.join(map(_code, patterns))}){SHARED}"
            for patterns, first, a, second, b in shared_targets(members, test_paths)]
