"""Resume lines per harness (j531). Renderer: typed argv items -> one command line; no free text passes. Plan: how a
registered chat is continued, from what the database and the harness table already hold (spec D1, D3)."""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shlex
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence

import harness_table
import outside_hook_core
from sessions_agreement import _script_path
from sessions_base import _one_line, process_state, Refusal, State
from sessions_transcript import find_transcript
from sessions_command_words import command_word, SHORT_ID
from sessions_directory import build_directory, Directory, find_caller
from sessions_files import load_session_files, SessionFile
from sessions_outside_rows import ended_since_seen, harness_of
from sessions_resolve import resolve_session

ITEM_KINDS = ('command', 'flag', 'id', 'verb', 'path', 'literal', 'target')
SHELLS = ('powershell', 'posix')  # the resume verb's --shell choices
BOTH = 'both'  # one line both shells read alike (j529 D3): the path double-quoted, forward slashes
QUOTINGS = (*SHELLS, BOTH)
# ASCII-only classes + fullmatch: no \w (Unicode look-alikes), no re.match + $ (trailing newline)
ID_PATTERN = '[0-9A-Za-z][0-9A-Za-z-]*'  # spec D3; no leading dash
BARE_PATTERNS = {
    'command': re.compile('[0-9A-Za-z][0-9A-Za-z._-]*'),  # '.' first = dot-source / source
    'flag': re.compile('[0-9A-Za-z._-]+'),
    'verb': re.compile('[0-9A-Za-z._-]+'),
    'id': re.compile(ID_PATTERN),
    'literal': re.compile('(?:--?)?[a-z][a-z-]*'),  # word or flag of a caller's closed list: each word checked too
    'target': re.compile(f'{ID_PATTERN}:{ID_PATTERN}'),  # role:member (j529 D6)
}
# 'both': no character either shell expands inside double quotes ($ ` " in PowerShell, $ ` in POSIX) or cmd.exe acts on
BOTH_PATH = re.compile('[0-9A-Za-z _.:/~-]+')
ROLE_TARGET = re.compile(f'({ID_PATTERN}):({ID_PATTERN})')
# PowerShell reads all five as a single quote; doubling one escapes it (EscapeSingleQuotedStringContent)
POWERSHELL_QUOTES = "'\u2018\u2019\u201a\u201b"
BACKSLASH = chr(92)
# PowerShell 5.1 passes a space-free argument unquoted; a batch shim (python.bat, claude.cmd) lets cmd.exe re-read it
CMD_SPECIAL = '&^%|<>'
UNSEEN_CATEGORIES = ('Cc', 'Cf', 'Zl', 'Zp')  # C0, DEL, C1; bidi and zero-width format; line, paragraph separators


@dataclass(frozen=True)
class Item:
    text: str
    kind: str


def default_shell() -> str:
    return 'powershell' if os.name == 'nt' else 'posix'


def _quote_path(text: str, shell: str) -> str:
    # PowerShell 5.1 legacy native-arg passing: drops '' args, leaves " unescaped, "...\" eats the close
    if not text or '"' in text or text.endswith(BACKSLASH):
        raise ValueError('path is empty, holds a double quote or ends in a backslash')
    if text.startswith('-'):  # quoted or not, the command reads it as an option
        raise ValueError('path starts with a dash')
    if any(unicodedata.category(character) in UNSEEN_CATEGORIES for character in text):
        raise ValueError('path holds a control, format or line separator character')
    if shell == 'powershell':
        if any(character in CMD_SPECIAL for character in text):
            raise ValueError('path holds a character cmd.exe acts on')
        return "'" + ''.join(character * 2 if character in POWERSHELL_QUOTES else character
                             for character in text) + "'"
    if shell == BOTH:
        text = text.replace(BACKSLASH, '/')
        if not BOTH_PATH.fullmatch(text):
            raise ValueError('path holds a character a pasted command cannot carry')
        return f'"{text}"'
    return shlex.quote(text)


def _bare(item: Item) -> str:
    if not BARE_PATTERNS[item.kind].fullmatch(item.text):
        raise ValueError(f'{item.kind} item holds characters outside its pattern')
    # PowerShell 5.1 splits a native arg that starts with '-' at its first '.'
    if item.text.startswith('-') and '.' in item.text:
        raise ValueError(f'{item.kind} item starts with a dash and holds a dot')
    return item.text


def _checked_literals(literals: Sequence[str]) -> frozenset[str]:
    """The caller's closed word list, each word in the literal form (a list is never one string)."""
    if isinstance(literals, str):
        raise ValueError('literals is one string, not a list of words')
    for word in literals:
        if not isinstance(word, str) or not BARE_PATTERNS['literal'].fullmatch(word):
            raise ValueError('a listed literal holds characters outside the literal form')
    return frozenset(literals)


