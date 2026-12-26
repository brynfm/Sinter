"""background (j291): a session parked on its own background work (a run_in_background shell, a background agent, a
Monitor) is working. Claude Code's Stop hook input lists the tasks still running (`background_tasks`, 2.1.332);
`background --hook` saves its count per conversation; `background_running` trusts it only for the idle period that
Stop began, and BACKGROUND_BUSY_MINUTES at most. Claude Code's record stays as read: a background run keeps no cache
warm. j475: the save keeps each shown task (shell, Monitor; not a subagent: its agent box shows it) with its start, and
a task gone from the next Stop as ended, its outcome from the transcript's task-notification; the board lists them
(`background_state`). No hook fires when a background task starts or ends (2.1.345): Stop is the only feed.
j791 T3 (spec j786 Q1-D): a shell task whose command is a job run (`is_test_command`) is saved `test`; a session idle
on such runs alone (`tests_only`) frees its place but gets no new work until they end.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from sessions_base import (AGREEMENT, BACKGROUND_BUSY_MINUTES, BACKGROUND_ENDED_MINUTES, config_root, FILES_DIR,
                           load_records, _parse_moment, Record, RecordsUnavailable, Refusal, SESSION_ID, _stamp,
                           STOP_SLACK_SECONDS, this_machine_stamp)
from sessions_files import project_root, write_atomic
from sessions_own_folder import refuse_linked

if TYPE_CHECKING:  # annotations only: sessions_directory imports this module
    from sessions_directory import Row

STORE_JOURNAL = FILES_DIR / 'sessions.db-journal'
BACKGROUND_DIR = FILES_DIR / 'background'  # `<session id>.json` = {running, at, tasks, ended}; a stale one is harmless
TAIL_BYTES = 1 << 20  # the transcript's end read per Stop: a task's start and its notification sit in the last turns
WHAT_CHARS = 80  # a task's line on the board: its description, else its command, one line
LINES_MOST = 5  # a session's background lines on the board, newest first
OUTCOMES = {'completed': 'done', 'failed': 'failed', 'stopped': 'stopped', 'killed': 'stopped'}  # notification -> line
HIDDEN_TYPES = ('subagent',)  # shown as agent boxes already
TESTING_IN_BACKGROUND = 'testing in the background'  # j791 T3: advance's blocker, hand grant's refusal
# the board's line on a session idle on its job run alone; no place claim: clearance left still holds one (the day
# line names holders; live check 12-19 read 'place free' beside '1 of 1 places held (sntr dev: cleared)')
TESTS_ONLY_NOTE = TESTING_IN_BACKGROUND
# j791 T3 (plan Review focus P3): a job run's command, tokenized: an operator, else a word (quoted parts kept whole).
_COMMAND_TOKEN = re.compile(r'''\s*(?:(?P<op>&&|\|\||[12]?>>|[12]?>&[12]|[12]?>|[;|&<()])'''
                            r'''|(?P<word>(?:"[^"]*"|'[^']*'|[^\s;&|<>()"'`])+))''')
_CHAIN_OPS = ('&&', ';')
_REDIRECT_TO_FILE = ('>', '>>', '1>', '1>>', '2>', '2>>')
_ENV_PREFIX = re.compile(r'[A-Za-z_]\w*=')
_PYTHON = re.compile(r'python(3(\.\d+)?)?(\.exe)?', re.IGNORECASE)
_RUN_SCOPES = {'--since', '--failed', '--one', '--target'}  # a job's own run; `--full`, `--main` are not
_WIDE_RUNS = {'--full', '--main'}


def hook_main(env: Mapping[str, str] | None = None, now: datetime | None = None) -> int:
    """`background --hook` from sessions.py before its other parts load (review m8: Stop runs at every turn end, in
    every project). Exit 0 and silent whatever fails: a Stop hook's non-zero exit or stdout reaches Claude Code."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            env = os.environ if env is None else env
            run_background_hook(config_root(env), env, sys.stdin.buffer.read().decode('utf-8-sig', 'replace'),
                                now or datetime.now(timezone.utc))
    except BaseException:  # noqa: B036 - a broken save never blocks a turn end
        pass
    return 0


