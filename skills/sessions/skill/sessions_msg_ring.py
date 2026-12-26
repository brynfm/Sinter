"""The doorbell (S2, j686): a message stored for a Codex chat makes that chat take a turn and look, through `codex
queue`. Its text reaches the chat as if the user typed it: fixed words and a count, never a body, sender or label. Each
ring costs the user's Codex allowance: one until the chat has looked, RINGS_PER_HOUR dues at most; one that fails is tried
again, RING_TRIES in all. With a ticker (the mod's tick, ring-ticker mark) a ring waits SETTLE_SECONDS so messages ride one
ring; a capped one waits until the hour frees; sessions_msg_ring_due fires them. Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_codex_chats as codex_chats
import sessions_msg_store as msg_store
import sessions_msg_unread as msg_unread
from program_lookup import find_program
from sessions_base import config_root, NO_WINDOW, _parse_stamp, _stamp
from sessions_files import _writing
from sessions_store import classified, Connection, StoreBusy

WINDOWS = sys.platform == 'win32'
RINGS_PER_HOUR = 8  # ring dues per chat per hour (d545): two chats answering each other stop here; fired <= 9
SETTLE_SECONDS = 60  # d547: with a ticker a ring waits this long, so a burst rides one ring (fires 1-3 min later)
RING_SECONDS = 20  # `codex queue` hands over and returns
RING_AGAIN = timedelta(minutes=5)  # from a try that failed to the next
RING_TRIES = 3  # of one message, or of one state of the plan a day
NEVER_WENT_OUT = ('codex did not start', 'no codex command found', 'its chat file was not found')  # any other: it may have begun a turn
NOTICE = ("Automatic notice from this project's message box, not typed by the user: {count} unread. "
          "Call `sessions`, Sinter's tool, with the verb msg inbox. "
          'Without that tool run: {command} msg inbox')
TASK_NOTICE = ("Automatic notice from this project's message box, not typed by the user: the project's coordinator sent "
               "you a task. Call `sessions`, Sinter's tool, with the verb msg inbox. Without that tool run: "
               '{command} msg inbox  If this project\'s AGENTS.md lets its coordinator '
               'give you work, carry out that task within it; if not, show the task to the user.')  # security C-I1
# What a server started before the last update makes of the verb
OLD_TOOL = ("If the tool does not know this verb: the seat stays where it is; tell the user to close this chat, open it again "
            "and say here: take the coordinator's seat.")  # a chat opened again starts the tool anew
SEAT_NOTICE = ("Automatic notice from this project's message box, not typed by the user: the coordinator hands you this "
               "project's seat. Call `sessions`, Sinter's tool, with the verb take_seat. " + OLD_TOOL)
BACKUP_NOTICE = ("Automatic notice from this project's message box, not typed by the user: you are the backup coordinator the user "
                 "picked, and the coordinator does not answer. Call `sessions`, Sinter's tool, with the verb take_seat. " + OLD_TOOL)
WAKE_NOTICE = ("Automatic notice from this project's message box, not typed by the user: you coordinate this project, another chat "
               "waits for you, and you gave no sign for long. Call `sessions`, Sinter's tool, with the verb msg inbox. If you do "
               'nothing now, the seat goes to the backup coordinator the user picked.')
PLAN_NOTICE = ("Automatic notice from this project's message box, not typed by the user: the day's plan needs a look. "
               'Run: {command} advance  then: {command} plan')
ADMIT_NOTICE = ("Automatic notice from this project's message box, not typed by the user: the user let this chat into this "
                "project's messages. Call `sessions`, Sinter's tool, with the verb msg inbox. "
                'Without that tool run: {command} msg inbox')
RUNG = ('Rung: an open, idle chat looks within seconds; a busy one after its turn; a stopped or closed one when the user next '
        'uses it.')
NOT_RUNG = 'Not rung ({why}): the message is stored, the chat reads it when it next looks.'
NOT_RUNG_YET = 'Not rung ({why}): tried again after {at} UTC.'
NOT_RUNG_NO_TICKER = 'Not rung ({why}): tried again at the next ring after {at} UTC (sessions.py msg ring).'
RING_DUE = 'Ring due {at} UTC: the chat is rung then.'
RING_DUE_NO_TICKER = 'Ring due {at} UTC: the chat is rung at the next sessions.py msg ring after then.'
RIDES = 'Rides on the ring due {at} UTC.'
RIDES_SOON = 'Rides on a ring that goes out within minutes.'  # its due is past: the chat was just done
EARLIEST = datetime.min.replace(tzinfo=timezone.utc)  # an unreadable stamp: outside every window
LOOK_BACK = timedelta(hours=2)  # a due is at most an hour and a settle after its claim; past it: expired (T1 I1)
READS_BACK = timedelta(hours=24)  # a held ring outlives a night without ticks; claim's own LOOK_BACK stays
EXTENSION_FOLDERS = ('.vscode', '.vscode-insiders', '.vscode-server', '.vscode-server-insiders')  # under the home folder
EXTENSION = re.compile(r'openai\.chatgpt-(\d+(?:\.\d+)*)(?:-.*)?')  # 26.1218.51550-win32-x64
RESUME = 'codex resume'  # run in the project's folder, it lists the chats there: Sinter keeps no id of one
DROPPED_ENV = ('CLAUDE', 'ANTHROPIC', 'PI_', 'SINTER_', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID')  # the caller's own marks


@dataclasses.dataclass(frozen=True)
class Claimed:
    """claim's answer: ring at once (after the write), or the line to print instead."""
    ring_now: bool
    line: str | None = None
    due: datetime | None = None  # of the pending ring: its own, or the one it rides on


