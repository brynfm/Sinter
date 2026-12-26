"""Job stages (spec 2026-10-15 "Stage 2"): which stage a workflow skill, plan script or gate command moves a
session's job to, and which job. The coordinator mod reports each such call of a session's main loop to `sessions.py
job --event-file`; this module reads it and moves the rows through sessions_store (R15)."""
from __future__ import annotations

import dataclasses
import os
import re
import sys
from collections.abc import Iterable, Sequence
from datetime import datetime
from pathlib import Path

import sessions_fold  # a job made current lists its folded jobs (j478 S)
import sessions_next
import sessions_store as store
from sessions_base import _parse_stamp

TITLE_MAX = 200  # sessions.py's LINE_MAX: a job's title is one line
SKILL_STAGES = {'brainstorming': 'spec', 'writing-plans': 'plan', 'executing-plans': 'build',
                'subagent-driven-development': 'build', 'requesting-code-review': 'review', 'code-review': 'review',
                'security-review': 'review'}  # the mod's MAPPED_SKILLS: a test holds the two equal
BUILD_SKILLS = ('executing-plans', 'subagent-driven-development')
REVIEW_SKILLS = tuple(name for name, stage in SKILL_STAGES.items() if stage == 'review')
SCRIPTS = ('task-start', 'task-brief', 'task-done', 'review-package')  # the mod's PLAN_SCRIPTS
FOLDER_FLAG_SCRIPTS = frozenset({'task-brief', 'review-package'})  # superpowers 7.0.2: optional `-C DIR` first
RUNNERS = frozenset({'bash', 'sh', 'pwsh', 'powershell', 'cmd'})  # run a script named after their flags
LINE_FLAGS = frozenset({'-c', '-command', '/c'})  # the runner runs the next word as a command line (R36)
VALUE_FLAGS = frozenset({'-executionpolicy'})  # a runner flag whose value is the next word
ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*=.*')  # `VAR=1 cmd`: the command's environment, not the command
CONTINUED = re.compile(r'(?:^|[ \t])[\\`]$')  # a line ending in a space and `\` (sh) or a backtick (PowerShell) goes on
LEDGER_MARK = 'ledger: Task'  # task-done prints it once the ledger holds the task (J17)
UNTITLED = re.compile(r'untitled \([^)]*\)')
TASK_HEADING = re.compile(r'#+[ \t]+Task[ \t]+[0-9]+')  # as task-brief counts (J19)
FENCE = re.compile(r'[ \t]*(```|~~~)')
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
HERE_STRING = re.compile(r"@(['\"])[ \t]*$")  # PowerShell's @' ... '@
REDIRECT = re.compile(r'[0-9]*[<>]')  # `2>`, `>`, `>>out`: never a script's argument
# Commands that only show or search text: a gate named in their arguments is not a gate run (R20, plan review P6).
TEXT_TOOLS = frozenset({'grep', 'rg', 'git', 'echo', 'printf', 'cat', 'sed', 'awk', 'findstr', 'Select-String',
                        'Write-Output', 'Write-Host'})
# Job facts (OpenRig pick 3): only what a call's answer shows. git's `[branch hash] subject` after a commit; a push's
# ref line, `a..b`, forced `+ a...b` or `* [new branch]`, under its `To <url>` line (a fetch's under `From <url>`; a
# rejected `!` line, `[new tag]` or `Everything up-to-date`: no branch updated); testing.py's last
# `total <time>: <counts>; flags:` line, in its answer or the file it was redirected to.
COMMIT_LINE = re.compile(r'^\[[^\]\n]*? ([0-9a-f]{7,40})\] ', re.M)
PUSH_LINE = re.compile(r'^[ \t]*(?:\+[ \t]*)?(?:[0-9a-f]{7,40}\.\.\.?[0-9a-f]{7,40}|\*[ \t]+\[new branch\])'
                       r'[ \t]+\S+[ \t]+->[ \t]+(\S+)', re.M)