def claude_code_caller(env: Mapping[str, str]) -> bool:
    """j571 (j461 S-I1): the hook runs before the parser, so `_dispatch`'s gates never judged it. True only for a caller
    they count as a Claude Code session: no Pi worker, no Pi context, no Antigravity or Codex caller; one ancestor walk
    (env keys dropped: the process above still tells). Lazy imports: only a set-up project's Stop pays. Any error -> False."""
    try:
        import functools
        import sessions_directory
        import sessions_pi_caller
        import sessions_pi_identity
        from sessions_codex_gate import codex_caller
        if sessions_pi_identity.worker_refusal(env):
            return False
        markers = functools.cache(sessions_directory._markers_above)
        if sessions_pi_caller.pi_context(env, markers).kind != 'none':
            return False
        return not (sessions_directory.antigravity_caller(env, markers) or codex_caller(env, markers))
    except Exception:  # noqa: BLE001 - an unknown caller saves nothing
        return False


def run_background_hook(root: Path, env: Mapping[str, str], text: str, now: datetime) -> int:
    """`background --hook`, Claude Code's Stop hook: saves how many background tasks the ending turn left running, 0
    included (the list it replaces is over), each shown task, and those the last save listed that are gone (ended,
    kept BACKGROUND_ENDED_MINUTES). Session and project from the hook input (its env may lack the session id). Silent:
    Claude Code reads a Stop hook's stdout. Another event, a bad id, a project not set up, no list or bad input: saves
    nothing. Nothing running nor ended kept: its file goes (missing reads as 0). A write failure is the hook runner's
    (sessions.py `_hook_main`: exit 0, nothing said)."""
    try:
        hook = json.loads(text)
    except ValueError:
        return 0
    if not isinstance(hook, dict) or hook.get('hook_event_name') != 'Stop':
        return 0
    session_id, cwd, tasks = hook.get('session_id'), hook.get('cwd'), hook.get('background_tasks')
    if not (isinstance(session_id, str) and SESSION_ID.fullmatch(session_id) and isinstance(cwd, str) and cwd):
        return 0
    project = _project(root, env, session_id, cwd)
    if not (project / AGREEMENT).is_file():
        return 0
    for journal in {each / STORE_JOURNAL: None for each in _store_places(project)}:
        if os.path.lexists(journal):  # rare, so the store's parts are not loaded at every turn end
            import sessions_store_undo
            sessions_store_undo.undo_stopped_write(journal.with_name(journal.name.removesuffix('-journal')))
    if not isinstance(tasks, list):
        return 0
    if not claude_code_caller(env):  # j571 (j461 S-I1): `_dispatch`'s gates; after the cheap exits (every project)
        return 0
    path = project / BACKGROUND_DIR / f'{session_id}.json'
    previous = _read(path)
    earlier = {entry['id']: entry for entry in _entries(previous.get('tasks'))}
    shown = [task for task in tasks if isinstance(task, dict) and isinstance(task.get('id'), str) and task['id']
             and task.get('type') not in HIDDEN_TYPES]
    lines = _tail_lines(hook.get('transcript_path')) if any(task['id'] not in earlier for task in shown) or (
        set(earlier) - {task['id'] for task in shown}) else []
    kept = [{'id': task['id'], 'type': str(task.get('type') or 'task'), 'what': _what(task),
             'since': earlier[task['id']]['since'] if task['id'] in earlier else _started(lines, task['id'], now),
             'test': task.get('type') == 'shell' and is_test_command(task.get('command'))}  # j791 T3
            for task in shown]
    ids = {entry['id'] for entry in kept}
    ended = [entry for entry in _entries(previous.get('ended'), ended=True)
             if entry['id'] not in ids and _fresh(entry, now)]
    ended += [dict(entry, endedAt=_stamp(now), outcome=_outcome(lines, task_id))
              for task_id, entry in earlier.items() if task_id not in ids]
    refuse_linked(path.parent)  # before the write, the delete and the sweep below
    if tasks or ended:
        write_atomic(path, json.dumps({'running': len(tasks), 'at': _stamp(now), 'tasks': kept, 'ended': ended}))
    else:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
    _drop_leftovers(path.parent, session_id, now)
    return 0


