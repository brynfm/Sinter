"""`role show` for a chat of another tool (Codex, Pi, Antigravity): the note of a role it is a member of and no other,
and no text that holds a private name. `role show` runs before every gate, so what such a chat reads is decided here.
Part of sessions.py, one module per area."""
from __future__ import annotations

import functools
import re
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

import role_identity as identity
import role_note_text as note_text
import sessions_directory
import sessions_role_store as roles
import sessions_store as store
from sessions_base import Refusal
from sessions_codex_gate import codex_caller
from sessions_external import private_check
from sessions_pi_caller import pi_context, pi_env_marked

if TYPE_CHECKING:
    from sessions_msg_members import ChatHash

HELD_BACK = '(held back: a private name)'
NOTE_NOT_YOURS = 'it has a note: only a chat proven to be a member of this role reads it here'
OLD_HANDOFF = re.compile(re.escape(note_text.COULD_NOT_WRITE) + ' Its own handoff file: .*')  # older notes: in the text
ROLES_LEFT_OUT = '{count} more, not shown: the name is private'
# Codes, ids and stamps, never a person's words. Any other text is checked, so a field added later is too
CODES = frozenset({'role', 'member', 'harness', 'harnessLabel', 'state', 'since', 'at', 'joinedAt', 'leftAt', 'mode',
                   'continue', 'tag', 'reservedFor', 'chatMember', 'standby', 'row'})


def is_outside(env: Mapping[str, str]) -> bool:
    """Whether the gates would take the caller for a chat of another tool, on one walk. A Claude chat, the user's own
    terminal: no."""
    markers = functools.cache(sessions_directory._markers_above)
    return (codex_caller(env, markers) or pi_context(env, markers).kind != 'none' or pi_env_marked(env)
            or sessions_directory.antigravity_caller(env, markers))


def own_roles(env: Mapping[str, str], project: Path, conn: store.Connection,
              given: ChatHash | None = None) -> frozenset[str]:
    """The roles the calling chat is a member of, by the message box's own proof; none for a chat it does not know.
    A Pi chat without its extension's mark is recorded as such, as every message command does."""
    from sessions_msg_members import speaker  # call time: it sits above this part
    try:
        found = speaker(env, project, conn, identity.read_walk() if given is None else None, given=given)
    except Refusal:
        return frozenset()
    with store.classified(conn.path):
        return frozenset(row['role'] for row in conn.execute(
            'SELECT role FROM role_members WHERE left_at IS NULL AND harness = ? AND ? IN (member_id, chat_member)',
            (found.harness, found.member_id)))


def is_shown(projects: Collection[Path], text: str) -> bool:
    return not private_check(*projects)(text)


def checked(projects: Collection[Path], shown: list[dict], entries: Mapping[str, dict],
            own: Collection[str]) -> tuple[list[dict], dict[str, dict], int]:
    """(views, role lines, roles left out) as an outside chat may read them, by the names lists of `projects` (the
    main tree's and the caller's own tree's). Refusal: a list is there and cannot be read, so nothing is checked."""
    is_private = private_check(*projects)
    kept = [view for view in shown if view['role'] in own or not is_private(view['role'])]
    views = [_clean({**view, 'note': _note(view, own, is_private),
                     **({'noteNotShown': True} if view['note'] and view['role'] not in own else {})}, is_private)
             for view in kept]
    lines = {view['role']: _clean(entries[view['role']], is_private) for view in kept if view['role'] in entries}
    return views, lines, len(shown) - len(kept)


def _note(view: Mapping, own: Collection[str], is_private: Callable[[str], bool]) -> dict | None:
    """The note by whole slots: a name in one part of a slot holds back all of it."""
    note = view['note']
    if note is None or view['role'] not in own:
        return None
    return {**note, 'facts': facts_shown(note['facts'], is_private), 'text': without_handoff(note['text'])}


def without_handoff(text: str) -> str:
    return OLD_HANDOFF.sub(note_text.COULD_NOT_WRITE, text)


def facts_shown(facts: Mapping, is_private: Callable[[str], bool]) -> dict:
    return {HELD_BACK if is_private(slot) else slot: HELD_BACK if is_private(' '.join(_texts(value))) else value
            for slot, value in facts.items() if slot != note_text.HANDOFF_SLOT}


def _texts(value: object) -> list[str]:
    if isinstance(value, Mapping):
        return [text for key, held in value.items() for text in (str(key), *_texts(held))]
    if isinstance(value, (list, tuple)):
        return [text for held in value for text in _texts(held)]
    return [str(value)]


def _clean(value: object, is_private: Callable[[str], bool]) -> object:
    """`value` with every text that holds a private name replaced, but under the keys CODES names."""
    return each_text(value, lambda text: HELD_BACK if is_private(text) else text, CODES)


def each_text(value: object, shown: Callable[[str], str], codes: Collection[str]) -> object:
    """`value` with every text in it as `shown` gives it, but under the keys `codes` names."""
    if isinstance(value, Mapping):
        return {key: held if key in codes else each_text(held, shown, codes) for key, held in value.items()}
    if isinstance(value, (list, tuple)):
        return [each_text(held, shown, codes) for held in value]
    return shown(value) if isinstance(value, str) else value