TOTAL_LINE = re.compile(r'^total [^:\n]*: ([^;\n]*); flags: ', re.M)
GIT_VALUE_OPTIONS = frozenset({'-C', '-c', '--git-dir', '--work-tree', '--namespace'})  # their value is the next word
PUSH_VALUE_OPTIONS = frozenset({'-o', '--push-option', '--repo', '--receive-pack', '--exec'})
PUSH_DRY_RUN = frozenset({'-n', '--dry-run'})
TEST_RUNNER = 'testing.py'
RUNNER_RUN = re.compile(r'testing\.py["\']?[ \t]+run\b')
COMMAND_END = re.compile(r'&&|\|\||;')  # where the runner's command ends; a pipe goes on (`| tee f`)
QUOTED_OR_WORD = r'"[^"]*"|\'[^\']*\'|[^\s;&|<>]+'
# stdout to a file: `> f`, `>f`, `>> f`, `1> f`, `*> f`, `&> f`; never `2> f` (stderr only) nor `2>&1`.
OUTPUT_REDIRECT = re.compile(rf'(?<![0-9&>])[*1&]?>>?(?!&)[ \t]*({QUOTED_OR_WORD})')
PIPE_FILE = re.compile(rf'\|[ \t]*(?:Tee-Object|Out-File|tee(?:\.exe)?)(?![^\s;&|])((?:[ \t]+(?:{QUOTED_OR_WORD}))*)', re.I)
PATH_FLAGS = frozenset({'-filepath', '-literalpath', '-path'})  # Out-File, Tee-Object: the next word is the file
VALUE_FLAGS_OUT = frozenset({'-encoding', '-width', '-variable'})  # a flag whose value is not the file
OUTPUT_TAIL_BYTES = 65536  # the total line is the run's last
FINISHED_STAGES = ('review', 'gates')  # j161 4c: a `(jN)` commit after the job reached one says its work is done


def _reached_finish(history: Sequence, stage: str) -> datetime | None:
    """When the job last reached review or gates and stayed there (the first of its trailing rows in those stages);
    None while its stage is neither: a job sent back to build is not finished."""
    if stage not in FINISHED_STAGES:
        return None
    reached = None
    for row in reversed(history):
        if row['stage'] not in FINISHED_STAGES:
            break
        reached = _parse_stamp(row['at'])
    return reached


@dataclasses.dataclass(frozen=True)
class Event:
    """A call the mod reported: a workflow skill or typed command (`skill`, its `args`), or a shell command (and,
    for task-done, the end of its answer)."""
    kind: str
    skill: str = ''
    args: str = ''
    command: str = ''
    result_text: str = ''
    facts_only: bool = False  # a subagent's call or one that failed: its facts, never a stage move
    started: float | None = None  # when the call started, ms since the epoch (the mod's clock): a redirect file's age


@dataclasses.dataclass(frozen=True)
class Invocation:
    script: str
    args: tuple[str, ...]
    folder: Path  # where a relative path in it resolves: the session's folder, or a `cd` before it


@dataclasses.dataclass(frozen=True)
class Shell:
    invocations: tuple[Invocation, ...]
    commands: tuple[tuple[str, ...], ...]  # each command's words from its command word; what never runs dropped (R20)
    ran: tuple[tuple[str, ...], ...] = ()  # the same with the text tools' commands (git among them) kept: job facts

    def meets(self, patterns: Iterable[str]) -> bool:
        """A gate pattern meets a command when its match starts in the command word, each command tested alone
        (R20, R36): a gate named in another command's arguments (a viewer, a search, a message) is no gate run."""
        for words in self.commands:
            line = ' '.join(words)
            for pattern in patterns:
                try:
                    match = re.search(pattern, line)
                except re.error:
                    continue
                if match is not None and match.start() < len(words[0]):
                    return True
        return False