def _store_places(project: Path) -> list[Path]:
    """`project`, and for a linked worktree its main tree: some commands use the store there."""
    if not (project / '.git').is_file():
        return [project]
    from sessions_tokens_jobs import main_tree
    main = main_tree(project)
    return [project, main] if (main / AGREEMENT).is_file() else [project]


def _drop_leftovers(folder: Path, own: str, now: datetime) -> None:
    """Other conversations' files saved BACKGROUND_BUSY_MINUTES+ ago: nothing in them shows any more (running past the
    bound, ended past BACKGROUND_ENDED_MINUTES), and a closed session runs no Stop of its own (review m3: none kept
    forever). Saved stamp, else the file's time. Only `<session id>.json` files; a failure leaves it."""
    bound = now - timedelta(minutes=BACKGROUND_BUSY_MINUTES)
    try:
        files = [each for each in folder.iterdir() if each.suffix == '.json' and each.stem != own
                 and SESSION_ID.fullmatch(each.stem)]
    except OSError:
        return
    for each in files:
        with contextlib.suppress(OSError):
            saved = _parse_moment(_read(each).get('at')) or datetime.fromtimestamp(each.stat().st_mtime, timezone.utc)
            if saved < bound:
                each.unlink()


def _read(path: Path) -> dict:
    """A saved file, {} when missing or damaged."""
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _entries(value: object, ended: bool = False) -> list[dict]:
    """A saved file's `tasks` (or `ended`) as written, a damaged entry left out."""
    def whole(entry: object) -> bool:
        return (isinstance(entry, dict) and all(isinstance(entry.get(key), str) for key in ('id', 'type', 'what'))
                and _parse_moment(entry.get('since')) is not None
                and (not ended or (_parse_moment(entry.get('endedAt')) is not None
                                   and entry.get('outcome') in (*OUTCOMES.values(), 'ended'))))
    return [entry for entry in value if whole(entry)] if isinstance(value, list) else []


def _moment(stamp: str) -> datetime:
    """A stamp `_entries` already checked parses."""
    moment = _parse_moment(stamp)
    assert moment is not None
    return moment


def _fresh(entry: dict, now: datetime) -> bool:
    return now - _moment(entry['endedAt']) < timedelta(minutes=BACKGROUND_ENDED_MINUTES)


def _what(task: Mapping) -> str:
    """Its description, else its command, else its type: one line, WHAT_CHARS at most."""
    text = next((value for value in (task.get('description'), task.get('command'))
                 if isinstance(value, str) and value.strip()), str(task.get('type') or 'task'))
    text = ' '.join(text.split())
    return text if len(text) <= WHAT_CHARS else text[:WHAT_CHARS - 1] + '…'


def is_test_command(command: object) -> bool:
    """j791 T3: a job run, as plan Review focus P3 lists the forms: an optional leading `cd <path>` (`&&` or `;`),
    then `;`/`&&` chains of only `[NAME=value ...] python|python3|<path to python> <path>testing.py` with `run` scoped
    by `--since`, `--failed`, `--one` or `--target` (never `--full`, `--main`) or `turn --wait`, each ending in
    redirections to a file at most (`> f`, `>> f`, `2>&1`). Anything else (a pipe, `pytest`, `behind`, a substitution,
    any backtick, a backslash before a quote, a newline, a background `&`): False, the place holds."""
    if not isinstance(command, str) or any(mark in command for mark in ('\n', '\r', '$(', '`')) or re.search(
            r"""\\["']""", command):  # review F1: a substitution or an escaped quote bash reads apart
        return False
    segments: list[list[tuple[str, str]]] = [[]]
    at = 0
    while command[at:].strip():
        token = _COMMAND_TOKEN.match(command, at)
        if token is None:
            return False  # a backtick, an unclosed quote
        at = token.end()
        if token.group('op') in _CHAIN_OPS:
            segments.append([])
        else:
            segments[-1].append(('op', token.group('op')) if token.group('op') else ('word', token.group('word')))
    if segments[0][:1] == [('word', 'cd')] and len(segments[0]) == 2 and segments[0][1][0] == 'word':
        segments = segments[1:]  # the leading `cd <path>`
    return bool(segments) and all(_test_segment(segment) for segment in segments)


