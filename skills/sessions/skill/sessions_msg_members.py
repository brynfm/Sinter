"""msg join, admit, revoke, leave, members (S2 spec docs/s2/2026-12-14-s2-messaging-spec.md D2): a Codex chat's
identity by its thread id, admission by a code only the user carries, and `speaker`, the member a msg verb's caller is
(a registered Claude session or an admitted Codex chat). The store holds sha256 hex of the thread id and of the code;
nothing here prints either, or a hash. Part of sessions.py, one module per area."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import outside_hook_core as core
import role_identity as identity
import sessions_pi_caller as pi_caller
import sessions_msg_store as msg_store
import sessions_msg_trust as msg_trust
import sessions_user_view as user_view  # process_walk read through the module: tests set the walk there
from role_fence import ROLE_POWERS
from role_identity import Caller, Proc
from sessions_base import _one_line, DATABASE, Refusal, STAMP_FORMAT, _stamp
from sessions_directory import find_caller
from sessions_external import _holds_private, _shown_outside
from sessions_files import _reading, _writing
from sessions_store import classified, Connection, key_of, sanitize

ADMIT_CODE_MINUTES = 10  # a code's life; also the window wrong codes are counted in
ADMIT_TRIES_MAX = 3  # wrong codes one admitting caller may type within ADMIT_CODE_MINUTES
PENDING_MAX = 5  # pending rows per project; the oldest expired one makes room
ADMIT_SHOWN_HOURS = 24  # the board shows an admission this long (spec D2 "Admit shown"; the board task reads it)
ADMIT_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ'  # 24 letters: no I or O (look like 1 and 0)
CODE_LENGTH = 6
LABEL_PATTERN = r'^[A-Za-z0-9 ._-]{1,40}$'
CODEX_THREAD_ENV = user_view.CODEX_THREAD_ENV  # the name the Codex binary carries (T0); one source
WORKER_ENV = ('CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID', 'PI_SESSION_ID')  # a dispatcher's env inherited: a worker
CODEX_SESSION_ENV = 'CODEX_SESSION_ID'  # T0: the thread id in a chat, another id in its sub-agents (ruling d411)
WALK, ENV_ONLY, SUBAGENT = 'walk', 'env', 'subagent'  # codex_how: a Codex chat's proof; a sub-agent's refusal
RESERVED_LABELS = ('user', 'owner', 'board', 'coordinator')
OWNER = 'user'  # admitted_by / ended_by when the owner proved itself at the console
EXPIRED = 'expired'  # ended_by of a pending row whose code ran out, ended to make room
_CODE_TEXT = re.compile(r'[A-Za-z -]{%d,%d}' % (CODE_LENGTH, CODE_LENGTH * 4))  # letters, spaces, hyphens only
_MEMBER_ID = re.compile(r'codex-[0-9a-f]{8}')  # msg_store.mint_codex_id's form
_WRONG = {'reason': 'wrong code'}  # msg_log detail of a wrong admit code: the lock counts these only

ONLY_USER_ADMITS = 'Only the user admits a chat.'
NO_THREAD = 'this Codex chat has no thread id'
WORKER_NO_MEMBERSHIP = 'workers carry no membership; report to whoever sent you'
SUBAGENT_REFUSED = 'a Codex sub-agent cannot use msg; its chat can'
NOT_MEMBER = 'not a member of this project'
WAITING = 'waiting for admission until {time}'
WAIT_EXPIRED = 'your admission code expired at {time}: run msg join for a new one'
JOINED_BY_TRUST = 'joined {label} ({member}): the user trusts the Codex chats of this folder'
ONLY_USER_TRUSTS = 'Only the user turns Codex trust on or off, in a Claude chat of this project.'
ADMITTED = 'messages only: no role, no work, no approval'
CARRY_CODE = ('Show the user this line, word for word, then carry on with your task: Give this to any Claude chat of '
              'this project to let me message them: sessions.py msg admit {code}')  # says itself what to run
CARRY_ONLY = 'Only the user carries this code. Do not write it anywhere else.'
CODEX_ONLY = 'only a Codex chat joins or leaves; a Claude session registered here is a member already'
ALREADY_MEMBER = 'this chat is a member already ({member})'
LABEL_SHAPE = 'a label is 1 to 40 of letters, digits, space, dot, underscore and hyphen'
LABEL_PRIVATE = 'that label holds a private name'
LABEL_RESERVED = 'label {label} is reserved'
LABEL_ROLE = 'label {label} is a role name here'
LABEL_TAKEN = 'label {label} is taken in this project'
PENDING_FULL = '{count} chats wait for admission here: no new one until {time}'
WRONG_CODE = 'no chat waits for admission with that code'
CODE_EXPIRED = 'that code expired at {time}: the chat runs msg join again for a new one'
ADMIT_LOCKED = '{tries} wrong codes: your admits are refused until {time}'
ONLY_MEMBERS_REVOKE = 'Only a Claude session of this project or the user revokes a chat.'
NO_LIVE_CHAT = 'no live chat {member} here'
NO_CHAT = 'no live chat with that id here'
STILL_HOLDS = 'still holds {role}: the user moves it'
NO_STORE = 'this project has no sessions database yet: refused, nothing written'


@dataclass(frozen=True)
class Speaker:
    member_id: str  # str(sessions row) for Claude, `codex-<8 hex>` for Codex
    harness: str  # one of role_identity.HARNESSES
    label: str  # Claude: its session name (else its row); Codex: its join label
    session_row: int | None  # Claude's sessions row; None for Codex
    proof: str = 'session'  # Codex: codex_how's WALK or ENV_ONLY (logged with each use; msg members shows it)


# -- codes --------------------------------------------------------------------------------------------------------------

def normalise_code(text: str) -> str:
    """Case-folded, letters a-z only: 'KRT-WQZ', 'k r t w q z' and 'krtwqz' are one code."""
    return ''.join(letter for letter in text.casefold() if 'a' <= letter <= 'z')


def admit_code_shape(value: str) -> bool:
    """The admit argument is code-made, never free text (sender gate validator): letters, spaces and hyphens only,
    normalising to CODE_LENGTH letters of ADMIT_ALPHABET."""
    code = normalise_code(value)
    return (_CODE_TEXT.fullmatch(value.strip()) is not None and len(code) == CODE_LENGTH
            and all(letter.upper() in ADMIT_ALPHABET for letter in code))


def member_id_shape(value: str) -> bool:
    """A Codex member id (sender gate validator for revoke)."""
    return _MEMBER_ID.fullmatch(value.strip()) is not None


def make_code() -> str:
    return ''.join(secrets.choice(ADMIT_ALPHABET) for _ in range(CODE_LENGTH))


def code_hash(code: str) -> str:
    """What the store keeps of a code: sha256 hex of its normalised form."""
    return _sha(normalise_code(code))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


# -- who calls ----------------------------------------------------------------------------------------------------------

def _claude_row(caller: Caller) -> int | None:
    """The caller's sessions row when it is a Claude session this project's store proves (S1 env or /clear bridge).
    Every msg verb's one Claude gate: resolve makes a Claude under another harness a worker, no rows (j682)."""
    proven = msg_store.membership(caller.harness) == msg_store.SESSION and caller.how in ('env', 'bridge') and caller.session_rows
    return caller.session_rows[-1] if proven else None


