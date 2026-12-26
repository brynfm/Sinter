"""One call of Sinter's tool for a Codex chat, in a process of its own (`run.py server-child`, started by codex_server).
stdin holds one JSON object; stdout gets one: {"text": ..., "refused": ...}. Who calls is what the server says there:
nothing here asks the environment or the programs above for it, so no failure turns into the user's own terminal. take_seat
and join_started look above once more: for the program the user's press started, else only to refuse."""
from __future__ import annotations

import argparse
import contextlib
import functools
import io
import json
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')  # Windows: a git.exe a chat left in the project never runs

import sessions_msg_done as msg_done  # noqa: E402 -- after the line above
import sessions_msg_members as members  # noqa: E402
import sessions_msg_send as messages  # noqa: E402
import sessions_store as store  # noqa: E402
from codex_server import caller_mark, FRAME_MAX  # noqa: E402
from codex_server_store import held  # noqa: E402
from codex_server_table import checked, Entry  # noqa: E402
from sessions_base import config_root, FILES_DIR, Refusal  # noqa: E402
from sessions_msg_store import SHA256_HEX  # noqa: E402
from sessions_join_started import run_join_started  # noqa: E402
from sessions_pi_job import assign_self_to_new_job  # noqa: E402
from sessions_role import run_role  # noqa: E402
from sessions_role_job import run_work  # noqa: E402
from sessions_seat_tool import run_take_seat  # noqa: E402
from sqlite_journal import NOT_OURS, UNDONE  # noqa: E402

KEYS = frozenset({'thread_hash', 'tool', 'verb', 'options', 'project', 'folder'})
NOT_ITS_CALLER = "Refused: Sinter's own server starts this, with a whole request."
TEXT_MAX = 1 << 16  # bytes of an answer: what a chat reads at once; codex_server.ANSWER_MAX holds it escaped
LOOK_FIRST = ' If this call sent or changed something, look first: msg sent, or role work.'
BUSY = "Another program is using this project's store of messages: call this again in a moment." + LOOK_FIRST
FOREIGN = ("Sinter did not write {name}, which lies beside this project's store of messages, so the store stays closed. "
           'Ask the user to look at that file and move it away.' + LOOK_FIRST)
LINKED = ("This project's {name} is a link. Sinter uses only files and folders of its own there, so the store of messages "
          'stays closed. Ask the user to look at that link and remove it.' + LOOK_FIRST)
UNUSABLE = ("Sinter's tool cannot use this project's store of messages now. Ask the user to run this once in their own "
            "terminal, in the project's folder: {command} role show (it says what is wrong and what helps)." + LOOK_FIRST)
UNDONE_HERE = "\nBefore this, a stopped program's half-done write to this project's store of messages was undone."
CUT = '\n(cut here: the answer is longer than 64 KiB)'


@dataclass(frozen=True)
class Call:
    """What a function of FUNCTIONS gets: the caller by its hash alone, and the options the table let through."""
    thread_hash: str
    options: Mapping[str, str | bool]
    project: Path  # the main tree: its store
    folder: Path  # the chat's own tree
    env: Mapping[str, str]


Run = Callable[[Path, Mapping[str, str], datetime, Mapping[str, str | bool], members.ChatHash], int]


def _role_show(root: Path, env: Mapping[str, str], now: datetime, options: Mapping[str, str | bool],
               given: members.ChatHash) -> int:
    asked = argparse.Namespace(role_verb='show', role=options.get('role'), json=False, agents_line=False)
    return run_role(root, asked, env, now, given=given)


def _role_work(root: Path, env: Mapping[str, str], now: datetime, options: Mapping[str, str | bool],
               given: members.ChatHash) -> int:
    asked = argparse.Namespace(job=options.get('job'), new=options.get('new'), stage=options.get('stage'),
                               current=options.get('current', False), done=options.get('done', False),
                               note=options.get('note'))
    return run_work(root, given.project, asked, env, now, given=given)


# Each takes the caller as `given`, never from `env`: that names only places (Sinter's folder, Codex's folder).
RUNS: dict[str, Run] = {
    'role_show': _role_show,
    'role_work': _role_work,
    'take_seat': lambda root, env, now, options, given: run_take_seat(root, env, now, given),
    'join_started': lambda root, env, now, options, given: run_join_started(root, env, now, given),
    'msg_inbox': lambda root, env, now, options, given: messages.run_inbox(
        root, env, now, options.get('peek', False), options.get('after'), given=given),
    'msg_read': lambda root, env, now, options, given: messages.run_read(
        root, env, now, options['message'], given=given),
    'msg_done': lambda root, env, now, options, given: msg_done.run_done(
        root, env, now, [str(options['message'])] if options.get('message') else [], given=given),
    'msg_sent': lambda root, env, now, options, given: messages.run_sent(
        root, env, now, options.get('all', False), given=given),
    'msg_members': lambda root, env, now, options, given: members.run_members(root, env, now, False, given=given),
    'msg_join': lambda root, env, now, options, given: members.run_join(
        root, env, now, options['label'], given=given),
    'msg_send': lambda root, env, now, options, given: messages.run_send(
        root, env, now, options['to'], options.get('kind', 'note'), options.get('reply_to'), options['text'], None,
        options.get('quiet', False), given=given)}


