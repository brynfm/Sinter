"""The side bar's requests while a chat outside Claude coordinates: applied by a beat, with the bounds that `requests` has
(sessions_usage). Whoever can write the folder can lay one, so the log says that a file did it. Part of sessions.py."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import sessions_role_store as roles
import sessions_store as store
from sessions_accounts import accounts_path, load as load_accounts
from sessions_base import _stamp
from sessions_beat import Beat, in_the_seat
from sessions_coordination import Budget, Day
from sessions_directory import unnamed_caller
from sessions_files import _claim, _reading, _unlink_once_saved, _writing
from sessions_other_usage import _load_tools, tools_path
from sessions_usage import answer_requests, Answered, waiting_requests

REPLIES = 'beatRequests'  # the store's setting: the last replies for the page, and the files that got one and may still be there
KEPT = 20  # as the mod's REQUESTS_KEPT
AT_MOST = 50  # files a beat; the rest wait for the next one
APPLIED, BY_A_FILE = 'request applied', 'a request file'  # role_log's action, and who asked


def _kept(conn: store.Connection) -> dict:
    kept = store.get_setting(conn, REPLIES)
    return kept if isinstance(kept, dict) else {}


def _unanswered(conn: store.Connection, project: Path) -> tuple[list[Path], list[Path]]:
    """The files that wait, and those answered before that are still there: one may be a folder, or held open."""
    answered, found = set(_kept(conn).get('answered') or ()), waiting_requests(project)
    return [path for path in found if path.name not in answered], [path for path in found if path.name in answered]


def answered_names(project: Path) -> set[str]:
    """The files a beat applied and could not delete."""
    with _reading(project) as conn:
        return set(_kept(conn).get('answered') or ()) if conn is not None else set()


def is_waiting(conn: store.Connection, project: Path) -> bool:
    return bool(_unanswered(conn, project)[0])


def replies(conn: store.Connection) -> list[dict]:
    """For the page, as the mod keeps its own."""
    found = _kept(conn).get('replies')
    return found if isinstance(found, list) else []


def _values(env: Mapping[str, str], body: dict, day: Day | None, ledger: Budget) -> dict[str, object]:
    """What a request is about, as it stands. An account's or a tool's name is left out: a log of numbers needs none."""
    found: dict[str, object] = {}
    if day is not None:
        of_day = {'atOnce': day.at_once, 'total': day.total, 'mode': 'auto' if day.auto else 'normal', 'pace': day.pace}
        found = {name: value for name, value in of_day.items() if name in body}
    if 'weekDays' in body:
        found['weekDays'] = ledger.week_days
    account, tool = body.get('account'), body.get('tool')
    if isinstance(account, dict):
        found = {}
        for each in load_accounts(accounts_path(env)).accounts:
            if each.anchor == account.get('anchor'):
                found = {'state': 'retired' if each.retired else each.state, 'plan': each.plan, 'size': each.size}
    elif isinstance(tool, dict):
        found = {'plan': (_load_tools(tools_path(env)).get(str(tool.get('tool'))) or {}).get('plan')}
    return found


def _kind(answer: Answered) -> str:
    body = answer.body or {}
    for name, word in (('account', 'action'), ('tool', 'tool')):
        if isinstance(body.get(name), dict):
            return f'{name} {body[name].get(word)}'
    return 'keep level' if 'levelKeep' in body else ', '.join(answer.after or ())


def apply(beat: Beat) -> bool:
    """The requests that wait, once each: the reply and the file's name are saved with what they changed, so a process that ends
    before it deletes a file has not left one to apply again."""
    with _reading(beat.project) as conn:
        if conn is None or in_the_seat(beat, conn) is None:
            return False
        waiting, left = _unanswered(conn, beat.project)
    for path in left:  # its reply is saved: all that is missing is the delete
        _unlink_once_saved(path)
    if not waiting:
        return False
    _claim(beat.project)
    with _writing(beat.project) as conn:
        seated = in_the_seat(beat, conn)
        if seated is None:
            return False
        waiting, left = _unanswered(conn, beat.project)
        answered = answer_requests(unnamed_caller(beat.root, beat.project), seated.record, beat.env, beat.now, waiting[:AT_MOST],
                                   lambda body, day, ledger: _values(beat.env, body, day, ledger), waits_once=True)
        for answer in answered:
            if answer.reply['ok']:
                roles.log(conn, _stamp(beat.now), roles.COORDINATOR, seated.seat.revision, beat.member, APPLIED,
                          {'by': BY_A_FILE, 'for': seated.seat.member, 'kind': _kind(answer), 'old': answer.before, 'new': answer.after})
        said = [{**answer.reply, 'at': _stamp(beat.now + beat.elapsed())} for answer in answered]
        store.set_setting(conn, REPLIES, {'replies': [*replies(conn), *said][-KEPT:],
                                          'answered': [*(path.name for path in left), *(answer.path.name for answer in answered)]})
        for answer in answered:
            _unlink_once_saved(answer.path)
    return bool(answered)
