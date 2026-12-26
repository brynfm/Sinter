"""Sender checks in the verbs (j248 S1 R20, R12, R16, R22; rev 2.4 I3-I5, rev 2.5 N1-N3): every text argument
classified (TEXT_ARGUMENTS: free text or a code-made validator), each verb's recipient kind (RECIPIENTS), the gate
`_dispatch` calls before any verb runs (sender_gate), and the named check delivery runs where it resolves its target
(judge_named; `pi run --brief`: judge_brief). Caller: a Pi session, an Antigravity chat, else the Claude session (no
level in S1, R17: its record is never read, so an unresolvable high-water root leaves Claude callers as they were).
Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import re
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from typing import Any, Literal, TYPE_CHECKING

import outside_hook_core as core
import outside_hook_high_water as reader
import sessions_high_water as high_water
import sessions_sender_check as check
from outside_hook_privacy import StoreView, Trust, valid_billing
from sessions_base import Refusal
from sessions_outside_rows import AG, PI
from sessions_pi_state import PLAN_PROVIDERS, PROVIDER

if TYPE_CHECKING:
    from sessions_pi_caller import PiContext

Kind = Literal['broadcast', 'named', 'external', 'pi-run']
Validator = Literal['free'] | Callable[[str], bool]
FREE: Literal['free'] = 'free'
CLAUDE = 'claude'  # the Claude session's harness: no level in S1 (R17), so never a title's
AG_ID_ENV = 'ANTIGRAVITY_CONVERSATION_ID'
_AG_ID = re.compile(r'[0-9A-Za-z-]{1,61}')  # I5: a plain row id; any other form core.row_id would hash


def _shape(pattern: str) -> Callable[[str], bool]:
    compiled = re.compile(pattern)
    return lambda value: compiled.fullmatch(value.strip()) is not None


def CHOICE(value: str) -> bool:
    """An argparse `choices` value: the parser refused any other (test_every_text_argument_classified checks)."""
    return True


JOB = _shape(r'j?[0-9]{1,9}')
JOBS = _shape(r'(?:j?[0-9]{1,9}|none)(?:\s*,\s*j?[0-9]{1,9})*')
HANDLE = _shape(r'[A-Za-z0-9][A-Za-z0-9:._-]{0,63}')  # a name, an id start, harness:role, p3, a provider
STAMP = _shape(r'tomorrow|last|none|[0-9][0-9TZ:.+-]{0,39}')
ASK_ID = _shape(r'(?:all|a?[0-9]{1,9})?')
NUMBER = _shape(r'none|[0-9]{1,9}')
SHA = _shape(r'[0-9a-fA-F]{7,64}')
PHASE = _shape(r'analysis|design|build|rollout|none')
STAGE = _shape(r'intake|spec|plan|build|review|gates')
GIB = _shape(r'[0-9]{1,4}(?:\.[0-9]{1,2})?')  # j299 R27: --memory-gb N
BYTES = _shape(r'[0-9]{1,15}')  # j299 M16: fetch --size, --companion-size
PROPOSAL_ID = _shape(r'[0-9a-f]{32}')  # j299 T8: pi apply ID, pi propose --status ID
DESTINATION = _shape(r'[A-Za-z0-9][A-Za-z0-9:._-]{0,63}|identity:[0-9a-f]{12,64}')  # j299 T9: trust remove

SUBVERBS: dict[tuple[str, ...], str] = {  # a verb path -> the dest naming its sub-verb (the parser's subparsers)
    (): 'command', ('backlog',): 'action', ('day',): 'action', ('plan',): 'action', ('space',): 'space_action',
    ('pi',): 'pi_verb', ('pi', 'session'): 'verb', ('pi', 'models'): 'models_verb', ('pi', 'local'): 'local_verb',
    ('pi', 'propose'): 'propose_verb',
    ('ag',): 'verb', ('gpu',): 'gpu_verb', ('privacy',): 'privacy_verb', ('privacy', 'rules'): 'rules_verb',
    ('trust',): 'trust_verb', ('store',): 'store_verb', ('role',): 'role_verb', ('msg',): 'msg_verb',
    ('fanout',): 'fanout_verb'}


def _admit_code(value: str) -> bool:
    from sessions_msg_members import admit_word_shape  # here, not at the top: that module sits above this gate
    return admit_word_shape(value)


def _member_id(value: str) -> bool:
    from sessions_msg_members import member_id_shape
    return member_id_shape(value)


PATH_MAX_CHARS = 4096


def _session_file(value: str) -> bool:
    """`pi session roles --previous` (review M1): Pi's previous session file, read for its header id only, never printed
    or delivered: an absolute path (`/` or a drive) ending `.jsonl`, no control character, at most PATH_MAX_CHARS."""
    drive = len(value) > 2 and value[0].isalpha() and value[1] == ':'
    return (len(value) <= PATH_MAX_CHARS and value.endswith('.jsonl') and value.isprintable()
            and (value.startswith('/') or drive))


_RUN: dict[str, Validator] = {'run': HANDLE}
_SESSION: dict[str, Validator] = {'session': HANDLE}
_OUTSIDE_STATUS: dict[str, Validator] = {'doing': FREE, 'stuck': FREE, 'on': HANDLE}
_PROPOSE_LOCAL: dict[str, Validator] = {  # pi propose's local-entry verbs and their model group (j299 T7)
    'name': HANDLE, 'base_url': FREE, 'alias': FREE, 'trust': CHOICE, 'add_model': HANDLE, 'thinking': HANDLE,
    'fix_rounds': NUMBER, 'max_turns': NUMBER, 'max_minutes': NUMBER, 'idle_minutes': NUMBER, 'project': FREE,
    'job': JOB}
TEXT_ARGUMENTS: dict[tuple[str, ...], dict[str, Validator]] = {
    ('setup',): {'user': FREE, 'project_part': FREE, 'style': CHOICE, 'state_dir': FREE},
    ('register',): {'note': FREE, 'offer': HANDLE, 'role': CHOICE, 'join': HANDLE},
    ('offer',): {'name': FREE, 'owns': FREE, 'why': FREE, 'role': HANDLE, 'harness': CHOICE, 'not_yours': FREE, 'read': FREE,
                 'first': FREE, 'withdraw': HANDLE, 'pressed': HANDLE, 'model': HANDLE}, ('decline',): {'role': HANDLE},
    ('backlog', 'add'): {'sender': HANDLE, 'job': FREE, 'text': FREE, 'text_file': FREE, 'project': HANDLE,
                         'phase': PHASE},
    ('backlog', 'show'): {'numbers': JOB}, ('backlog', 'done'): {'number': JOB, 'note_file': FREE, 'handed_to': JOB},
    ('wait',): {'on': HANDLE, 'job': FREE, 'then': FREE},
    ('status',): {'doing': FREE, 'upcoming': FREE, 'stuck': FREE, 'on': HANDLE, 'job': JOB, 'job_done': JOB,
                'handed_to': JOB},
    ('day', 'open'): {'pace': CHOICE}, ('day', 'set'): {'pace': CHOICE},
    ('day', 'pause'): {'until': STAMP, 'reason': FREE},
    ('budget',): {'resets_at': STAMP, 'at': STAMP}, ('usage',): {'seven_day_resets': STAMP, 'five_hour_resets': STAMP},
    ('key',): {'session': HANDLE, 'action': CHOICE},
    ('account',): {'words': FREE, 'plan': HANDLE, 'name': FREE, 'into': HANDLE},
    ('grant',): {'session': HANDLE, 'tasks': FREE},
    ('park',): {'session': HANDLE, 'reason': FREE, 'until': STAMP},
    ('halt',): {'action': CHOICE, 'words': FREE},
    ('plan', 'add'): {'session': HANDLE, 'tasks': JOBS, 'before': HANDLE}, ('plan', 'drop'): {'item': HANDLE},
    ('go',): {'task': FREE, 'entry': JOB, 'needs': CHOICE},
    ('mode',): {'action': CHOICE, 'start': STAMP, 'while_away': CHOICE, 'words': FREE},
    ('decided',): {'text': FREE, 'where': FREE, 'job': JOB},
    ('restore',): {'task': CHOICE}, ('digest',): {'since': STAMP},
    ('queue',): {'session': HANDLE, 'job': FREE, 'text': FREE, 'text_file': FREE, 'drop': JOB, 'project': HANDLE,
                 'phase': PHASE},
    ('external',): {'action': CHOICE, 'name': HANDLE},
    ('send',): {'external': HANDLE, 'to': HANDLE, 'text': FREE, 'text_file': FREE}, ('inbox',): {'external': HANDLE},
    ('ag', 'join'): {'role': HANDLE}, ('ag', 'status'): _OUTSIDE_STATUS, ('ag', 'go'): {'entry': JOB},
    ('ag', 'done'): {'job': JOB, 'note_file': FREE},
    ('pi', 'run'): {'job': JOB, 'model': HANDLE, 'tier': CHOICE, 'brief': FREE, 'test': FREE, 'private': FREE,
                    'want': CHOICE, 'out': FREE, 'resume': HANDLE},
    ('pi', 'status'): _RUN, ('pi', 'stop'): _RUN, ('pi', 'report'): _RUN, ('pi', 'diff'): _RUN, ('pi', 'land'): _RUN,
    ('pi', 'clean'): _RUN, ('pi', 'verdict'): {'run': HANDLE, 'verdict': CHOICE, 'note': FREE},
    ('pi', 'models', 'add'): {'name': HANDLE, 'model': FREE, 'thinking': HANDLE, 'project': FREE, 'notes': FREE,
                              'billing': CHOICE},
    ('pi', 'models', 'set'): {'name': HANDLE, 'model': FREE, 'thinking': HANDLE, 'tiers': FREE, 'project': FREE,
                              'notes': FREE, 'billing': CHOICE},
    ('pi', 'models', 'plan-clear'): {'provider': lambda value: value in PLAN_PROVIDERS},
    ('pi', 'models', 'remove'): {'name': HANDLE}, ('pi', 'models', 'budget'): {'provider': HANDLE},
    ('pi', 'models', 'apply'): {'file': FREE},
    ('pi', 'local', 'setup'): {'name': HANDLE, 'mode': CHOICE, 'alias': FREE, 'base_url': FREE, 'start': FREE,
                               'start_file': FREE, 'key_file': FREE, 'pi_file': FREE, 'memory_gb': GIB},
    ('pi', 'local', 'fetch'): {'url': FREE, 'sha256': SHA, 'unzip_to': FREE, 'to': FREE, 'name': HANDLE,
                               'size': BYTES, 'companion_url': FREE, 'companion_sha256': SHA, 'companion_size': BYTES,
                               'context': NUMBER, 'memory_gb': GIB},
    ('pi', 'local', 'start'): {'name': HANDLE}, ('pi', 'local', 'stop'): {'name': HANDLE},
    ('pi', 'local', 'remove'): {'name': HANDLE, 'artefact': HANDLE},  # j299 T9
    ('pi', 'propose', 'remove'): {'name': HANDLE, 'artefact': HANDLE, 'job': JOB},
    ('pi', 'propose'): {'status': PROPOSAL_ID},  # j299 T7: every propose verb's text FREE or validated (D10)
    ('pi', 'apply'): {'id': PROPOSAL_ID}, ('pi', 'smoke'): {'name': HANDLE},  # j299 T10
    ('pi', 'propose', 'adopt-server'): {**_PROPOSE_LOCAL},
    ('pi', 'propose', 'add-endpoint'): {**_PROPOSE_LOCAL},
    ('pi', 'propose', 'add-model'): {'name': HANDLE, 'model': FREE, 'thinking': HANDLE, 'project': FREE,
                                     'at_once': NUMBER, 'monthly_usd': FREE, 'max_run_usd': FREE,
                                     'fix_rounds': NUMBER, 'trust': CHOICE, 'job': JOB},
    ('pi', 'propose', 'fetch'): {'name': HANDLE, 'url': FREE, 'sha256': SHA, 'companion_url': FREE,
                                 'companion_sha256': SHA, 'to': FREE, 'context': NUMBER, 'memory_gb': GIB,
                                 'job': JOB},
    ('pi', 'propose', 'install-model'): {**{key: rule for key, rule in _PROPOSE_LOCAL.items() if key != 'base_url'},
                                         'port': NUMBER, 'start_file': FREE, 'pi_file': FREE,
                                         'runner_artefact': HANDLE, 'model_artefact': HANDLE, 'context': NUMBER,
                                         'memory_gb': GIB},
    ('pi', 'session', 'join'): {'role': HANDLE}, ('pi', 'session', 'status'): _OUTSIDE_STATUS,
    ('pi', 'session', 'roles'): {'previous': _session_file},  # Pi's previous session file: a path
    ('pi', 'session', 'go'): {'entry': JOB}, ('pi', 'session', 'done'): {'job': JOB, 'note_file': FREE},
    ('pi', 'session', 'send'): {'to': HANDLE, 'text_file': FREE}, ('pi', 'session', 'lease'): {'provider': HANDLE},
    ('pi', 'session', 'billing'): {'provider': lambda value: PROVIDER.fullmatch(value) is not None},
    ('gpu', 'take'): {'kind': CHOICE, 'job': JOB}, ('gpu', 'release'): {'job': JOB},
    ('gpu', 'free'): {'job': JOB, 'project': FREE}, ('gpu', 'need'): {'job': JOB, 'kind': CHOICE},
    ('privacy', 'on'): {'name': FREE}, ('privacy', 'scan'): {'since': FREE}, ('privacy', 'history'): {'out': FREE},
    ('privacy', 'share'): {'name': FREE}, ('privacy', 'mark'): {'target': FREE, 'level': CHOICE},
    ('privacy', 'unmark'): {'target': FREE}, ('privacy', 'confirm'): {'paths': FREE},
    ('privacy', 'lower'): {'target': FREE, 'level': CHOICE},
    ('privacy', 'rules', 'set'): {'level': CHOICE, 'trust': CHOICE},
    ('trust', 'set'): {'destination': HANDLE, 'level': CHOICE}, ('trust', 'remove'): {'destination': DESTINATION},
    ('job',): {'words': FREE, 'stage': STAGE, 'title': FREE, 'merge': JOB, 'why': FREE, 'event_file': FREE,
               'agent_seen': FREE, 'project': HANDLE, 'phase': PHASE, 'after': JOBS, 'owner': HANDLE, 'because': CHOICE,
               'handed_to': JOB},
    ('notes',): {'for_session': HANDLE}, ('note',): {'handle': _shape(r'n[0-9]{1,9}')},
    ('relabel',): {'handle': _shape(r'[jn][0-9]{1,9}'), 'into': _shape(r'[jJ]?[0-9]{1,9}')},
    ('triage',): {'words': FREE, 'why': FREE}, ('close-ask',): _SESSION, ('seen',): _SESSION,
    ('batch',): {'plan': FREE, 'task': HANDLE, 'range': HANDLE, 'repo': FREE, 'from_task': HANDLE},
    ('land',): {'plan': FREE, 'item': HANDLE, 'pairs': FREE, 'given_up': HANDLE, 'branch': FREE, 'commit': SHA,
                'ok': _shape(r'd[0-9]{1,9}'), 'tests': CHOICE,
                'allow': _shape(r'j[0-9]{1,9}(-[a-z0-9-]{1,32})?|worktree-agent-[a-z0-9]{1,32}|[0-9a-f]{40,64}')},
    ('push-main',): {'protected_ok': _shape(r'd[0-9]{1,9}'), 'unproven_tests': _shape(r'd[0-9]{1,9}'),  # decided ids
                     'good_now': _shape(r'd[0-9]{1,9}'), 'check_good': _shape(r'[0-9a-f]{40}')},
    ('push-rights',): {'role': HANDLE, 'grant': HANDLE, 'revoke': _shape(r'g[0-9]{1,9}'),  # j719: grant = to + sha
                       'protected_ok': _shape(r'd[0-9]{1,9}'), 'unproven_tests': _shape(r'd[0-9]{1,9}')},
    ('project',): {'words': FREE, 'name': FREE, 'due': STAMP, 'why': FREE, 'start': STAMP, 'lead': HANDLE,
                   'docs': FREE, 'note': FREE, 'rank': NUMBER},
    ('jobs',): {'since': STAMP}, ('gates',): {'patterns': FREE},
    ('ask',): {'run': FREE, 'done': ASK_ID, 'ran': FREE, 'why': FREE, 'for_session': HANDLE, 'detail': FREE,
               'at_pc': ASK_ID, 'answer': ASK_ID, 'decide': ASK_ID, 'decision': ASK_ID, 'job': JOB, 'text': FREE},
    ('asked',): {'question': FREE}, ('remote',): {'action': CHOICE, 'typed_at': STAMP}, ('state',): _SESSION,
    ('open',): {'name': FREE, 'brief_file': FREE, 'model': HANDLE, 'harness': CHOICE}, ('launch',): _SESSION,
    ('reach',): {'to': FREE},
    ('merge',): {'sources': HANDLE, 'name': FREE, 'note': FREE, 'space': FREE, 'plan': HANDLE},
    ('adopt',): _SESSION, ('forget',): _SESSION, ('recover-prompt',): _SESSION,
    ('resume',): {'target': HANDLE, 'shell': CHOICE},
    ('space', 'add'): {'name': FREE, 'purpose': FREE, 'members': HANDLE, 'folders': FREE},
    ('space', 'change'): {'name': FREE, 'rename': FREE, 'purpose': FREE, 'members': HANDLE, 'folders': FREE},
    ('space', 'move'): {'session': HANDLE, 'target': FREE}, ('space', 'remove'): {'name': FREE},
    ('raise',): {'title': FREE, 'text_file': FREE}, ('raised',): {'post': FREE, 'done': FREE, 'why': FREE},
    ('worktrees',): {'names': FREE, 'into': FREE, 'remove': FREE},
    ('fanout', 'split'): {'list_file': FREE, 'folder': FREE}, ('fanout', 'check'): {'folder': FREE},
    ('catch-up',): {'handle': JOB, 'why': FREE},
    ('rename-project',): {'old': FREE, 'new': FREE},
    ('rename-names',): {'from_prefix': FREE, 'to_prefix': FREE, 'projects_folder': FREE, 'project': FREE},
    ('tokens',): {'project': FREE}, ('export',): {'project': FREE, 'since': STAMP}, ('snapshot',): {'folder': FREE},
    ('calls',): {'day': STAMP, 'by': CHOICE},
    ('role', 'show'): {'role': HANDLE},
    ('role', 'join'): {'role': HANDLE, 'label': FREE, 'harness': CHOICE, 'chat': HANDLE},
    ('role', 'claim'): {'role': HANDLE, 'because': FREE, 'to': HANDLE, 'mine': JOBS, 'pressed': HANDLE},
    ('role', 'release'): {'role': HANDLE, 'to': HANDLE, 'text': FREE, 'text_file': FREE,
                          'mine': JOBS, 'confirm': _shape(r'[0-9a-f]{8}')},
    ('role', 'work'): {'job': JOB, 'new': FREE, 'stage': CHOICE, 'note': FREE},
    ('role', 'fence'): {'role': HANDLE, 'state': CHOICE},
    ('role', 'backup'): {'pick': HANDLE, 'pressed': HANDLE, 'look': CHOICE},
    ('role', 'leave'): {'role': HANDLE, 'member': HANDLE}, ('role', 'check'): {'power': HANDLE, 'project': FREE},
    ('msg', 'join'): {'label': FREE}, ('msg', 'admit'): {'code': _admit_code}, ('msg', 'revoke'): {'member': _member_id},
    ('msg', 'trust'): {'state': CHOICE},
}

# Every other path with free text is 'broadcast' (board text or a Claude reader). 'named': the target resolves only in
# delivery; the gate counts it below every rule (S6 resolves it: queue's R12 raise starts there, F10, Q5).
RECIPIENTS: dict[tuple[str, ...], Kind] = {
    ('queue',): 'named', ('send',): 'named', ('backlog', 'done'): 'named', ('reach',): 'named',
    ('pi', 'session', 'send'): 'named', ('pi', 'session', 'done'): 'named', ('ag', 'done'): 'named',
    ('pi', 'run'): 'pi-run'}
# Arguments judged where delivery resolves its target (N3): judge_named in file_sent and done; judge_brief in _refusals
AT_DELIVERY: dict[tuple[str, ...], frozenset[str]] = {
    ('pi', 'session', 'send'): frozenset({'text_file'}), ('pi', 'session', 'done'): frozenset({'note_file'}),
    ('ag', 'done'): frozenset({'note_file'}), ('pi', 'run'): frozenset({'brief'})}
EXTERNAL_SEND = frozenset({'text', 'text_file'})  # `send --external N`: kind 'external', judged in file_sent

# msg send/inbox/read/done/sent (Task 4a, S2 D4): ids, recipients and kinds by validator; the text judged at delivery
# (judge_named in sessions_msg_send.run_send once `--to` resolves). SUBVERBS[('msg',)]: Task 3's `msg` parser.
MESSAGE_ID = _shape(r'[mM]?[0-9]{1,9}')
TEXT_ARGUMENTS.update({
    ('msg', 'send'): {'to': HANDLE, 'kind': CHOICE, 'reply_to': MESSAGE_ID, 'text': FREE, 'text_file': FREE},
    ('msg', 'inbox'): {'after': MESSAGE_ID}, ('msg', 'read'): {'message_id': MESSAGE_ID},
    ('msg', 'done'): {'message_ids': MESSAGE_ID}})
RECIPIENTS[('msg', 'send')] = 'named'
AT_DELIVERY[('msg', 'send')] = frozenset({'text', 'text_file'})


def verb_path(args: argparse.Namespace) -> tuple[str, ...]:
    path: tuple[str, ...] = ()
    while path in SUBVERBS and isinstance(word := getattr(args, SUBVERBS[path], None), str):
        path += (word,)
    return path


def caller_sender(env: Mapping[str, str], pi: PiContext, markers: Callable[[], Collection[str]]) -> check.Sender:
    """R20, R22, I5, N1: a Pi caller's row level; an Antigravity caller's machine-wide max over `ag-` records
    (`restricted` without a plain id); else the Claude session, no level (R17). `markers`: _dispatch's cached walk."""
    if pi.kind == 'caller':
        row = core.row_id(pi.session_id or '', core.PI_PREFIX)
        return check.Sender(PI, row, reader.read_level(row))
    if pi.kind == 'refused':
        return check.Sender(PI, None, 'restricted')  # no id to read; its verbs carry no text
    from sessions_directory import antigravity_caller  # here, not at the top (F5)
    if antigravity_caller(env, markers):
        conversation = env.get(AG_ID_ENV)
        if conversation is None or not _AG_ID.fullmatch(conversation):
            return check.Sender(AG, None, 'restricted')
        return check.Sender(AG, core.row_id(conversation, core.AG_PREFIX), reader.max_level_with_prefix(core.AG_PREFIX))
    return check.Sender(CLAUDE, None, None)