def _codex_worker(walk: list[Proc]) -> bool:
    """Review F-I1 (lead ruling d409; S1 resolve left as is): codex rows directly above the nearest one are that
    chat's own launcher (command runner -> codex.exe, npm's node codex.js, the desktop app); any marker past them
    (another harness, UNPROVEN, a codex row after a shell) makes the caller a worker."""
    found = [identity.marker(proc) for proc in walk]
    above = found.index('codex') + 1
    while above < len(found) and found[above] == 'codex':
        above += 1
    return any(name is not None for name in found[above:])


def codex_how(env: Mapping[str, str], walk: list[Proc] | None, caller: Caller) -> str:
    """How a caller stands as a Codex chat. WALK: nearest harness Codex, under its own launcher only. ENV_ONLY (ruling
    d410): a cut walk with no marker at all (sandboxed desktop), the thread id set, no Claude, Pi or other harness env
    key; residual: a local process can learn a thread id (rollout file names). 'worker'. SUBAGENT (ruling d411):
    CODEX_SESSION_ENV set and not the thread id (T0: only a sub-agent). 'none': not a Codex chat. Grants nothing:
    admission still needs the user's code, or the project's trust switch (j686)."""
    if walk is None:
        return 'none'
    thread = (env.get(CODEX_THREAD_ENV) or '').strip()
    dispatched = any(identity._has_key(env, key) for key in WORKER_ENV)
    if msg_store.membership(caller.harness) == msg_store.OWNER_JOIN:
        if _codex_worker(walk) or dispatched:
            return 'worker'
        how = WALK
    elif (caller.harness is None and thread and not dispatched and not identity._harness_env(env)
          and all(identity.marker(proc) is None for proc in walk)):
        how = ENV_ONLY
    else:
        return 'worker' if caller.how == 'worker' else 'none'
    session = (env.get(CODEX_SESSION_ENV) or '').strip()
    return SUBAGENT if session and thread and session != thread else how