def render(items: Sequence[Item], shell: str, literals: Sequence[str] = ()) -> str:
    """One command line; raises ValueError on any item that is not one of ITEM_KINDS' safe forms. A `literal` item
    must be one of `literals`; shell `both` writes a line PowerShell and POSIX shells read alike."""
    if shell not in QUOTINGS:
        raise ValueError(f'unknown shell: {shell!r}')
    allowed = _checked_literals(literals)
    if not items or items[0].kind != 'command':
        raise ValueError('first item must be a command')
    words = []
    for item in items:
        if item.kind not in ITEM_KINDS:
            raise ValueError(f'unknown item kind: {item.kind!r}')
        if not isinstance(item.text, str):
            raise ValueError(f'{item.kind} item text is not a string')
        if item.kind == 'literal' and item.text not in allowed:
            raise ValueError('literal item is not in the given list')
        words.append(_quote_path(item.text, shell) if item.kind == 'path' else _bare(item))
    return ' '.join(words)


# -- plan (spec D1) --------------------------------------------------------------------------------------------------

MODES = ('running', 'resume', 'recover', 'picker', 'none')
TRANSCRIPT_GONE = 'transcript gone'
FOLDER_GONE = 'folder gone: {folder}'
FOLDER_GONE_HEAD = 'folder gone ({folder})'  # the recover line's head: its ': ' is the instruction's
NO_FOLDER = 'no folder kept'  # the row stores none
ID_NOT_KEPT = 'id not kept'
ID_UNUSABLE = 'id not usable'  # recover head for ID_NOT_KEPT: the id stands, the table or renderer refuses it
UNCHECKED = 'unchecked'  # Sinter cannot see whether the harness still holds that session
RECORDS_UNREADABLE = 'records unreadable'  # running state unknown: planned as closed
RUNNING = 'running'
MAYBE_RUNNING = 'cannot tell whether it runs'  # records unreadable, or a pid with no start time
NO_RESUME = 'no resume command'
UNKNOWN_HARNESS = 'not a known harness'
REASON_JOIN = '; '
THIS_FOLDER = 'this folder'  # no stored folder (a member without a row), as `closed` says it
UNWRITABLE_LINE = 'No command line printed: it cannot be written safely ({reason}).'
PYTHON = 'python'  # the command name recover-prompt's own lines use (sessions_adopt.rebuild_steps)
RECOVER_VERB = 'recover-prompt'
SHORT_ID_SHARED = 13  # 8 hex, '-', 4 hex: dashes kept, as the resolver's startswith reads it
# What outside_hook_core.row_id stores for an id it cannot keep: a pattern taking it cannot tell own ids from hashes
HASH_FORM = ('0123456789abcdef' * 4)[:outside_hook_core.ROW_ID_MAX]


@dataclass(frozen=True)
class Plan:
    harness: str
    label: str
    name: str
    mode: str
    argv: tuple[str, ...] | None
    cwd: str | None
    reason: str | None
    recover: tuple[str, ...] | None
    picker: tuple[str, ...] | None


def short_id(session_id: str, others: Iterable[str]) -> str:
    """The id key resolve_session finds this session by: 8 characters, 13 when another id shares the 8."""
    head = session_id[:SHORT_ID].casefold()
    shared = any(other != session_id and other[:SHORT_ID].casefold() == head for other in others)
    return session_id[:SHORT_ID_SHARED if shared else SHORT_ID]


def session_word(name: str | None, session_id: str, directory: Directory,
                 files: Mapping[str, SessionFile] | None = None) -> str:
    """A session as a printed command's argument (spec G4): its bare name, else its pool-aware id key. A name some
    pool id starts with (Pi, Antigravity rows too) is no name: the resolver reads an id start first. Nor is one a role
    answers to (sessions_role_shelf.typed_name)."""
    from sessions_role_shelf import typed_name  # call time: needed for a printed command alone
    files = load_session_files(directory.root) if files is None else files
    pool = _pool_ids(directory, files)
    return command_word(typed_name(directory, name, session_id, files), short_id(session_id, pool), pool)