# j571 (j461 S-M1): verbs whose standard input reaches a reader (the board) -> the flag that turns the read on (None:
# always). Counted as free text named STDIN; `--text-file -` stays its argument's (text_file). The exact Stop-hook
# form `background --hook` runs before this gate: sessions_background.claude_code_caller (S-I1); S6 judges it for a
# leveled Claude session. test_every_stdin_read_classified.
STDIN_TEXT: dict[tuple[str, ...], str | None] = {('background',): None}
# R-M1: hooks reading Claude Code's input only to guard a step, never delivering it: refusing them would switch the
# guard off (`_hook_main` swallows a refusal).
HOOK_STDIN = frozenset({('remote',), ('after-clear',), ('permission',), ('fable',)})
STDIN = 'standard input'
# j571 (j461 S-M2): argparse `type=` converters giving numbers (or None, a job list): their values carry no text.
# Any other converter's argument is walked by test_every_text_argument_classified, and its value judged as text.
NUMBER_TYPES = frozenset({'int', 'float', 'into_job', 'replaces_list', '_usd_or_none', '_count_or_none'})


def _texts(value: Any) -> list[str]:
    """A value's text: every item that is not a number, a flag or None, as str (a Path from a converter too)."""
    items = value if isinstance(value, list) else [value]
    return [str(each) for each in items if not (each is None or isinstance(each, (bool, int, float)))]