def _thread_hash(env: Mapping[str, str], walk: list[Proc] | None, caller: Caller) -> tuple[str, str]:
    """The Codex caller's (thread hash, codex_how proof): CODEX_THREAD_ENV is read here only, and only for a Codex chat
    (codex_how WALK or ENV_ONLY). A worker: WORKER_NO_MEMBERSHIP; a sub-agent: SUBAGENT_REFUSED; else NOT_MEMBER."""
    how = codex_how(env, walk, caller)
    if how in ('worker', SUBAGENT):
        raise Refusal(WORKER_NO_MEMBERSHIP if how == 'worker' else SUBAGENT_REFUSED)
    if how == 'none':
        raise Refusal(NOT_MEMBER)
    thread = env.get(CODEX_THREAD_ENV) or ''
    if not thread.strip():
        raise Refusal(NO_THREAD)
    return _sha(thread), how


def speaker(env: Mapping[str, str], project: Path, conn: Connection, walk: list[Proc] | None, *,
            now: datetime | None = None) -> Speaker:
    """Who calls a msg verb: a Claude session (S1 env or bridge) -> its row and name; a Codex chat -> its admitted
    row by thread hash. Refusal: NO_THREAD, WORKER_NO_MEMBERSHIP, NOT_MEMBER (unreadable walk, anonymous, Pi, AG, no
    row), WAITING (pending; WAIT_EXPIRED once `now` passes its code's expiry)."""
    caller = identity.resolve(env, project, walk, conn)
    row = _claude_row(caller)
    if row is not None:
        with classified(conn.path):
            found = conn.execute('SELECT name FROM sessions WHERE id = ?', (row,)).fetchone()
        return Speaker(str(row), 'claude', str(found[0]) if found is not None and found[0] else str(row), row)
    if msg_store.membership(caller.harness) == msg_store.EXTENSION_JOIN and caller.how != 'worker':
        return _pi_speaker(env, project, conn, now or datetime.now(timezone.utc))
    thread_hash, proof = _thread_hash(env, walk, caller)
    chat = msg_store.chat_member_by_thread(conn, thread_hash)
    if chat is None:
        raise Refusal(NOT_MEMBER)
    if chat.state == 'pending':
        expired = now is not None and _expired(chat, _stamp(now))
        raise Refusal((WAIT_EXPIRED if expired else WAITING).format(time=_clean(chat.code_expires)))
    return Speaker(chat.member_id, chat.harness, _clean(chat.label), None, proof)