def _started(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def read_event(data: object) -> Event | None:
    if not isinstance(data, dict) or data.get('kind') not in ('skill', 'shell'):
        return None

    def text(key: str) -> str:
        value = data.get(key)
        return value if isinstance(value, str) else ''

    event = Event(kind=data['kind'], skill=text('skill'), args=text('args'), command=text('command'),
                  result_text=text('resultText'), facts_only=data.get('factsOnly') is True and data['kind'] == 'shell',
                  started=_started(data.get('startedAt')))
    return event if (event.skill if event.kind == 'skill' else event.command) else None


def _unquoted(line: str) -> list[bool]:
    """Each character of the line: whether it stands outside quotes."""
    marks, quote = [], ''
    for char in line:
        marks.append(not quote and char not in '\'"')
        if quote:
            quote = '' if char == quote else quote
        elif char in '\'"':
            quote = char
    return marks


def _body_opens(line: str) -> tuple[int, tuple[str, bool]] | None:
    """Where a heredoc (`<<EOF`, never `<<<`) or a here-string (`@'`) opens outside quotes, and what ends its body."""
    free = _unquoted(line)
    for match in HEREDOC.finditer(line):
        at = match.start()
        if free[at] and line[at - 1:at] != '<':
            return at, (match.group(2), False)
    for match in HERE_STRING.finditer(line):
        if free[match.start()]:
            return match.start(), (match.group(1) + '@', True)
    return None


def _lines(command: str) -> list[str]:
    """The command's lines, continuations joined, heredoc and here-string bodies dropped (never run as commands)."""
    lines: list[str] = []
    ending: tuple[str, bool] | None = None  # (the line that ends the body, whether it only starts that line)
    carried = ''
    for line in command.splitlines():
        if ending is not None:
            word, starts = ending
            if (line.lstrip().startswith(word) if starts else line.strip() == word):
                ending = None
            continue
        line, carried = carried + line, ''
        opened = _body_opens(line)
        if opened is not None:
            at, ending = opened
            line = line[:at]
        elif CONTINUED.search(line):
            carried = line[:-1]
            continue
        lines.append(line)
    if carried:
        lines.append(carried)
    return lines


def _words(line: str) -> list[str | None]:
    """A line's words, quotes stripped; None between commands (`&&`, `||`, `;`, `|`, `&`). A `#` that starts a word
    outside quotes starts a comment."""
    words: list[str | None] = []
    word: list[str] = []
    quote, started = '', False
    for char in line:
        if quote:
            if char == quote:
                quote = ''
            else:
                word.append(char)
            continue
        if char in '\'"':
            quote, started = char, True
            continue
        if char.isspace() or char in '&|;':
            if started or word:
                words.append(''.join(word))
                word, started = [], False
            if char in '&|;' and words and words[-1] is not None:
                words.append(None)
            continue
        if char == '#' and not word and not started:
            break
        word.append(char)
    if started or word:
        words.append(''.join(word))
    return words


def _script_name(word: str) -> str:
    return os.path.splitext(re.split(r'[\\/]', word)[-1])[0]


def windows_path(word: str) -> str:
    """Git Bash's `/c/Dev/x` as `C:/Dev/x` on Windows; anything else as written."""
    match = re.fullmatch(r'/([A-Za-z])(/.*)?', word)
    if sys.platform == 'win32' and match is not None:
        return f'{match.group(1).upper()}:{match.group(2) or "/"}'
    return word


def _resolved(folder: Path, word: str) -> Path:
    path = Path(windows_path(word))
    return Path(os.path.normpath(path if path.is_absolute() else folder / path))


def _command_start(segment: list[str]) -> tuple[int, str | None]:
    """Where a command's command word is: past `VAR=value` words, PowerShell's `.`, and a runner with its flags; or
    the command line a runner's `-c`, `-Command` or `/c` runs (R36)."""
    start = 0
    while start < len(segment) and (ASSIGNMENT.fullmatch(segment[start]) or segment[start] == '.'):
        start += 1
    if start < len(segment) and _script_name(segment[start]).lower() in RUNNERS:
        cmd = _script_name(segment[start]).lower() == 'cmd'
        start += 1
        while start < len(segment) and (segment[start].startswith('-') or cmd and segment[start].startswith('/')):
            flag = segment[start].lower()
            if flag in LINE_FLAGS:
                return len(segment), (segment[start + 1] if start + 1 < len(segment) else None)
            start += 2 if flag in VALUE_FLAGS else 1
    return start, None


def parse_shell(command: str, folder: Path) -> Shell:
    """The plan-script invocations of a shell command, in order, and its commands for gate patterns (J5, R19, R20,
    R36)."""
    invocations: list[Invocation] = []
    commands: list[tuple[str, ...]] = []
    ran: list[tuple[str, ...]] = []
    here = folder
    for line in _lines(command):
        segment: list[str] = []
        for word in [*_words(line), None]:
            if word is not None:
                if not REDIRECT.match(word):
                    segment.append(word)
                continue
            start, runs = _command_start(segment)
            segment, words = [], segment[start:]
            if runs is not None:
                inner = parse_shell(runs, here)
                invocations += inner.invocations
                commands += inner.commands
                ran += inner.ran
            if not words:
                continue
            if words[0] == 'cd' and len(words) > 1:
                here = _resolved(here, words[1])
            name = _script_name(words[0])
            if name in SCRIPTS:
                args = words[1:]
                if name == 'task-done' and '--' in args:
                    args = args[:args.index('--')]  # the test command after `--` is never matched (J5)
                    words = words[:1 + len(args)]
                runs_in = here
                if name in FOLDER_FLAG_SCRIPTS and len(args) > 1 and args[0] == '-C':
                    runs_in, args = _resolved(here, args[1]), args[2:]  # `-C DIR` first: runs as if started in DIR
                invocations.append(Invocation(name, tuple(args), runs_in))
            if name not in TEXT_TOOLS:
                commands.append(tuple(words))
            ran.append(tuple(words))
    return Shell(tuple(invocations), tuple(commands), tuple(ran))


def plan_file(word: str, folder: Path, root: Path) -> tuple[str, Path]:
    """A plan as a job stores it (relative to the project root with `/`, else absolute with `/`: R19), and where to
    read it. A relative plan the folder cannot read is tried from the root (R33)."""
    path, top = _resolved(folder, word), Path(os.path.normpath(root))
    if not path.is_file() and not Path(windows_path(word)).is_absolute() and (top / word).is_file():
        path = Path(os.path.normpath(top / word))
    try:
        inside = os.path.commonpath([os.path.normcase(path), os.path.normcase(top)]) == os.path.normcase(top)
    except ValueError:  # another drive
        inside = False
    return (Path(os.path.relpath(path, top)).as_posix() if inside else path.as_posix()), path


def plan_facts(path: Path) -> tuple[int | None, str | None]:
    """A plan's task count (Task headings outside fences; none: unknown, J19) and its `# ` title; (None, None) when
    it cannot be read."""
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, ValueError):
        return None, None
    count, title, fenced = 0, None, False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        if TASK_HEADING.match(line):
            count += 1
        elif title is None and line.startswith('# '):
            title = ' '.join(line[2:].split())
    return count or None, title