def resume_plan(root: Path, env: Mapping[str, str], now: datetime, target: str,
                state_of: Callable[[int, int | None], State] = process_state) -> Plan:
    """How `target` (a name or id key, outside rows included; `R:M` = member M of role R first) is continued. Writes
    nothing; the resolver's Refusal for an unknown or ambiguous target."""
    caller = find_caller(root, env, need_records=False)
    records = list(caller.records) if caller.records_read else None
    member = _role_member(caller.root, target, records, state_of)
    if member is not None:
        main, harness, conversation, live = member
        if conversation is None:
            return member_plan(harness)
        if main != caller.root:  # a linked worktree's caller: the member's row lives in the main tree (j529 D1)
            caller = dataclasses.replace(caller, root=main)
        directory = build_directory(root, env, now, state_of, caller=caller)
        return plan_for_row(directory, load_session_files(main), conversation, root, unread=not caller.records_read,
                            live=live)
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    who = resolve_session(directory, target, files=files, antigravity=True)
    return plan_for_row(directory, files, who.session_id, root, who.name, unread=not caller.records_read)


def plan_for_row(directory: Directory, files: Mapping[str, SessionFile], session_id: str, root: Path,
                 name: str | None = None, unread: bool = False, live: bool | None = False) -> Plan:
    """resume_plan's planning once the session is known: `session_id` a row's conversation id in the project
    `directory` was built for; `root` the config folder; `name` defaults to the row's own; `unread`: the records
    could not be read; `live`: a role member's liveness from the records (True running, None cannot say -> a plan
    that starts nothing; j529 I2). Writes nothing."""
    outside = harness_of(session_id)
    harness = outside if outside is not None else _bare_harness()
    file = files.get(session_id)
    name = name if name is not None else directory.display.get(session_id) or (file.name if file else None) or \
        session_id[:SHORT_ID]
    entry = _entry(harness)
    if entry is None:
        return Plan(harness, harness, name, 'none', None, None, UNKNOWN_HARNESS, None, None)
    if live or _running(directory, session_id):
        return Plan(harness, entry.label, name, 'running', None, file.cwd if file else None, RUNNING, None, None)
    if live is None:  # maybe running: never a second process on the conversation
        return Plan(harness, entry.label, name, 'none', None, None, MAYBE_RUNNING, None, None)
    if outside is None:
        return _claude_plan(entry, name, session_id, file, root, directory.root, _pool_ids(directory, files),
                            unread=unread)
    return _outside_plan(entry, name, session_id, file, directory.root)


def _role_member(project: Path, target: str, records: list | None, state_of: Callable[[int, int | None], State]
                 ) -> tuple[Path, str, str | None, bool | None] | None:
    """`target` as R:M naming a member of role R in the main tree's role store: (main tree, the member's harness, its
    row's conversation id or None when it has no row or is a Codex chat, whose row holds no id Codex knows, its liveness
    by the records as role lines read it); else None (the resolver reads `target` as a name)."""
    found = ROLE_TARGET.fullmatch(target)
    if found is None:
        return None
    import sessions_role  # function-local: the role stack loads only for a target of role:member form
    import sessions_role_codex
    import sessions_role_lines
    import sessions_role_store as roles
    from sessions_files import _reading
    main = sessions_role.main_tree(project)
    if main is None:
        return None
    with _reading(main) as conn:
        member = roles.member(conn, found[1], found[2]) if conn is not None else None
        if conn is None or member is None:
            return None
        row = (conn.execute('SELECT conversation_id FROM sessions WHERE id = ?', (member.session_row,)).fetchone()
               if member.session_row is not None and not sessions_role_codex.reads_as_codex(member) else None)
        live = sessions_role_lines.member_live(conn, member, records, state_of)
    return main, member.harness, row[0] if row and row[0] else None, live


def member_plan(harness: str) -> Plan:
    """A role member whose chat no row names for its harness: the harness's picker, else none."""
    entry = _entry(harness)
    if entry is None:
        return Plan(harness, harness, harness, 'none', None, None, UNKNOWN_HARNESS, None, None)
    if entry.resume.picker:
        return Plan(harness, entry.label, entry.label, 'picker', None, None, ID_NOT_KEPT, None,
                    tuple(entry.resume.picker))
    return Plan(harness, entry.label, entry.label, 'none', None, None, NO_RESUME, None, None)


def _entry(name: str) -> harness_table.Harness | None:
    try:
        return harness_table.get(name)
    except KeyError:
        return None


def _bare_harness() -> str:
    """The table's harness whose rows hold the bare id (row_prefix '')."""
    return next(name for name in harness_table.names() if harness_table.get(name).row_prefix == '')


def _running(directory: Directory, session_id: str) -> bool:
    """Running as the directory knows it; an outside row live by build_directory's board rule (busy or not yet
    quiet, not ended since seen)."""
    if session_id in directory.aliases or any(row.session_id == session_id for row in directory.running):
        return True
    return any(row.session_id == session_id and (row.busy or row.quiet is None)
               and not ended_since_seen(row.ended_at, row.seen_at)
               for row in (*directory.antigravity, *directory.pi_sessions))


