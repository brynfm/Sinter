"""msg: messages between the chats of one project (S2 spec docs/s2/2026-12-14-s2-messaging-spec.md): the parser and
the dispatch, a mapping from sub-verb to handler. Member verbs (join, admit, revoke, leave, members) live in
sessions_msg_members; a module adding sub-verbs registers them with its own add_parsers(subparsers) call in
add_msg_parser and its handlers in HANDLERS. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_msg_members as members
import sessions_msg_ring_due as ring_due
import sessions_msg_send as messages
import sessions_msg_store as msg_store
from sessions_base import DATABASE, Refusal
from sessions_directory import find_caller
from sessions_store import classified, StoreReadOnly

CANNOT_WRITE = ('msg: cannot write the project store at {folder}; a sandboxed chat outside the main tree cannot '
                'reach it: open the chat in the main tree, or approve the escalation')  # T0 191952

Handler = Callable[[Path, argparse.Namespace, Mapping[str, str], datetime], int]  # (root, args, env, now) -> exit


def add_msg_parser(commands: argparse._SubParsersAction) -> None:
    msg = commands.add_parser('msg', help='messages between the chats of this project: Claude sessions, admitted '
                                          'Codex chats (S2)')
    verbs = msg.add_subparsers(dest='msg_verb', required=True)
    add_member_parsers(verbs)
    messages.add_parsers(verbs)


def add_member_parsers(subparsers: argparse._SubParsersAction) -> None:
    join = subparsers.add_parser('join', help='a Codex chat asks to join: prints a code only the user carries')
    join.add_argument('--label', required=True)
    subparsers.add_parser('admit', help='admit a waiting Codex chat by the code the user typed here').add_argument(
        'code')
    subparsers.add_parser('revoke', help="end a Codex chat's membership").add_argument('member')
    subparsers.add_parser('leave', help='a Codex chat ends its own membership')
    subparsers.add_parser('trust', help="whether the user's Codex chats of this folder join without a code; on or off "
                                        'only on the word the user typed here').add_argument(
        'state', nargs='?', choices=('on', 'off'))
    subparsers.add_parser('ring', help='ring the Codex chats whose ring is due now (the mod does this by itself)')
    subparsers.add_parser('members', help='who sends and reads messages here').add_argument(
        '--json', action='store_true')


HANDLERS: dict[str, Handler] = {
    'join': lambda root, args, env, now: members.run_join(root, env, now, args.label),
    'admit': lambda root, args, env, now: members.run_admit(root, env, now, args.code),
    'revoke': lambda root, args, env, now: members.run_revoke(root, env, now, args.member),
    'leave': lambda root, args, env, now: members.run_leave(root, env, now),
    'trust': lambda root, args, env, now: members.run_trust(root, env, now, args.state),
    'members': lambda root, args, env, now: members.run_members(root, env, now, args.json),
    'ring': lambda root, args, env, now: ring_due.run_ring(root, env, now),
    **messages.HANDLERS}


def run_msg(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    """Review F-M1: a Refusal from any msg verb (GIT_FAILED from msg_root too) exits 1 with its one clean line; caught
    here, outside every transaction (sessions_tick would map it to 2, the usage exit). Only a store that cannot be
    written gets CANNOT_WRITE (T0 191952, R-M1): a locked one or another file's error goes on to sessions_tick."""
    try:
        with classified(None):
            return HANDLERS[args.msg_verb](root, args, env, now)
    except Refusal as refusal:
        return members._say(str(refusal))
    except (StoreReadOnly, PermissionError) as error:
        folder = _store_folder(root, env)
        if isinstance(error, PermissionError) and not _names_store(error, folder):
            raise
        return members._say(CANNOT_WRITE.format(folder=folder))


def _names_store(error: PermissionError, folder: str) -> bool:
    """The error names the store's folder or a file in it."""
    return isinstance(error.filename, str) and Path(error.filename).resolve().is_relative_to(
        (Path(folder) / DATABASE).parent.resolve())


def _store_folder(root: Path, env: Mapping[str, str]) -> str:
    """The folder whose store the msg verbs open (msg_root), for the refusal line; never an id."""
    try:
        return str(msg_store.msg_root(find_caller(root, env, need_records=False).root))
    except Exception:  # the line still prints: the folder is a hint only
        return 'the main tree'