def _same_plan(stored: str | None, other: str) -> bool:
    """One plan however its case is spelled on Windows (R33)."""
    return stored is not None and os.path.normcase(stored) == os.path.normcase(other)


def _title(name: str, args: str) -> str:
    first = next((line for line in args.splitlines() if line.strip()), '')
    return ' '.join(first.split())[:TITLE_MAX] or f'untitled ({name})'


def apply_event(conn: store.Connection, owner: int, event: Event, stamp: str, root: Path, folder: Path,
                gates: list[str]) -> list[str]:
    """What the event changed for this session's jobs, a line each; none when nothing."""
    if event.kind == 'skill':
        return _skill(conn, owner, event, stamp)
    shell = parse_shell(event.command, folder)
    if event.facts_only:
        return _facts(conn, owner, shell, event, folder, stamp)
    said: list[str] = []
    for invocation in shell.invocations:
        if invocation.script == 'review-package':
            said += _review(conn, owner, invocation, stamp, root)
        elif invocation.script != 'task-done' or LEDGER_MARK in event.result_text:
            said += _plan(conn, owner, invocation, stamp, root)
    if shell.meets(gates):
        current = store.current_job(conn, owner)
        if current is not None and store.rank(current['stage']) < store.rank('gates'):
            store.set_stage(conn, current['id'], 'gates', stamp, 'mod', 'gate')
            said.append(f"j{current['id']}: {current['stage']} -> gates")
    return said + _facts(conn, owner, shell, event, folder, stamp)