def _pool_ids(directory: Directory, files: Mapping[str, SessionFile]) -> list[str]:
    """Every id in the resolver's pools: running, antigravity, pi_sessions, dormant, old, files."""
    return [*(row.session_id for row in directory.running),
            *(row.session_id for row in (*directory.antigravity, *directory.pi_sessions)),
            *(entry.session_id for entry in (*directory.dormant, *directory.old)), *files]


def _writable(session_id: str) -> bool:
    """The renderer writes it as an id item."""
    try:
        _bare(Item(session_id, 'id'))
    except ValueError:
        return False
    return True


def _argv(harness: str, session_id: str) -> tuple[str, ...] | None:
    """The table's resume argv for an id both the table and the renderer take, else None."""
    try:
        argv = harness_table.resume_argv(harness, session_id)
    except ValueError:
        return None
    return tuple(argv) if argv is not None and _writable(session_id) else None


def _folder_kept(folder: str) -> bool:
    return bool(folder) and Path(folder).is_dir()


def _folder_reason(folder: str) -> str:
    return FOLDER_GONE.format(folder=folder) if folder else NO_FOLDER


def _with_unread(reason: str | None, unread: bool) -> str | None:
    if not unread:
        return reason
    return RECORDS_UNREADABLE if reason is None else reason + REASON_JOIN + RECORDS_UNREADABLE


def _claude_plan(entry: harness_table.Harness, name: str, session_id: str, file: SessionFile | None, root: Path,
                 project: Path, others: Iterable[str], unread: bool) -> Plan:
    """Resume by the id (or former id) whose transcript stands, in its stored folder; else recover by short id."""
    folder = file.cwd if file is not None else ''
    kept = _folder_kept(folder)
    ids = (session_id, *file.former_ids) if file is not None else (session_id,)
    found = next((each for each in ids if find_transcript(root, each) is not None), None)
    argv = _argv(entry.name, found) if found is not None and kept else None
    if argv is not None:
        return Plan(entry.name, entry.label, name, 'resume', argv, folder, _with_unread(None, unread), None, None)
    key = short_id(session_id, others)
    # transcript first: the board says 'transcript gone' for the same session (T2-M1)
    reason = TRANSCRIPT_GONE if found is None else _folder_reason(folder) if not kept else ID_NOT_KEPT
    if not _writable(key):
        return Plan(entry.name, entry.label, name, 'none', None, None, _with_unread(ID_NOT_KEPT, unread), None, None)
    return Plan(entry.name, entry.label, name, 'recover', None, folder if kept else str(project),
                _with_unread(reason, unread), (PYTHON, _script_path(root), RECOVER_VERB, key), None)


def _outside_plan(entry: harness_table.Harness, name: str, row_id: str, file: SessionFile | None,
                  project: Path) -> Plan:
    """Resume by the row's own id (unchecked) when the table tells it from a row hash (spec R2); else the picker."""
    resume = entry.resume
    folder = file.cwd if file is not None else ''
    kept = _folder_kept(folder)
    picker = tuple(resume.picker) if resume.picker else None
    own = row_id[len(entry.row_prefix or ''):]
    tells = resume.id_pattern is not None and re.fullmatch(resume.id_pattern, HASH_FORM) is None
    argv = _argv(entry.name, own) if resume.by_id and tells else None
    if argv is not None and kept:
        return Plan(entry.name, entry.label, name, 'resume', argv, folder, UNCHECKED, None, picker)
    if picker is not None:
        return Plan(entry.name, entry.label, name, 'picker', None, folder if kept else str(project),
                    ID_NOT_KEPT if kept else _folder_reason(folder), None, picker)
    return Plan(entry.name, entry.label, name, 'none', None, None, NO_RESUME, None, None)


# -- lines for a person (spec D3) ------------------------------------------------------------------------------------

def plan_lines(plan: Plan, shell: str | None = None) -> list[str]:
    """The plan as printed: names and folders prose, every command line through render."""
    shell = shell or default_shell()
    folder = _one_line(plan.cwd or '') or THIS_FOLDER
    head, unread = _split_reason(plan.reason)
    still_open = ([f'Running sessions could not be read: {_one_line(plan.name)} may still be open.']
                  if unread else [])
    if plan.mode == 'running':
        return [f'{_one_line(plan.name)} is running.']
    if plan.mode == 'resume':
        lines = [f'resume: {render(_argv_items(plan), shell)}  (run in {folder})']
        if head == UNCHECKED and plan.picker:
            lines.append(_picker_line(plan, shell, folder))
        return lines + still_open
    if plan.mode == 'recover':
        assert plan.recover is not None
        command, path, verb, key = plan.recover
        return [f'{_recover_head(head)}: start a new chat in {folder} and paste what this prints:',
                render([Item(command, 'command'), Item(path, 'path'), Item(verb, 'verb'), Item(key, 'id')], shell),
                *still_open]
    if plan.mode == 'picker':
        return [_picker_line(plan, shell, folder)]
    return [f'{plan.label}: cannot be resumed ({plan.reason}).']