def _printed(run: Run, call: Call) -> str:
    """What `run` prints, both streams; its Refusal where it ends with a code other than 0."""
    held = io.StringIO()
    with contextlib.redirect_stdout(held), contextlib.redirect_stderr(held):
        code = run(config_root(call.env), call.env, datetime.now(timezone.utc), call.options,
                   members.ChatHash(call.thread_hash, call.project, call.folder))
    if code:
        raise Refusal(held.getvalue())
    return held.getvalue().rstrip('\n')


# Entry.call -> what runs it; nothing outside this can be asked for
FUNCTIONS: dict[str, Callable[[Call], str]] = {name: functools.partial(_printed, run) for name, run in RUNS.items()}


def _bounded(text: str) -> str:
    raw = text.encode('utf-8', 'replace')  # a lone surrogate has no UTF-8, and Codex would drop the whole answer
    return raw.decode('utf-8') if len(raw) <= TEXT_MAX else raw[:TEXT_MAX].decode('utf-8', 'ignore') + CUT


def _tree(value: object) -> Path:
    if not isinstance(value, str) or not os.path.isabs(value) or not os.path.isdir(value):
        raise Refusal(NOT_ITS_CALLER)
    return Path(value)


def _checked(request: Mapping[str, object], env: Mapping[str, str]) -> tuple[Entry, Call]:
    """The server's checks again: another program may have started this. The store's: held."""
    thread_hash = request.get('thread_hash')
    if caller_mark(env) is not None or request.keys() != KEYS or not isinstance(thread_hash, str) or (
            SHA256_HEX.fullmatch(thread_hash) is None):
        raise Refusal(NOT_ITS_CALLER)
    entry, options = checked(request['tool'], request['verb'], request['options'])
    return entry, Call(thread_hash, options, _tree(request['project']), _tree(request['folder']), env)


def _run(request: Mapping[str, object], env: Mapping[str, str]) -> str:
    entry, call = _checked(request, env)
    aside = io.StringIO()
    with contextlib.redirect_stderr(aside), held(call.project, config_root(env)):
        begins = f'{store.HELD.path}: {UNDONE}'  # that line names the user's own folders
        lines = FUNCTIONS[entry.call](call).split('\n')
    kept = [line for line in lines if not line.startswith(begins)]
    return '\n'.join(kept) + (UNDONE_HERE if len(kept) < len(lines) or begins in aside.getvalue() else '')


def _closed_store(error: store.StoreError, env: Mapping[str, str]) -> str:
    """Its own text names whole paths."""
    if error.path is not None and isinstance(error, store.StoreForeign) and NOT_OURS in error.detail:
        return FOREIGN.format(name=error.path.name)
    if error.path is not None and isinstance(error, store.StoreLinked):
        top = FILES_DIR.parts[0]
        return LINKED.format(name=top + error.path.as_posix().rpartition(f'/{top}')[2])
    return UNUSABLE.format(command=members.script_command(config_root(env)))


def main(request: Mapping[str, object], env: Mapping[str, str]) -> int:
    """Runs one request and prints its answer; 1 when refused."""
    refused = True
    try:
        text = _run(request, env)
        refused = False
    except Refusal as refusal:
        text = members._clean(refusal)  # one line: it may name what a chat stored
    except store.StoreBusy:
        text = BUSY
    except store.StoreError as error:
        text = _closed_store(error, env)
    except Exception as error:  # its text may hold what the chat sent
        text = f'Refused: {type(error).__name__}.'
    print(json.dumps({'text': _bounded(text), 'refused': refused}))
    return int(refused)


def _request(raw: bytes) -> dict[str, object]:
    """The object on stdin; {} (refused by its missing keys) for anything else."""
    try:
        found = json.loads(raw) if len(raw) <= FRAME_MAX else None
    except (ValueError, RecursionError):
        found = None
    return found if isinstance(found, dict) else {}


if __name__ == '__main__':
    with contextlib.suppress(OSError):  # Windows: what this starts ends with it, its parent gone or not
        _JOB = assign_self_to_new_job()  # held to the end: closing it ends this process
    sys.exit(main(_request(sys.stdin.buffer.read(FRAME_MAX + 1)), os.environ))