def _pi_speaker(env: Mapping[str, str], project: Path, conn: Connection, now: datetime) -> Speaker:
    """S2.2 (j614 S2b T6): a Pi caller -> its role member (member id = its Pi row id), through the Pi caller rules: a
    session id, the project Pi started in = this store's (else PI_OTHER_PROJECT), the extension's mark (spec D5). Not
    a member of a role here (never joined, or left): NOT_MEMBER."""
    session = pi_caller.session_value(env)
    if not session:
        raise Refusal(pi_caller.PI_NO_SESSION_ID)
    started = pi_caller.started_project(env)
    if os.path.normcase(started) != os.path.normcase(os.path.realpath(project)):
        raise Refusal(pi_caller.PI_OTHER_PROJECT.format(project=started.as_posix(), here=project.as_posix()))
    row = core.row_id(session, core.PI_PREFIX)
    pi_caller.require_extension(pi_caller.pi_mark(env), core.pi_state_dir(env), row, now, database_bound=True)
    with classified(conn.path):
        found = conn.execute('SELECT label FROM role_members WHERE member_id = ? AND left_at IS NULL '
                             'ORDER BY joined_at LIMIT 1', (row,)).fetchone()
    if found is None:
        raise Refusal(NOT_MEMBER)
    return Speaker(row, 'pi', _clean(found[0]), key_of(conn, row), 'extension')


def _expired(chat: msg_store.ChatMember, stamp: str) -> bool:
    """A pending row whose code ran out (as _make_room and admit judge it)."""
    return chat.state == 'pending' and (chat.code_expires or '') <= stamp


def _codex_thread(env: Mapping[str, str], project: Path, conn: Connection,
                  walk: list[Proc] | None) -> tuple[str, str]:
    """join and leave: the Codex caller's (thread hash, proof); a proven Claude session: CODEX_ONLY; any other: _thread_hash's
    refusal (NOT_MEMBER names no route, T3-M3)."""
    caller = identity.resolve(env, project, walk, conn)
    if _claude_row(caller) is not None:
        raise Refusal(CODEX_ONLY)
    return _thread_hash(env, walk, caller)


def _project(root: Path, env: Mapping[str, str]) -> Path | None:
    """The folder whose store the msg verbs open (msg_store.msg_root); None when it has no database (a refused verb
    never makes one)."""
    folder = msg_store.msg_root(find_caller(root, env, need_records=False).root)
    return folder if (folder / DATABASE).is_file() else None


def _clean(value: object) -> str:
    """A stored field as one printable line (F-M3: the store is same-user writable); None -> ''."""
    return '' if value is None else _one_line(sanitize(str(value)))


def _kept(value: object) -> str | None:
    """_clean, None kept (JSON null)."""
    return None if value is None else _clean(value)


def _say(line: str) -> int:
    print(_clean(line))  # every refusal one clean line, stored fields in it too (F-M3)
    return 1


# -- join ---------------------------------------------------------------------------------------------------------------

def _role_names(conn: Connection) -> set[str]:
    with classified(conn.path):
        found = {row[0] for row in conn.execute('SELECT role FROM role_members UNION SELECT role FROM role_bindings')}
    return {name.casefold() for name in (*found, *ROLE_POWERS)}


def _label_refusal(conn: Connection, project: Path, label: str, own: str | None, stamp: str) -> str | None:
    """Spec D2 label rules; a private name is checked before any text echoes the label. Another thread's expired pending
    row holds no label (T3-M2)."""
    if re.fullmatch(LABEL_PATTERN, label) is None:
        return LABEL_SHAPE
    if _holds_private(project, label):
        return LABEL_PRIVATE
    folded = label.casefold()
    if folded in RESERVED_LABELS:
        return LABEL_RESERVED.format(label=label)
    if folded in _role_names(conn):
        return LABEL_ROLE.format(label=label)
    if any(row.label.casefold() == folded for row in msg_store.live_members(conn)
           if row.member_id != own and not _expired(row, stamp)):
        return LABEL_TAKEN.format(label=label)
    return None


def _make_room(conn: Connection, stamp: str) -> str | None:
    """PENDING_MAX pending rows: the oldest expired ones end ('revoked' by EXPIRED) to make room; none expired ->
    the refusal line."""
    pending = [row for row in msg_store.live_members(conn) if row.state == 'pending']
    needed = len(pending) - PENDING_MAX + 1
    if needed <= 0:
        return None
    expired = sorted((row for row in pending if (row.code_expires or '') <= stamp),
                     key=lambda row: (row.code_expires or '', row.member_id))
    if len(expired) < needed:
        return PENDING_FULL.format(count=len(pending), time=min(row.code_expires or '' for row in pending))
    for row in expired[:needed]:
        msg_store.set_state(conn, row.member_id, 'revoked', stamp, EXPIRED)
        msg_store.log(conn, stamp, row.member_id, 'revoke', {'reason': 'code expired, pending rows full'})
    return None


