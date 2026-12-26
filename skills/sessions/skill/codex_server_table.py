"""What a Codex chat may ask of Sinter's tool: a closed table of verbs, the check of a call against it, and the two
tool descriptions Codex reads. Server and child both check. Data only: runs nothing, knows no caller."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field

import sessions_msg_store as msg_store
from sessions_base import Refusal
from sessions_msg_send import MSG_TEXT_MAX
from sessions_store import STAGES

READ, ASK = 'sessions', 'sessions_ask'  # ASK: what Codex shows the user before it runs
ID_MAX, LINE_MAX = 32, 200
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]*')  # a role's name, or m<N>
_NEVER_IN_A_LINE = frozenset({'Cc', 'Cf', 'Cs', 'Zl', 'Zp'})  # controls, unseen marks, lone surrogates, line breaks

NO_TOOL = 'no such tool'
NO_VERB = 'no such verb'
NO_OPTION = 'an option it does not take'
WHAT = {'flag': 'true or false', 'line': 'one line of text that does not begin with -', 'text': 'text', 'id': 'a plain name or number',
        'word': 'one of its words'}


@dataclass(frozen=True)
class Option:
    kind: str  # a key of WHAT
    required: bool = False
    limit: int = 0  # characters; 0 for flag and word
    words: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    tool: str
    verb: str
    options: Mapping[str, Option] = field(default_factory=dict)
    call: str = ''  # the child's function
    about: str = ''  # to the chat: what its options do
    look: str = ''  # to the chat, after a call cut off that may have changed something
    changed_by: tuple[str, ...] = ()  # the options that make a call such a one; none named: every call is


WORK = ('Your jobs: your own, which stay with you whatever role you hold, and those of the role you hold. No option: the '
        'list. job (j and its number): that job whole. new (its title): makes a job, the role\'s while you hold one, else '
        'your own. With job, one change a call: stage moves it, or opens again one of your own that you closed; current '
        'makes it the one you work on; done closes it, one of your own at spec or plan only with a note that says why. '
        'note: one line for its history, with new or a change; with done it also goes to the chat that sent the job.')

TAKE_SEAT = "Takes the coordinator's seat of this project, only while its holder offers it to this chat."
JOIN_STARTED = "Lets this chat into this project's messages, only when the user's press on an offer started it for that."

TABLE: tuple[Entry, ...] = (
    Entry(READ, 'role show', {'role': Option('id', limit=ID_MAX)}, 'role_show'),
    Entry(READ, 'msg inbox', {'peek': Option('flag'), 'after': Option('id', limit=ID_MAX)}, 'msg_inbox'),
    Entry(READ, 'msg read', {'message': Option('id', True, ID_MAX)}, 'msg_read'),
    Entry(READ, 'msg done', {'message': Option('id', limit=ID_MAX)}, 'msg_done'),
    Entry(READ, 'msg sent', {'all': Option('flag')}, 'msg_sent'),
    Entry(READ, 'msg members', {}, 'msg_members'),
    Entry(READ, 'role work', {'job': Option('id', limit=ID_MAX), 'new': Option('line', limit=LINE_MAX),
                              'stage': Option('word', words=STAGES[:-1]), 'current': Option('flag'), 'done': Option('flag'),
                              'note': Option('line', limit=LINE_MAX)}, 'role_work', WORK,
          ' The change may be stored: look with role work first.', ('new', 'stage', 'current', 'done', 'note')),
    Entry(READ, 'take_seat', {}, 'take_seat', TAKE_SEAT, ' It may have worked: look with role show.'),
    Entry(READ, 'join_started', {}, 'join_started', JOIN_STARTED, ' It may have worked: look with msg members.'),
    Entry(ASK, 'msg join', {'label': Option('line', True, LINE_MAX)}, 'msg_join',
          look=' It may be stored: look with msg members.'),
    Entry(ASK, 'msg send', {'to': Option('line', True, LINE_MAX), 'text': Option('text', True, MSG_TEXT_MAX),
                            'kind': Option('word', words=msg_store.KINDS), 'reply_to': Option('id', limit=ID_MAX),
                            'quiet': Option('flag')}, 'msg_send', look=' It may be stored: look with msg sent.'))

ANNOTATIONS: Mapping[str, Mapping[str, bool]] = {
    READ: {'readOnlyHint': False, 'destructiveHint': False, 'openWorldHint': False},  # Codex runs it unasked
    ASK: {'readOnlyHint': False, 'destructiveHint': True, 'openWorldHint': False}}
ABOUT = {READ: "Sinter in this project: its roles, this chat's messages and jobs, the coordinator's seat.",
         ASK: 'Sinter in this project: join its messages, send one. The user is asked first.'}


def unsure(entry: Entry, options: Mapping[str, str | bool]) -> str:
    """What a chat reads after the end of a call whose answer never came."""
    return entry.look if not entry.changed_by or any(options.get(name) for name in entry.changed_by) else ''


def verbs(tool: str) -> str:
    """The verbs of `tool`; of both, each by its tool, where there is no such tool."""
    if tool in ABOUT:
        return f'{tool} takes: ' + ', '.join(entry.verb for entry in TABLE if entry.tool == tool)
    return '; '.join(map(verbs, ABOUT))


def _refusal(tool: str, why: str) -> Refusal:
    """One line; never holds what the chat sent."""
    return Refusal(f'Refused: {why}. {verbs(tool)}.')


def _fits(option: Option, value: object) -> bool:
    if option.kind == 'flag':
        return isinstance(value, bool)
    if not isinstance(value, str):
        return False
    if option.kind == 'word':
        return value in option.words
    if option.kind == 'id':
        return _ID.fullmatch(value) is not None
    kinds = set(map(unicodedata.category, value[:option.limit]))
    if option.kind == 'text':  # msg send cleans the rest of it; a lone surrogate has no UTF-8
        return bool(value.strip()) and 'Cs' not in kinds
    return bool(value.strip()) and not value.lstrip().startswith('-') and not kinds & _NEVER_IN_A_LINE


def checked(tool: object, verb: object, options: object) -> tuple[Entry, dict[str, str | bool]]:
    """The table's entry and the options as given, each judged by it; else a Refusal of one line."""
    if not isinstance(tool, str) or tool not in ABOUT:
        raise _refusal('', NO_TOOL)
    entry = next((each for each in TABLE if each.tool == tool and each.verb == verb), None)
    if entry is None:
        raise _refusal(tool, NO_VERB)
    given = {} if options is None else options
    if not isinstance(given, Mapping) or any(name not in entry.options for name in given):
        raise _refusal(tool, f'{entry.verb} was given {NO_OPTION}; it takes {", ".join(entry.options) or "none"}')
    for name, option in entry.options.items():
        if name not in given:
            if option.required:
                raise _refusal(tool, f'{entry.verb} needs {name}')
            continue
        value = given[name]
        if option.limit and isinstance(value, str) and len(value) > option.limit:
            raise _refusal(tool, f'{entry.verb}: {name} is over {option.limit} characters')
        if not _fits(option, value):
            words = f' ({", ".join(option.words)})' if option.words else ''
            raise _refusal(tool, f'{entry.verb}: {name} must be {WHAT[option.kind]}{words}')
    return entry, {name: given[name] for name in entry.options if name in given}


def _described(entry: Entry) -> str:
    named = [f'{name}{" (" + " | ".join(option.words) + ")" if option.words else ""}'
             f'{", required" if option.required else ""}' for name, option in entry.options.items()]
    return f'{entry.verb}: {"; ".join(named) or "no options"}' + (f'. {entry.about}' if entry.about else '')


def tools() -> list[dict[str, object]]:
    """tools/list's answer, made from TABLE."""
    listed: list[dict[str, object]] = []
    for tool, about in ABOUT.items():
        entries = [entry for entry in TABLE if entry.tool == tool]
        options = {name: {'type': 'boolean' if option.kind == 'flag' else 'string'}
                   for entry in entries for name, option in entry.options.items()}
        listed.append({
            'name': tool, 'description': '\n'.join([about, 'Verbs and their options:', *map(_described, entries)]),
            'inputSchema': {'type': 'object', 'required': ['verb'], 'additionalProperties': False, 'properties': {
                'verb': {'type': 'string', 'enum': [entry.verb for entry in entries]},
                'options': {'type': 'object', 'properties': options, 'additionalProperties': False}}},
            'annotations': dict(ANNOTATIONS[tool])})
    return listed