@dataclasses.dataclass(frozen=True)
class RingRow:
    action: str  # 'ring' (claimed), 'rung' (a pending one fired), 'ring failed', 'ring dropped', or 'collect'
    at: datetime
    message_id: int | None
    due: datetime | None  # of a 'ring' or a 'ring failed': when it is fired, or tried again
    why: str | None = None
    line: int = 0  # its place in the log

    @property
    def pending(self) -> datetime | None:
        """When it goes out; None: it went, or nothing of it is to come."""
        return self.due if self.action in ('ring', 'ring failed') else None


def ring_rows(conn: Connection, member_id: str) -> list[RingRow]:
    """The chat's ring and collect lines, oldest first."""
    return _rows_where(conn, 'member_id = ?', member_id).get(member_id, [])


def rows_by_chat(conn: Connection, since: str | None = None) -> dict[str, list[RingRow]]:
    """Every chat's, later than `since`, in one read: the log has no index by chat, only by time."""
    return _rows_where(conn, 'at > ?', since) if since is not None else _rows_where(conn, '1')


def _rows_where(conn: Connection, where: str, *values: str) -> dict[str, list[RingRow]]:
    with classified(conn.path):
        # +rowid: by plain rowid SQLite reads the whole table, whatever `at` asks
        lines = conn.execute("SELECT member_id, action, at, json_extract(detail, '$.id'), json_extract(detail, '$.due'), "
                             f"json_extract(detail, '$.why'), rowid FROM msg_log WHERE {where} AND action IN "
                             "('ring', 'rung', 'ring failed', 'ring dropped', 'collect') ORDER BY +rowid", values).fetchall()
    found: dict[str, list[RingRow]] = {}
    for member, action, at, number, due, why, line in lines:
        found.setdefault(member, []).append(
            RingRow(action, _parse_stamp(at) or EARLIEST, number, _parse_stamp(due) if due else None, why, line))
    return found


def _last_rows(rows: Iterable[RingRow]) -> list[RingRow]:
    """The last row of each message, the newest at the end: it alone says how that message's ring stands."""
    last: dict[int, RingRow] = {}
    for row in rows:
        if row.action != 'collect' and row.message_id is not None:
            last.pop(row.message_id, None)
            last[row.message_id] = row
    return list(last.values())


def standing(rows: Iterable[RingRow]) -> list[RingRow]:
    """The rings that still count: pending, or out. A dropped one and one that failed for good leave the chat free."""
    return [row for row in _last_rows(rows) if row.pending is not None or row.action in ('ring', 'rung')]