def run_join(root: Path, env: Mapping[str, str], now: datetime, label: str) -> int:
    """A Codex chat with no live row asks to join: a pending row and a code only the user carries. Its thread's row
    still pending: refused while the code lives (the user may be typing it), a new code once it expired."""
    project = _project(root, env)
    if project is None:
        return _say(NO_STORE)
    walk = user_view.process_walk()
    stamp, name = _stamp(now), label.strip()
    with _writing(project) as conn:
        try:
            thread_hash, proof = _codex_thread(env, project, conn, walk)
        except Refusal as refusal:
            return _say(str(refusal))
        chat = msg_store.chat_member_by_thread(conn, thread_hash)
        if chat is not None and chat.state == 'member':
            return _say(ALREADY_MEMBER.format(member=chat.member_id))
        trusted = msg_trust.lets_in(env, project, conn, thread_hash)
        if not trusted and chat is not None and (chat.code_expires or '') > stamp:
            return _say(WAITING.format(time=chat.code_expires))
        problem = _label_refusal(conn, project, name, chat.member_id if chat is not None else None, stamp)
        if problem is None and chat is None:
            problem = _make_room(conn, stamp)
        if problem is not None:
            return _say(problem)
        code, expires = make_code(), _stamp(now + timedelta(minutes=ADMIT_CODE_MINUTES))
        if chat is not None:
            member_id = chat.member_id
            msg_store.set_code(conn, member_id, code_hash(code), expires, stamp, name)
        else:
            member_id = msg_store.mint_codex_id(conn)
            msg_store.insert_pending(conn, msg_store.ChatMember(member_id, 'codex', name, thread_hash, 'pending',
                                                                code_hash(code), expires, stamp, None, None, None,
                                                                None))
        msg_store.log(conn, stamp, member_id, 'join', {'again': chat is not None, 'proof': proof})
        if trusted:  # j686: the project's one yes stands in for the code
            msg_store.set_state(conn, member_id, 'member', stamp, msg_trust.BY_TRUST)
            msg_store.log(conn, stamp, member_id, 'admit', {'by': msg_trust.BY_TRUST})
    if trusted:
        print(JOINED_BY_TRUST.format(label=_clean(name), member=member_id))
        print(ADMITTED)
        return 0
    print(f'admission code {code}, valid until {expires}')
    print(CARRY_CODE.format(code=code))
    print(CARRY_ONLY)
    return 0


# -- admit, revoke, leave -----------------------------------------------------------------------------------------------

def _locked_until(conn: Connection, who: str, now: datetime) -> str | None:
    """ADMIT_TRIES_MAX wrong codes by `who` within ADMIT_CODE_MINUTES: when its window ends; else None."""
    window = timedelta(minutes=ADMIT_CODE_MINUTES)
    times = msg_store.log_times(conn, who, 'admit refused', _WRONG, _stamp(now - window))
    if len(times) < ADMIT_TRIES_MAX:
        return None
    first = datetime.strptime(times[-ADMIT_TRIES_MAX], STAMP_FORMAT).replace(tzinfo=timezone.utc)
    return _stamp(first + window)


def _console_owner(env: Mapping[str, str], walk: list[Proc] | None, action: str) -> bool:
    """S1's owner proof; an unreadable walk never opens the console."""
    if identity._has_key(env, CODEX_THREAD_ENV):  # ruling d410 (b): a chat proven by its thread id is never the owner
        return False
    return walk is not None and identity.owner_at_console(env, walk, identity.open_console(), action)