def _program(word: str) -> str:
    return re.split(r'[\\/]', word)[-1].lower()


def _git_verb(words: tuple[str, ...]) -> str | None:
    """`git [options] <verb> ...`'s verb; None for another command."""
    if not words or _program(words[0]) not in ('git', 'git.exe'):
        return None
    rest = iter(words[1:])
    for word in rest:
        if word in GIT_VALUE_OPTIONS:
            next(rest, None)
        elif not word.startswith('-'):
            return word
    return None


def _runs_tests(words: tuple[str, ...]) -> bool:
    """The test runner's `run` in this command, as its program or a Python's script; never a text tool's argument."""
    if not words or _script_name(words[0]) in TEXT_TOOLS:
        return False
    return any(_program(word) == TEST_RUNNER and words[place + 1:place + 2] == ('run',)
               for place, word in enumerate(words))


def _test_result(counts: str) -> str | None:
    """`1 pass, 1 fail, 2 reused`'s verdict; nothing run or reused: None (no claim)."""
    named = {word: int(number) for number, word in re.findall(r'([0-9]+) ([a-z ]+?)(?:,|$)', counts)}
    if named.get('fail'):
        return 'fail'
    if named.get('cannot run'):
        return 'cannot run'
    return 'pass' if named.get('pass') or named.get('reused') else None


def _push_remote(words: tuple[str, ...]) -> str | None:
    """A `git push`'s remote (`origin` when it names none); None for a dry run, which updates nothing."""
    rest = iter(words[words.index('push') + 1:])
    for word in rest:
        if word in PUSH_DRY_RUN:
            return None
        if word in PUSH_VALUE_OPTIONS:
            next(rest, None)
        elif not word.startswith('-'):
            return None if any(later in PUSH_DRY_RUN for later in rest) else word
    return 'origin'


def _pushed_refs(text: str, remotes: set[str]) -> list[str]:
    """The branches a push's answer shows updated: ref lines under a `To` line, never a remote's tracking branch."""
    refs: list[str] = []
    pushing = False
    for line in text.splitlines():
        if line.startswith(('To ', 'From ')):
            pushing = line.startswith('To ')
            continue
        match = PUSH_LINE.match(line) if pushing else None
        ref = match.group(1) if match is not None else None
        if ref and ref not in refs and not ref.startswith(('refs/remotes/', 'refs/tags/')) \
                and ('/' not in ref or ref.split('/', 1)[0] not in remotes | {'origin'}):
            refs.append(ref)
    return refs


def _unquoted_word(word: str) -> str:
    return word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in '"\'' else word


def _run_outputs(command: str, folder: Path) -> list[Path]:
    """The files a test run's output was sent to (`> f`, `*> f`, `| Out-File f`, `| tee f`): what a call's answer
    does not hold. A path with a variable in it cannot be known: left out."""
    found: list[Path] = []
    for line in _lines(command):
        for run in RUNNER_RUN.finditer(line):
            rest = line[run.end():]
            end = COMMAND_END.search(rest)
            rest = rest[:end.start()] if end is not None else rest
            targets = [match.group(1) for match in OUTPUT_REDIRECT.finditer(rest)]
            for pipe in PIPE_FILE.finditer(rest):
                words = iter(re.findall(QUOTED_OR_WORD, pipe.group(1)))
                for word in words:
                    flag = word.lower()
                    if flag in PATH_FLAGS:
                        targets.append(next(words, ''))
                    elif flag in VALUE_FLAGS_OUT:
                        next(words, None)
                    elif not word.startswith('-'):
                        targets.append(word)
                        break
            found += [_resolved(folder, path) for path in map(_unquoted_word, targets)
                      if path and not re.search(r'[$%]', path)]
    return found