def _test_segment(tokens: list[tuple[str, str]]) -> bool:
    """One link of a job run's chain (is_test_command): the testing.py call, then redirections to a file only."""
    words: list[str] = []
    index = 0
    while index < len(tokens) and tokens[index][0] == 'word':
        words.append(tokens[index][1])
        index += 1
    while index < len(tokens):  # trailing redirections: `> f`, `>> f`, `2>&1`
        kind, text = tokens[index]
        if kind == 'op' and re.fullmatch(r'[12]?>&[12]', text):
            index += 1
        elif kind == 'op' and text in _REDIRECT_TO_FILE and index + 1 < len(tokens) and tokens[index + 1][0] == 'word':
            index += 2
        else:
            return False  # a pipe, `||`, `&`, `<`, a bracket, a word after a redirection
    while words and _ENV_PREFIX.match(words[0]):
        words = words[1:]
    args = [_unquoted(word) for word in words]
    if len(args) < 3 or not _PYTHON.fullmatch(_base_name(args[0])) or _base_name(args[1]).lower() != 'testing.py':
        return False
    flags = {arg.split('=', 1)[0] for arg in args[3:]}
    if args[2] == 'run':
        return bool(flags & _RUN_SCOPES) and not flags & _WIDE_RUNS
    return args[2] == 'turn' and '--wait' in flags


def _unquoted(word: str) -> str:
    return re.sub(r'"([^"]*)"' r"|'([^']*)'", lambda quoted: quoted.group(1) or quoted.group(2) or '', word)


def _base_name(path: str) -> str:
    return re.split(r'[\\/]', path)[-1]


def _tail_lines(transcript: object) -> list[str]:
    """The transcript's last TAIL_BYTES as lines; none when there is no path or it cannot be read."""
    if not isinstance(transcript, str) or not transcript:
        return []
    try:
        with open(transcript, 'rb') as file:
            file.seek(0, os.SEEK_END)
            file.seek(max(0, file.tell() - TAIL_BYTES))
            return file.read().decode('utf-8', 'replace').splitlines()
    except OSError:
        return []


def _started(lines: list[str], task_id: str, now: datetime) -> str:
    """When the task started: the first transcript record naming its id (its launch result), else this Stop."""
    named = re.compile(rf'(?<![\w]){re.escape(task_id)}(?![\w])')
    for line in lines:
        if named.search(line):
            try:
                moment = _parse_moment(json.loads(line).get('timestamp'))
            except (ValueError, AttributeError):
                continue
            if moment is not None:
                return _stamp(moment)
    return _stamp(now)


def _outcome(lines: list[str], task_id: str) -> str:
    """How it ended, from its task-notification (the newest): done, failed or stopped; 'ended' when none is found. A
    line quoting the id with no status after it (a tool's output, a message) is passed over."""
    marker = f'<task-id>{task_id}</task-id>'
    for line in reversed(lines):
        if marker in line:
            status = re.search(r'<status>(\w+)</status>', line[line.index(marker):])
            if status:
                return OUTCOMES.get(status.group(1), 'ended')
    return 'ended'