def run_admit(root: Path, env: Mapping[str, str], now: datetime, code: str) -> int:
    """A Claude session registered here, or the owner at the console, admits the pending row whose live code the user
    typed. Codex, Pi, AG, anonymous: ONLY_USER_ADMITS. Wrong codes count per admitting caller, never against a row."""
    project = _project(root, env)
    if project is None:
        return _say(NO_STORE)
    walk = user_view.process_walk()
    stamp = _stamp(now)
    with _writing(project) as conn:
        caller = identity.resolve(env, project, walk, conn)
        row = _claude_row(caller)
        if row is None and caller.harness is not None:  # Codex, Pi, AG, a Claude unproven here or under another harness
            msg_store.log(conn, stamp, None, 'admit refused', {'reason': 'caller', 'harness': caller.harness,
                                                               'how': caller.how})
            return _say(ONLY_USER_ADMITS)
        who = str(row) if row is not None else OWNER
        if (until := _locked_until(conn, who, now)) is not None:  # early: never prompt a locked owner
            return _say(ADMIT_LOCKED.format(tries=ADMIT_TRIES_MAX, time=until))
    if row is None and not _console_owner(env, walk, 'admit a Codex chat'):  # no transaction open while prompting
        return _say(ONLY_USER_ADMITS)
    with _writing(project) as conn:
        # T3-I2: the lock again, in the BEGIN IMMEDIATE that logs a wrong code or admits: parallel admits serialise here
        if (until := _locked_until(conn, who, now)) is not None:
            return _say(ADMIT_LOCKED.format(tries=ADMIT_TRIES_MAX, time=until))
        hashed = code_hash(code) if admit_code_shape(code) else None
        chat = next((found for found in msg_store.live_members(conn)
                     if found.state == 'pending' and hashed is not None and found.code_hash == hashed), None)
        if chat is None:
            msg_store.log(conn, stamp, who, 'admit refused', _WRONG)
            return _say(WRONG_CODE)
        if (chat.code_expires or '') <= stamp:
            return _say(CODE_EXPIRED.format(time=chat.code_expires))
        msg_store.set_state(conn, chat.member_id, 'member', stamp, who)
        msg_store.log(conn, stamp, chat.member_id, 'admit', {'by': who})
    print(f'admitted {_clean(chat.label)} ({_clean(chat.member_id)}), joined {_clean(chat.joined_at)}')
    print(ADMITTED)
    return 0


def run_trust(root: Path, env: Mapping[str, str], now: datetime, state: str | None) -> int:
    """`msg trust`: the switch's state, to anyone. `on` / `off`: who may admit (a Claude session registered here, on
    the user's typed word, or the owner at the console)."""
    project = _project(root, env)
    if project is None:
        return _say(NO_STORE)
    if state is not None:
        walk = user_view.process_walk()
        with _reading(project) as conn:
            caller = identity.resolve(env, project, walk, conn)
        row = _claude_row(caller)
        if row is None and (caller.harness is not None or not _console_owner(env, walk, f'turn Codex trust {state}')):
            return _say(ONLY_USER_TRUSTS)
        with _writing(project) as conn:
            msg_trust.switch(conn, state == 'on', _stamp(now), str(row) if row is not None else OWNER)
    with _reading(project) as conn:
        if conn is None:
            return _say(NO_STORE)
        print(msg_trust.line(conn))
    if state == 'off':
        print(msg_trust.STAYS)
    return 0


def _ended(conn: Connection, chat: msg_store.ChatMember, state: str, stamp: str, by: str) -> tuple[str, ...]:
    """End a live chat row (revoke or leave) and log it; the S1 roles it still holds."""
    msg_store.set_state(conn, chat.member_id, state, stamp, by)
    msg_store.log(conn, stamp, chat.member_id, 'revoke' if state == 'revoked' else 'leave', {'by': by})
    return msg_store.roles_held_by(conn, chat.member_id)


def run_revoke(root: Path, env: Mapping[str, str], now: datetime, member: str) -> int:
    """Any Claude session registered here, or the owner at the console, ends a live Codex chat row."""
    project = _project(root, env)
    if project is None:
        return _say(NO_STORE)
    walk = user_view.process_walk()
    stamp = _stamp(now)
    with _reading(project) as conn:
        caller = identity.resolve(env, project, walk, conn)
    row = _claude_row(caller)
    if row is None and (caller.harness is not None or not _console_owner(env, walk, 'revoke a Codex chat')):
        return _say(ONLY_MEMBERS_REVOKE)
    with _writing(project) as conn:
        chat = msg_store.chat_member(conn, member.strip()) if member_id_shape(member) else None
        if chat is None or chat.state not in msg_store.LIVE:
            return _say(NO_LIVE_CHAT.format(member=member.strip()) if member_id_shape(member) else NO_CHAT)
        held = _ended(conn, chat, 'revoked', stamp, str(row) if row is not None else OWNER)
    print(f'revoked {_clean(chat.label)} ({_clean(chat.member_id)})')
    for role in held:
        print(STILL_HOLDS.format(role=_clean(role)))
    return 0