def free_arguments(args: argparse.Namespace, path: tuple[str, ...]) -> list[str]:
    """The arguments holding free text: a FREE one given, a validator's that fails, or a text the table lacks; and
    standard input for a STDIN_TEXT verb that reads it."""
    table = TEXT_ARGUMENTS.get(path, {})
    skipped = {'command', *SUBVERBS.values()} - set(table)
    found = []
    for name, value in vars(args).items():
        values = _texts(value)
        rule = table.get(name, FREE if name not in skipped else None)
        if values and rule is not None and (rule == FREE or not all(rule(each) for each in values)):
            found.append(name)
    if path in STDIN_TEXT and ((flag := STDIN_TEXT[path]) is None or getattr(args, flag, False)):
        found.append(STDIN)
    return found


def sender_gate(args: argparse.Namespace, env: Mapping[str, str], now: datetime, pi: PiContext,
                markers: Callable[[], Collection[str]]) -> None:
    """R20: sets check.SENDER once per process (one set already, a test's, stands) and refuses a leveled sender's
    free text to a broadcast or an unresolved named reader; delivery judges the rest. `send --external N`: max(caller,
    `external:N`), harness `external` for a Claude caller (I4)."""
    sender = check.SENDER if check.SENDER is not None else caller_sender(env, pi, markers)
    path = verb_path(args)
    external = getattr(args, 'external', None) if path == ('send',) else None
    if isinstance(external, str):
        level = reader.higher(sender.level, reader.read_level(high_water.EXTERNAL + external))
        harness = sender.harness if sender.harness in check.SENDER_HARNESSES else high_water.EXTERNAL_HARNESS
        sender = check.Sender(harness, sender.row_id, level)
    check.SENDER = sender
    if sender.level is None:
        return
    delivered = EXTERNAL_SEND if isinstance(external, str) else AT_DELIVERY.get(path, frozenset())
    if not [name for name in free_arguments(args, path) if name not in delivered]:
        return
    if RECIPIENTS.get(path) == 'named':
        check.check_free_text(sender.level, _unresolved, check.process_store)
        return
    check.check_free_text(sender.level, lambda store: _broadcast(env, store), check.process_store)