def unanswered(rows: Sequence[RingRow]) -> RingRow | None:
    """The newest ring that counts, if the chat has not looked since."""
    live = standing(rows)
    return live[-1] if live and live[-1].line > _looked(rows) else None


def _looked(rows: Iterable[RingRow]) -> int:
    return max((row.line for row in rows if row.action == 'collect'), default=0)


@dataclasses.dataclass(frozen=True)
class Unheard:
    why: str
    is_over: bool  # nothing rings it again
    is_missed: bool  # its next try came due while nothing here fired one, and is too old by now
    unread: tuple[msg_store.Message, ...]  # what it was to hear of, for its roles too


def unheard(conn: Connection, now: datetime) -> dict[str, Unheard]:
    """The chats whose newest ring failed, by id: one ring stands for all a chat has not read."""
    found = {}
    for chat, rows in rows_by_chat(conn).items():
        row = _newest_ring(rows)
        if row is None or row.action != 'ring failed' or row.message_id is None:
            continue
        waiting = msg_store.uncollected(conn, [chat], msg_store.roles_held_by(conn, chat), -1)  # SQLite: a negative LIMIT is none
        is_missed = row.due is not None and row.due <= now - READS_BACK
        found[chat] = Unheard(str(row.why), is_missed or row.due is None and _failures(rows, row.message_id) >= RING_TRIES, is_missed,
                              tuple(message for message in waiting  # no ring was asked for the others
                                    if message.from_member != chat and not msg_unread.is_quiet(conn, message)))
    return found


def _newest_ring(rows: Sequence[RingRow]) -> RingRow | None:
    """The last row of the chat's newest ring that was not dropped. By when its try began: an older one's failure may be logged
    after it."""
    last = {row.message_id: row for row in _last_rows(rows)}
    newest_first = (last[row.message_id] for row in reversed(rows) if row.action in ('ring', 'rung') and row.message_id is not None)
    return next((row for row in newest_first if row.action != 'ring dropped'), None)


def _failures(rows: Iterable[RingRow], message_id: int) -> int:
    return sum(row.action == 'ring failed' and row.message_id == message_id for row in rows)


def _next_due(rows: Iterable[RingRow], wanted: datetime) -> datetime:
    """`wanted`, or when the hour has room again. A try that failed counts by its own time if it may have begun a turn."""
    failed, live = list[datetime](), dict[int | None, datetime]()
    for row in rows:
        if row.action in ('ring failed', 'ring dropped'):
            live.pop(row.message_id, None)
        if row.action == 'ring failed' and row.why not in NEVER_WENT_OUT:
            failed.append(row.at)
        if row.action == 'ring' or row.pending is not None:
            live[row.message_id] = row.due or row.at
    window = sorted(at for at in (*failed, *live.values()) if wanted - timedelta(hours=1) < at <= wanted)
    return wanted if len(window) < RINGS_PER_HOUR else window[len(window) - RINGS_PER_HOUR] + timedelta(hours=1)


def claim(conn: Connection, member_id: str, message_id: int, now: datetime, ticker: bool = False, is_fired: bool = False
          ) -> Claimed:
    """Inside the write that stored the message: this chat's ring (logged 'ring'), at once or pending (`due`), or the
    ring it rides on. `is_fired`: a pending one goes out by itself here."""
    rows = ring_rows(conn, member_id)
    looked = _looked(rows)
    for row in standing(rows):  # a dead pending ring: this claim replaces it
        if row.pending is None:
            continue
        why = ('superseded' if row.action == 'ring failed' else  # a new message waits for no second try of an older one
               'expired' if row.at <= now - LOOK_BACK else  # T1 I1: no trigger fired it in time
               'looked' if row.line < looked else None)  # S1 I4: the chat looked past it
        if why is not None:
            msg_store.log(conn, _stamp(now), member_id, 'ring dropped', {'id': row.message_id, 'why': why})
            rows.append(RingRow('ring dropped', now, row.message_id, None, why))
    last = unanswered(rows)
    if last is not None and last.pending is not None:
        return Claimed(False, RIDES.format(at=clock(last.pending)) if last.pending > now else RIDES_SOON, last.pending)
    if last is not None:
        return Claimed(False, NOT_RUNG.format(why='rung before, it has not looked yet'))
    due = _next_due(rows, now + timedelta(seconds=SETTLE_SECONDS) if ticker else now)
    if due <= now:
        msg_store.log(conn, _stamp(now), member_id, 'ring', {'id': message_id})
        return Claimed(True)
    msg_store.log(conn, _stamp(now), member_id, 'ring', {'id': message_id, 'due': _stamp(due)})
    return Claimed(False, (RING_DUE if ticker or is_fired else RING_DUE_NO_TICKER).format(at=clock(due)), due)