def run_leave(root: Path, env: Mapping[str, str], now: datetime) -> int:
    """A Codex chat ends its own live row (pending or member)."""
    project = _project(root, env)
    if project is None:
        return _say(NO_STORE)
    walk = user_view.process_walk()
    with _writing(project) as conn:
        try:
            chat = msg_store.chat_member_by_thread(conn, _codex_thread(env, project, conn, walk)[0])
        except Refusal as refusal:
            return _say(str(refusal))
        if chat is None:
            return _say(NOT_MEMBER)
        held = _ended(conn, chat, 'left', _stamp(now), chat.member_id)
    print(f'left: {_clean(chat.label)} ({_clean(chat.member_id)}) is no longer a member here')
    for role in held:
        print(STILL_HOLDS.format(role=_clean(role)))
    return 0


# -- members ------------------------------------------------------------------------------------------------------------

def run_members(root: Path, env: Mapping[str, str], now: datetime, as_json: bool) -> int:
    """Anyone: the Claude sessions registered here and the live Codex chats. Claude names to any reader but a proven
    Claude session or the user's own terminal pass _shown_outside (R32). No code, thread id or hash is printed."""
    project = _project(root, env)
    if project is None:
        return _say(NO_STORE)
    walk = user_view.process_walk()
    with _reading(project) as conn:
        if conn is None:
            return _say(NO_STORE)
        caller = identity.resolve(env, project, walk, conn)
        with classified(conn.path):
            found = conn.execute('SELECT id, name, conversation_id FROM sessions WHERE has_file = 1 ORDER BY id')
            sessions = [(int(row[0]), str(row[1] or ''), str(row[2])) for row in found]
        chats = [(chat, msg_store.last_use(conn, chat.member_id), msg_store.last_proof(conn, chat.member_id))
                 for chat in msg_store.live_members(conn)]
        trust, trust_line = msg_trust.since(conn), msg_trust.line(conn)
    inside = _claude_row(caller) is not None or user_view.is_user_view(env.get(identity.SESSION_ENV), walk, env)
    claude = [{'id': str(row), 'name': _clean((name if inside else _shown_outside(project, name, sid)) or str(row))}
              for row, name, sid in sessions]
    stamp = _stamp(now)
    codex = [{'id': _clean(chat.member_id), 'label': _clean(chat.label),  # F-M3: the store is same-user writable
              'state': EXPIRED if _expired(chat, stamp) else _clean(chat.state), 'admitted': _kept(chat.admitted_at),
              'last_use': _kept(last), 'until': _clean(chat.code_expires) if chat.state == 'pending' else None,
              'proof': _kept(proof), 'by_trust': chat.admitted_by == msg_trust.BY_TRUST} for chat, last, proof in chats]
    if as_json:
        print(json.dumps({'claude': claude, 'codex': codex, 'trust_since': trust}))
        return 0
    shown = {'member': 'member since {admitted}, last use {last}', 'pending': 'pending until {until}',
             EXPIRED: 'code expired at {until}'}
    proofs = {ENV_ONLY: ' (proven by its thread id only: ruling d410)'}
    lines = ['Claude sessions:', *([f"  {entry['name']} ({entry['id']})" for entry in claude] or ['  none']),
             'Codex chats:']
    lines += [f"  {entry['label']} ({entry['id']}): " + shown.get(str(entry['state']), '{state}').format(
        admitted=entry['admitted'], last=entry['last_use'] or 'never', until=entry['until'], state=entry['state'])
        + proofs.get(str(entry['proof']), '') + (' (joined by trust)' if entry['by_trust'] else '')
        for entry in codex] or ['  none']
    lines.append(trust_line)
    print('\n'.join(lines))
    return 0
