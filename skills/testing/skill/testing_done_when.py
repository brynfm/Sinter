"""`testing.py done-when`: each task of a plan or brief names how it is proven. Units: `## Task`..`#### Task`
headings (other sections skipped) when the file has any, else every heading's section but background ones (Why,
Context, Goal, Summary, Notes, Report, Sources: BACKGROUND). An item = a list line (`-`,
`*`, `1.`, checkbox) plus the lines that continue it; fenced code skipped. Proven when it names:
- a command with its exit: a backticked command (or `python`/`pytest`/`git`/`npm`/`node`/`cargo ...`) beside an exit
  word (exit N, exits, green, red, pass, fail, succeeds);
- a file path (testing_refs: a known extension, a folder ending `/`, a drive);
- a number, step and task numbers (`Step 2`, `Task 1`, `T3`) aside.
Flags items naming none; exit 1 when a task has items and none is proven.
Limits: prose paragraphs are not items; a number or a file name anywhere in an item proves it (`under 3000 chars`
and `edit README.md` both pass), so a vague line beside a figure passes."""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from testing_refs import paths_in

HEADING = re.compile(r'^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$')
TASK = re.compile(r'Task\b')
BACKGROUND = re.compile(r'(?:why|background|context|goals?|summary|notes?|report|sources?)\b', re.IGNORECASE)
ITEM = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s+\S')
FENCE = re.compile(r'^\s*(```|~~~)')
STEP_LEAD = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(?:\*\*)?(?:Step\s+[\d-]+[:.]?)?(?:\*\*)?')
REFERENCE = re.compile(r'\b(?:Task|Step|Item|Stage|rev)\s+[\d.-]+|\b[TCIMN]\d+\b|\bj\d+\b', re.IGNORECASE)
NUMBER = re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?!\w)')
COMMAND_WORDS = frozenset({'python', 'python3', 'py', 'pytest', 'git', 'npm', 'npx', 'node', 'cargo', 'claude', 'gh',
                           'bash', 'sh', 'pwsh', 'powershell', 'make', 'cmake', 'ctest', 'uv', 'pip', 'tsc', 'go'})
SCRIPT = re.compile(r'\.(?:py|sh|ps1|js|mjs|cmd|bat)$')
BACKTICKED = re.compile(r'`([^`]+)`')
BARE_COMMAND = re.compile(r'\b(?:python3?|pytest|git|npm|npx|node|cargo)\s+[-\w]')
EXIT_WORD = re.compile(r'\b(?:exit(?:s|ed)?|green|red|pass(?:es|ed)?|fail(?:s|ed)?|succeed(?:s|ed)?)\b', re.IGNORECASE)
BARE_COMMIT = re.compile(r'\s*commit\.?\s*', re.IGNORECASE)
SHOWN = 120  # characters of a flagged line shown


@dataclass
class Item:
    line: int
    text: str  # its first line as written
    body: str  # every line of it, joined


@dataclass
class Unit:
    title: str
    line: int
    level: int
    items: list[Item] = field(default_factory=list)
    flagged: list[Item] = field(default_factory=list)

    @property
    def proven(self) -> bool:
        return len(self.flagged) < len(self.items)


def _has_command(body: str) -> bool:
    for span in BACKTICKED.findall(body):
        words = span.split()
        if words and (words[0] in COMMAND_WORDS or SCRIPT.search(words[0]) or words[0].startswith('--')
                      or 'testing.py' in span):  # `--one`, `--since <BASE>`: the plan's runner by its flags
            return True
    return bool(BARE_COMMAND.search(body))


def proof(body: str) -> str | None:
    """What the item names as its proof ('command+exit', 'file', 'number'), or None."""
    rest = REFERENCE.sub(' ', STEP_LEAD.sub('', body, count=1))
    if _has_command(rest) and EXIT_WORD.search(rest):
        return 'command+exit'
    if paths_in(rest):
        return 'file'
    if NUMBER.search(rest):
        return 'number'
    return None


def _sections(text: str) -> list[Unit]:
    """Every heading's section with its items, in order; items before the first heading go to an untitled one."""
    units = [Unit('(top)', 1, 0)]
    fenced = False
    current: Item | None = None
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            fenced, current = not fenced, None
            continue
        if fenced:
            continue
        heading = HEADING.match(line)
        if heading:
            units.append(Unit(heading.group(2), number, len(heading.group(1))))
            current = None
        elif ITEM.match(line):
            current = Item(number, line.strip(), line)
            units[-1].items.append(current)
        elif not line.strip():
            current = None
        elif current is not None:
            current.body += '\n' + line
    return units


def units(text: str) -> list[Unit]:
    """The units to check, each with its flagged items; a unit with no items is left out."""
    sections = _sections(text)
    if any(TASK.match(unit.title) for unit in sections):
        tasks: list[Unit] = []
        for unit in sections:
            if TASK.match(unit.title):
                tasks.append(unit)
            elif tasks and unit.level > tasks[-1].level:
                tasks[-1].items.extend(unit.items)  # a sub-heading stays in its task
            else:
                tasks.append(Unit('', unit.line, unit.level))  # closes the task; its items are not checked
        sections = [unit for unit in tasks if unit.title]
    else:
        sections = [unit for unit in sections if not BACKGROUND.match(unit.title)]
    for unit in sections:  # a bare `commit.` step is bookkeeping, not a requirement
        unit.items = [item for item in unit.items if not BARE_COMMIT.fullmatch(STEP_LEAD.sub('', item.body, count=1))]
    checked = [unit for unit in sections if unit.items]
    for unit in checked:
        unit.flagged = [item for item in unit.items if proof(item.body) is None]
    return checked


def add_parser(commands: Any) -> None:
    done_when = commands.add_parser('done-when', help='each task of a plan or brief names a command+exit, file or '
                                    'number; exit 1 when a task names none')
    done_when.add_argument('file', metavar='FILE', help='the plan or brief (markdown)')


def command(args: argparse.Namespace) -> int:
    path = Path(args.file)
    if not path.is_file():
        print(f'done-when: no such file: {path}', file=sys.stderr)
        return 2
    checked = units(path.read_text(encoding='utf-8', errors='replace'))
    if not checked:
        print(f'done-when: no list items under any heading in {path}', file=sys.stderr)
        return 2
    for unit in checked:
        if not unit.flagged:
            continue
        head = (f'NO PROOF  {unit.title}  (L{unit.line})' if not unit.proven else
                f'{unit.title}  (L{unit.line}): {len(unit.flagged)} of {len(unit.items)} items name no command+exit, '
                'file or number')
        print(head)
        for item in unit.flagged:
            print(f'  L{item.line} {item.text[:SHOWN]}')
    bare = [unit for unit in checked if not unit.proven]
    flagged = sum(len(unit.flagged) for unit in checked)
    print(f'done-when: {len(checked)} tasks, {flagged} items flagged, {len(bare)} with no proof')
    return 1 if bare else 0