def _file_tail(path: Path) -> str:
    """A file's last OUTPUT_TAIL_BYTES as text: UTF-16 (PowerShell 5.1's `>` and Out-File) by its mark, else UTF-8."""
    with path.open('rb') as handle:
        wide = handle.read(2) == b'\xff\xfe'
        size = handle.seek(0, os.SEEK_END)
        start = max(2 if wide else 0, size - OUTPUT_TAIL_BYTES)
        handle.seek(start + (start % 2 if wide else 0))
        data = handle.read()
    return data.decode('utf-16-le' if wide else 'utf-8', errors='replace').lstrip('\ufeff')


def _redirected_totals(command: str, folder: Path, started: float | None) -> list[str]:
    """The total lines of the files a test run wrote to, each written at or after the call started (an older one is
    stale: another run's); no start time: none (freshness unproven)."""
    if started is None:
        return []
    totals: list[str] = []
    for path in _run_outputs(command, folder):
        if path.is_file() and path.stat().st_mtime * 1000 >= started:
            totals += TOTAL_LINE.findall(_file_tail(path))
    return totals


def seen_facts(shell: Shell, text: str, command: str = '', folder: Path | None = None,
               started: float | None = None) -> list[tuple[str, str]]:
    """The facts a command's answer shows, (kind, value) in order: a fact needs both its command and its line. A
    test run's total line missing from the answer is read from the file it was redirected to (`command`, `folder`)."""
    verbs = {_git_verb(words) for words in shell.ran}
    found = [('committed', hash_) for hash_ in COMMIT_LINE.findall(text)] if 'commit' in verbs else []
    pushes = [_push_remote(words) for words in shell.ran if _git_verb(words) == 'push']
    refs = _pushed_refs(text, set(pushes)) if pushes and None not in pushes else []  # type: ignore[arg-type]
    found += [('pushed', ', '.join(refs))] if refs else []
    if any(_runs_tests(words) for words in shell.ran):
        totals = TOTAL_LINE.findall(text) or (_redirected_totals(command, folder, started) if folder else [])
        result = _test_result(totals[-1].strip()) if totals else None
        found += [('tested', f'{result}: {totals[-1].strip()}')] if result else []
    return found


def _facts(conn: store.Connection, owner: int, shell: Shell, event: Event, folder: Path, stamp: str) -> list[str]:
    """The answer's facts onto the session's current job; none without one. A parse or read that fails records
    nothing."""
    try:
        found = seen_facts(shell, event.result_text, event.command, folder, event.started)
    except (re.error, ValueError, IndexError, TypeError, OSError, UnicodeError):
        return []
    current = store.current_job(conn, owner) if found else None
    if current is None:
        return []
    for kind, value in found:
        store.add_job_fact(conn, current['id'], kind, value, stamp)
    return [f"j{current['id']}: {kind} {value}" for kind, value in found]


def fact_tags(facts: dict) -> list[str]:
    """A job's facts as one tag (the text board; the page's jobFacts words them the same); none seen: none."""
    words = []
    committed = facts.get('committed')
    if committed:
        last = committed['last'] if not re.fullmatch(r'[0-9a-f]{40}', committed['last']) else committed['last'][:12]
        words.append(f"committed {last}" if committed['count'] == 1 else f"committed {committed['count']}, last {last}")
    if facts.get('pushed'):
        words.append(f"pushed {facts['pushed']['ref']}")
    if facts.get('tested'):
        words.append(f"tests {facts['tested']['result']}")
    return [' · '.join(words)] if words else []