def _recover_head(reason: str | None) -> str:
    """One head per recover reason: the gone folder one line in brackets (no second ': '); ID_NOT_KEPT as the id
    standing but refused (closed and restore's word)."""
    gone = FOLDER_GONE.format(folder='')
    if reason is not None and reason.startswith(gone):
        return FOLDER_GONE_HEAD.format(folder=_one_line(reason[len(gone):]))
    return ID_UNUSABLE if reason is None or reason == ID_NOT_KEPT else reason


def _split_reason(reason: str | None) -> tuple[str | None, bool]:
    """(the reason before RECORDS_UNREADABLE, whether it was there)."""
    suffix = REASON_JOIN + RECORDS_UNREADABLE
    if reason == RECORDS_UNREADABLE:
        return None, True
    if reason is not None and reason.endswith(suffix):
        return reason[:-len(suffix)], True
    return reason, False


def _argv_items(plan: Plan) -> list[Item]:
    """Kinds from the table's template: first a command, `{id}` the id, the rest fixed flags."""
    assert plan.argv is not None
    template = harness_table.get(plan.harness).resume.argv or ()
    if len(template) != len(plan.argv):
        raise ValueError(f'{plan.harness}: argv does not follow the table')
    return [Item(text, 'command' if index == 0 else 'id' if item == harness_table.ID_PLACEHOLDER else 'flag')
            for index, (text, item) in enumerate(zip(plan.argv, template))]


def _picker_line(plan: Plan, shell: str, folder: str) -> str:
    assert plan.picker is not None
    items = [Item(text, 'command' if index == 0 else 'flag') for index, text in enumerate(plan.picker)]
    import sessions_msg_ring as ring  # call time: it loads what finds and starts programs
    line = render(items, shell)
    line = ring.resume_typed(shell) if line == ring.RESUME else line
    return f'{plan.label} keeps its own list: {line}  (run in {folder})'


# -- the verb (spec D4) ----------------------------------------------------------------------------------------------

def add_resume_parser(commands: argparse._SubParsersAction) -> None:
    verb = commands.add_parser('resume', help='how a chat is continued: its command line and folder (writes nothing '
                                              "but bringing this project's own older database forward, as every read "
                                              'verb does)')
    verb.add_argument('target', help='a session name or id key, Pi and Antigravity chats included')
    verb.add_argument('--json', action='store_true', help='harness, label, mode, argv, cwd, reason, recover')
    verb.add_argument('--shell', choices=SHELLS, help='quoting of the printed lines (default: powershell on Windows, '
                                                      'posix elsewhere)')


def run_resume(root: Path, env: Mapping[str, str], now: datetime, target: str, as_json: bool, shell: str | None,
               state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`resume`: read-only; the store's normal read path (it brings this project's own older database forward, as
    every read verb does). argv, recover and cwd appear here only (spec D4), never on the board or in export. A
    damaged table or a line render refuses: one-line Refusal, nothing printed."""
    try:
        plan = resume_plan(root, env, now, target, state_of)
        try:
            lines = None if as_json else plan_lines(plan, shell)
        except ValueError as refused:  # render: an item outside its safe form (the script path, a table item)
            raise Refusal(UNWRITABLE_LINE.format(reason=refused)) from None
    except harness_table.HarnessTableError as damaged:
        raise table_refusal(damaged) from None
    if lines is None:
        print(json.dumps({'harness': plan.harness, 'label': plan.label, 'mode': plan.mode,
                          'argv': list(plan.argv) if plan.argv is not None else None, 'cwd': plan.cwd,
                          'reason': plan.reason, 'recover': list(plan.recover) if plan.recover is not None else None}))
        return 0
    for line in lines:
        print(line)
    return 0


def table_refusal(damaged: harness_table.HarnessTableError) -> Refusal:
    """A damaged harness table as join's one-line refusal (no traceback, no argv run)."""
    from sessions_role import TABLE_UNREADABLE  # loaded only on this path: sessions_role pulls in the role stack
    return Refusal(TABLE_UNREADABLE.format(path=harness_table.TABLE_FILE, reason=damaged.reason))