def _unresolved(store: StoreView) -> list[check.Recipient]:
    return [check.recipient_for_session(None, store)]


def _broadcast(env: Mapping[str, str], store: StoreView) -> list[check.Recipient]:
    """Spec D3 broadcast readers: no project rows in S1 (CLAUDE_EVERY, always listed, settles it); S6 adds the
    project's rows, the sender's own left out (a reader of its own text learns nothing)."""
    from sessions_accounts import accounts_path, load  # here, not at the top (F5)
    return check.broadcast_recipients((), load(accounts_path(env)), store)


def store_ready() -> None:
    """Q7: the store view opened before a write transaction, when the sender has a level (cached per process)."""
    if check.SENDER is not None and check.SENDER.level is not None:
        check.process_store()


def judge_named(row_id: str | None, now: datetime, text: str) -> str:
    """N3: delivery's named check on the row it resolved (None -> below every rule), then the R12 raise of that row;
    returns the job title (title_for: code-made when the sender has a level, I3). No level: nothing opened."""
    sender = check.SENDER
    if sender is not None and sender.level is not None:
        check.check_free_text(sender.level, lambda store: [check.recipient_for_session(row_id, store)],
                              check.process_store)
        high_water.raise_to(row_id or '', sender.level, f'sent:{sender.harness}', now)
    return check.title_for(text)