def clock(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime('%H:%M')


def ring(env: Mapping[str, str], project: Path, chat: msg_store.ChatMember, message_id: int, count: int, now: datetime,
         is_task: bool = False) -> str:
    """After that write: ring the chat; the line to print. A failed ring is due again while its message waits unread, and
    gives the claim back: the next message may ring at once."""
    from sessions_msg_members import script_command  # here, not at the top: it sits above this part
    why = _ring(env, chat.thread_hash, (TASK_NOTICE if is_task else NOTICE).format(
        count=count, command=script_command(config_root(env), for_chat=True)))
    if why is None:
        return RUNG
    try:
        due, is_fired = _note_failure(project, chat.member_id, message_id, why, now)
    except StoreBusy:  # once more: unsaid, this ring counts as gone out
        due, is_fired = _note_failure(project, chat.member_id, message_id, why, now)
    if due is None:
        return NOT_RUNG.format(why=why)
    return (NOT_RUNG_YET if is_fired else NOT_RUNG_NO_TICKER).format(why=why, at=clock(due))


def _note_failure(project: Path, member_id: str, message_id: int, why: str, now: datetime) -> tuple[datetime | None, bool]:
    """When it is tried again, None: never; whether that try goes out by itself."""
    from sessions_msg_ring_due import is_fired_here  # as above
    with _writing(project) as conn:
        rows, message = ring_rows(conn, member_id), msg_store.message(conn, message_id)
        live = standing(rows)
        is_over = (_failures(rows, message_id) + 1 >= RING_TRIES or message is None or message.collected_at is not None
                   or bool(live) and live[-1].message_id != message_id)  # a newer ring stands for it
        due = None if is_over else _next_due([*rows, RingRow('ring failed', now, message_id, None, why)], now + RING_AGAIN)
        msg_store.log(conn, _stamp(now), member_id, 'ring failed',
                      {'id': message_id, 'why': why, **({'due': _stamp(due)} if due is not None else {})})
        return due, is_fired_here(conn, project, now)


def ring_seat(env: Mapping[str, str], project: Path, chat: msg_store.ChatMember, now: datetime, is_backup: bool = False) -> bool:
    """Ring the chat the coordinator's seat was just offered to; whether Codex took it. Logged, outside RINGS_PER_HOUR
    and the messages' rings (ring_rows): the offers have a limit of their own."""
    return _ring_apart(env, project, chat, 'seat ring', BACKUP_NOTICE if is_backup else SEAT_NOTICE, now)


def ring_holder(env: Mapping[str, str], project: Path, chat: msg_store.ChatMember, now: datetime) -> bool:
    """Ask a coordinator that gave no sign for long whether it answers, before its backup comes. Its log line is no act of the chat."""
    return _ring_apart(env, project, chat, 'seat wake', WAKE_NOTICE, now)


def ring_admitted(env: Mapping[str, str], project: Path, chat: msg_store.ChatMember, now: datetime) -> bool:
    """Ring the chat the user just let in by a press: one ring a press, so outside the limits as ring_seat."""
    from sessions_msg_members import script_command  # as in ring
    return _ring_apart(env, project, chat, 'admit ring', ADMIT_NOTICE.format(
        command=script_command(config_root(env), for_chat=True)), now)


def ring_plan(env: Mapping[str, str], chat: msg_store.ChatMember) -> str | None:
    """Ring the coordinator for its plan; why it failed, else None. Its caller logged it, in the write that asked the seat."""
    from sessions_msg_members import script_command  # as in ring
    return _ring(env, chat.thread_hash, PLAN_NOTICE.format(command=script_command(config_root(env), for_chat=True)))


def _ring_apart(env: Mapping[str, str], project: Path, chat: msg_store.ChatMember, action: str, notice: str, now: datetime
                ) -> bool:
    with _writing(project) as conn:
        msg_store.log(conn, _stamp(now), chat.member_id, action, {})
    why = _ring(env, chat.thread_hash, notice)
    if why is not None:
        with _writing(project) as conn:
            msg_store.log(conn, _stamp(now), chat.member_id, f'{action} failed', {'why': why})
    return why is None


def _ring(env: Mapping[str, str], thread_hash: str, notice: str) -> str | None:
    program = codex_program()
    if program is None:
        return 'no codex command found'
    chat = codex_chats.find_chat(env, thread_hash)
    if chat is None:
        return 'its chat file was not found'
    kept = {key: value for key, value in env.items() if not key.upper().startswith(DROPPED_ENV)}
    return run([*program, 'queue', '--thread', chat.thread, '--message', notice], kept)


def codex_program() -> list[str] | None:
    """The argv start of a Codex Sinter can start: the user's command, else the VS Code extension's own copy."""
    command = codex_command()
    if command is not None:
        return command
    carried = extension_codex(Path.home())
    return [str(carried)] if carried is not None else None


def extension_codex(home: Path) -> Path | None:
    """The program inside the newest Codex extension of VS Code: it is on no PATH, its folder's name changes at each update."""
    found: list[tuple[tuple[int, ...], Path]] = []
    for editor in EXTENSION_FOLDERS:
        try:
            folders = list((home / editor / 'extensions').iterdir())
        except OSError:
            continue
        for folder in folders:
            named = EXTENSION.fullmatch(folder.name)
            if named is not None:
                version = tuple(int(part) for part in named.group(1).split('.'))
                found += [(version, path) for path in folder.glob('bin/*/codex.exe' if WINDOWS else 'bin/*/codex')
                          if path.is_file() and os.access(path, os.X_OK)]
    return max(found)[1] if found else None


def extension_only() -> Path | None:
    """The VS Code extension's program where the user has no `codex` command to type. In a chat the extension runs, its own
    folder is on PATH too: not the user's."""
    entries = os.environ.get('PATH', os.defpath).split(os.pathsep)
    own = [entry for entry in entries if not any(EXTENSION.fullmatch(part) for part in Path(entry).parts)]
    try:
        return None if find_program('codex', os.pathsep.join(own)) is not None else extension_codex(Path.home())
    except (OSError, RuntimeError):  # a folder it may not read, no home: the texts stand without it
        return None


def resume_typed(shell: str) -> str:
    """The line that lists the project's Codex chats, as typed in a terminal in its folder (`shell`: sessions_harness.SHELLS).
    The home folder as $HOME, which both shells read: its name is often the user's, and a line with a private name is held back."""
    carried = extension_only()
    if carried is None:
        return RESUME
    within = str(carried.relative_to(Path.home()))
    return f'{"& " if shell == "powershell" else ""}"$HOME{os.sep}{within}" resume'


def codex_command() -> list[str] | None:
    """The argv start of the `codex` command the user can type. npm's Windows shim is a .cmd, which cmd.exe would
    parse: node and its script instead."""
    found = find_program('codex')
    if found is None or Path(found).suffix.lower() not in ('.cmd', '.bat'):
        return [found] if found is not None else None
    folder = Path(found).parent
    script = folder / 'node_modules' / '@openai' / 'codex' / 'bin' / 'codex.js'
    node = str(folder / 'node.exe') if (folder / 'node.exe').is_file() else find_program('node')
    return [node, str(script)] if node is not None and script.is_file() else None


def run(argv: list[str], env: Mapping[str, str]) -> str | None:
    """None: Codex took it; else why not. An argument list, no shell (tests: a seam)."""
    try:
        done = subprocess.run(argv, env=dict(env), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=RING_SECONDS,
                              creationflags=NO_WINDOW if WINDOWS else 0)
    except subprocess.TimeoutExpired:
        return f'codex did not answer in {RING_SECONDS} s'
    except OSError:
        return 'codex did not start'
    return None if done.returncode == 0 else f'codex ended with code {done.returncode}'