def _project(root: Path, env: Mapping[str, str], session_id: str, cwd: str) -> Path:
    """The project the board reads this session under (review I1): its record's start folder, as build_directory
    reads it (a `cd` never moves it), found by the hook's session id, else by the process env names; else
    CLAUDE_PROJECT_DIR; else the hook's cwd."""
    try:
        records = load_records(root, this_machine_stamp(root, env)[0])[0]
    except RecordsUnavailable:
        records = []
    pid = env.get('CLAUDE_PID', '')
    record = (next((each for each in records if each.session_id == session_id), None)
              or next((each for each in records if str(each.pid) == pid), None))
    if record is not None and record.cwd:
        return project_root(Path(record.cwd))
    return project_root(Path(env.get('CLAUDE_PROJECT_DIR') or cwd))


def background_running(record: Record, project: Path, now: datetime) -> int:
    """The background tasks a session's last Stop left running, while that list describes its idle period now: its
    record idle since a moment the save came at or after (STOP_SLACK_SECONDS either way: which Claude Code writes
    first is not known), under BACKGROUND_BUSY_MINUTES ago; else 0. Its file is read only then."""
    return background_state(record, project, now)[0]


def background_state(record: Record, project: Path, now: datetime) -> tuple[int, tuple[dict, ...]]:
    """(background_running's count, its board lines): running tasks while that count is trusted, newest first, then
    those ended under BACKGROUND_ENDED_MINUTES ago, newest first; LINES_MOST at most. A line: what, kind, state
    (running, done, failed, stopped, ended), since, endedAt (stamps)."""
    saved = _read(project / BACKGROUND_DIR / f'{record.session_id}.json')
    if not saved:
        return 0, ()
    count = _trusted_count(record, saved, now)
    tasks = sorted(_entries(saved.get('tasks')), key=lambda entry: _moment(entry['since']), reverse=True)
    ended = sorted((entry for entry in _entries(saved.get('ended'), ended=True) if _fresh(entry, now)),
                   key=lambda entry: _moment(entry['endedAt']), reverse=True)
    lines = [{'what': entry['what'], 'kind': entry['type'], 'state': 'running',
              'since': _stamp(_moment(entry['since'])), 'endedAt': None} for entry in tasks if count] + [
             {'what': entry['what'], 'kind': entry['type'], 'state': entry['outcome'],
              'since': _stamp(_moment(entry['since'])), 'endedAt': _stamp(_moment(entry['endedAt']))}
             for entry in ended]
    return count, tuple(lines[:LINES_MOST])


def _trusted_count(record: Record, saved: dict, now: datetime) -> int:
    """A save's running count while it describes the record's idle period now (background_running), else 0."""
    since = record.status_updated_at
    if record.status != 'idle' or since is None or now - since >= timedelta(minutes=BACKGROUND_BUSY_MINUTES):
        return 0
    running, at = saved.get('running'), _parse_moment(saved.get('at'))
    if not isinstance(running, int) or isinstance(running, bool) or at is None:
        return 0
    return max(running, 0) if at >= since - timedelta(seconds=STOP_SLACK_SECONDS) else 0


def tests_only(record: Record, project: Path, now: datetime) -> bool:
    """j791 T3: every background task the session left running is a job run: the trusted count above 0 and equal to
    the saved tasks (a hidden subagent counts, never saved: holds), each saved `test`. Such a session frees its place
    (`_place`) and gets no new work (`_blocker`, hand grant) until they end."""
    saved = _read(project / BACKGROUND_DIR / f'{record.session_id}.json')
    count = _trusted_count(record, saved, now) if saved else 0
    tasks = _entries(saved.get('tasks'))
    return count > 0 and count == len(tasks) and all(entry.get('test') is True for entry in tasks)


def refuse_testing(row: Row | None, name: str) -> None:
    """Hand `grant` (j791 T3): a session idle on its own job run gets no new work until the run ends."""
    if row is not None and row.background_tests:
        raise Refusal(f'{name} is {TESTING_IN_BACKGROUND}: grant it work once that run ends.')


def is_working(row: Row) -> bool:
    """A turn running, or idle on its own background work (j291). Agents at work: `Directory.agents`, read apart."""
    return row.background > 0 or (row.record is not None and row.record.status == 'busy')