def sender_line(title: str | None) -> str | None:
    """N2, Q1: a stored sender title (is_sender_title) shown in place of its job's body; None for any other job."""
    return title if title and check.is_sender_title(title) else None


def judge_brief(entry: Any, local: Any) -> None:
    """R16: `pi run --brief` from a leveled sender only to a destination trusted at the level's rule: the store's
    trust for the resolved fields; no trusted store -> an entry passing PRIV S4 counts `machine` (P15); else `open`."""
    sender = check.SENDER
    if sender is None or sender.level is None:
        return
    check.check_free_text(sender.level, lambda store: [check.Recipient(entry.name, _brief_trust(entry, local, store))],
                          check.process_store)


def _brief_trust(entry: Any, local: Any, store: StoreView) -> Trust:
    import sessions_pi_private as private  # here, not at the top: it sits above this part (F5)
    billing = getattr(entry, 'billing', None)
    if not valid_billing(billing):
        return 'open'
    provider, model_id = entry.provider, entry.model.split('/', 1)[-1]
    try:
        if store.trusted:
            fields, _ = private.resolve_entry(entry.name, provider, model_id, private._pi_models(provider), local,
                                               billing=billing)
            return store.trust_for_fields(fields)
        if billing == 'key' and store.reason in ('absent', 'untrusted'):
            private._local_only(entry.name, provider, model_id, local)
            return 'machine'
    except Refusal:
        pass
    return 'open'