def _skill(conn: store.Connection, owner: int, event: Event, stamp: str) -> list[str]:
    """A workflow skill: the current job forward to its stage; none, or an earlier stage: a new job (J4: a build
    skill on a planned job past build resumes it)."""
    name = event.skill.rsplit(':', 1)[-1].strip()
    stage = SKILL_STAGES.get(name)
    if stage is None:
        return []
    current = store.current_job(conn, owner)
    if current is not None:
        if name in BUILD_SKILLS and current['plan_file'] and current['stage'] in ('build', 'review', 'gates'):
            return []
        if name in REVIEW_SKILLS and current['stage'] == 'gates':
            return []  # the review after a checkpoint's gates: the same work (R35)
        if store.rank(stage) >= store.rank(current['stage']):
            moved = store.set_stage(conn, current['id'], stage, stamp, 'mod', name)
            return [f"j{current['id']}: {current['stage']} -> {stage}"] if moved else []
    title = _title(name, event.args)
    # R46: a job of that title (listed first) instead of a twin; never by an untitled title (P8: an old one)
    named = None if UNTITLED.fullmatch(title) else sessions_next.job_named(title, store.open_jobs(conn, owner))
    if named is not None and current is not None and named == current['id']:
        return []  # a lower-stage skill on the current job's title: the same job, not a twin (R46)
    if named is not None:
        store.make_current(conn, named, stamp)
        found = store.job(conn, named)
        if store.rank(stage) > store.rank(found['stage']):
            store.set_stage(conn, named, stage, stamp, 'mod', name)
            return [f"j{named}: current, {found['stage']} -> {stage}"] + sessions_fold.pickup(conn, named)
        return [f'j{named}: current'] + sessions_fold.pickup(conn, named)
    number = store.new_job(conn, owner, title, stage, stamp, 'mod', current=True)
    return [f'j{number}: new at {stage}']


def _task(invocation: Invocation) -> int | None:
    if len(invocation.args) < 2 or not invocation.args[1].isdigit():
        return None
    return int(invocation.args[1]) or None


def _plan(conn: store.Connection, owner: int, invocation: Invocation, stamp: str, root: Path) -> list[str]:
    """task-start, task-brief, task-done: the job of that plan becomes current; none, and the current job has no
    plan: it takes this one; else a new job at build (plan rules, R22). Fields always; the stage forward to build, or
    back to it from review or gates within the plan (R21)."""
    task = _task(invocation)
    if task is None:
        return []
    stored, path = plan_file(invocation.args[0], invocation.folder, root)
    total, title = plan_facts(path)
    jobs = store.open_jobs(conn, owner)
    found = next((job for job in jobs if _same_plan(job['plan_file'], stored)), None)
    if found is None and not path.is_file():  # j193: no plan to read (an unexpanded `$P`, a typo): no job from it
        return []
    current = next((job for job in jobs if job['current']), None)
    said: list[str] = []
    if found is not None:
        number = found['id']
        if not found['current']:
            store.make_current(conn, number, stamp)
            said += [f'j{number}: current', *sessions_fold.pickup(conn, number)]
    elif current is not None and not current['plan_file']:
        number = current['id']
    else:
        number = store.new_job(conn, owner, (title or Path(stored).name)[:TITLE_MAX], 'build', stamp, 'mod',
                               current=True)
        said.append(f'j{number}: new at build')
    row = store.job(conn, number)
    fields: dict[str, object] = {'plan_file': stored}
    if total is not None:
        fields['plan_total'] = total
    fields['plan_task'] = max(row['plan_task'] or 0, task)  # the furthest task started (R22, R37)
    if invocation.script == 'task-done':
        fields['plan_done'] = task
    elif invocation.script == 'task-brief':
        fields['plan_done'] = task - 1
    store.set_fields(conn, number, **fields)
    known = fields.get('plan_total', row['plan_total'])
    back = (invocation.script != 'task-done' and row['stage'] in ('review', 'gates')
            and (known is None or task <= known))
    if (store.rank(row['stage']) < store.rank('build') or back) and store.set_stage(
            conn, number, 'build', stamp, 'mod', f'{invocation.script} {task}'):
        said.append(f"j{number}: {row['stage']} -> build")
    return said


def _review(conn: store.Connection, owner: int, invocation: Invocation, stamp: str, root: Path) -> list[str]:
    """review-package: the plan's job to review once its last task started (SDD runs it per task too)."""
    if not invocation.args:
        return []
    stored, _ = plan_file(invocation.args[0], invocation.folder, root)
    found = next((job for job in store.open_jobs(conn, owner) if _same_plan(job['plan_file'], stored)), None)
    if found is None or found['plan_total'] is None or (found['plan_task'] or 0) < found['plan_total']:
        return []
    if store.rank(found['stage']) < store.rank('review') and store.set_stage(
            conn, found['id'], 'review', stamp, 'mod', 'review-package'):
        return [f"j{found['id']}: {found['stage']} -> review"]
    return []
