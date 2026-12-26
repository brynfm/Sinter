"""Ask records in a session's payload: put, scope check, unstick, lines. Part of sessions.py, one module per area
(j207); split from sessions_handover (j414)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from sessions_base import _clock, Refusal, _stamp, _unstuck
from sessions_files import last_ask_id, SessionFile
from sessions_ask_items import answer_verb, Ask, ASK_NAME, ASK_WORD, _folded, OWN


def _ask_ids(asks: Iterable[Ask]) -> str:
    return ', '.join(f'a{item.id}' for item in asks)


def _check_ask_scope(item: Ask, detail: str, blocks: int | None = None) -> None:
    """A reply may already be on its way. Omitted options and job keep their original values."""
    if (detail and detail != item.detail) or (blocks is not None and blocks != item.blocks):
        if item.answer:
            raise Refusal(f'The unread answer belongs to the original a{item.id}. Nothing changed. '
                          'Use a distinct --why for new options or a different job.')
        if not item.run:
            raise Refusal(f'a{item.id} already asks this question. Nothing changed. '
                          'Use a distinct --why for new options or a different job.')


def _put_ask(payload: dict, mine: SessionFile | None, why: str, now: datetime, run: str = '',
             turn: bool = False, detail: str = '', at_pc: bool = False, blocks: int | None = None, *,
             project: Path, dialog: bool = False, later: bool = False) -> int:
    """An ask added to a payload (j441): its id, or that of an open ask already holding this question and command
    (a question keeps its options and scope). No cap (j385). `blocks`: the job it holds (--job); never on a
    turn's ask. A new id passes
    every id `project` holds or held (d111), read on the command's write transaction: race-free only inside
    sessions.main (its claim). `dialog`: a turn's ask whose question dialog is open (j152); marks a same one too."""
    asks = payload['asks']
    tie = {'blocks': blocks} if blocks is not None and not turn else {}
    same = next((item for item in asks if item['why'] == why and item['run'] == run), None)
    if same is None and not run and mine is not None and (detail or blocks is not None):
        # Folding catches a conflicting rewording. Only an exact match can reuse an own ask.
        folded = _folded(why)
        for question in mine.asks:
            if not question.run and _folded(question.why) == folded:
                _check_ask_scope(question, detail, blocks)
    if same is not None:
        if mine is not None and (detail or blocks is not None):
            # The payload has no answers. Check the original before changing even the urgency.
            _check_ask_scope(next(item for item in mine.asks if item.id == same['id']), detail, blocks)
        same.update({**({'detail': detail} if detail else {}), **({'atPc': True} if at_pc else {}),
                     **(tie if not same.get('turn') else {}),
                     **({'dialog': True} if dialog and same.get('turn') else {})})
        if not same.get('turn'):  # j171 D1: asked again, it takes the new marking; a turn's ask always blocks
            same.pop('later', None)
            same.update({'later': True} if later else {})
        return same['id']
    number = 1 + max([payload.get('askLast') or 0, *(item['id'] for item in asks), last_ask_id(project)])
    job = mine.current_job if mine is not None else None
    asks.append({'id': number, 'run': run, 'why': why, 'at': _stamp(now), **({'job': job} if job is not None else {}),
                 **({'turn': True} if turn else {}), **({'dialog': True} if dialog and turn else {}),
                 **({'detail': detail} if detail else {}),
                 **({'atPc': True} if at_pc else {}), **tie, **({'later': True} if later and not turn else {}),
                 'origin': OWN})  # a new one only: one the coordinator filed stays its own when asked again
    payload['askLast'] = number
    return number


def _names_ask(line: str, ids: Iterable[int]) -> bool:
    """`a3` as a word of its own, for one of these asks: `draft awaits the user (ask a3)`."""
    return bool(set(map(int, ASK_WORD.findall(line))) & set(ids))


def _unstick_answered(payload: dict, answered: Iterable[str], ids: Iterable[int] = ()) -> None:
    """The stuck line cleared when it is one of these questions, or names one of these asks as `(ask a3)` (strict,
    ASK_NAME: a bare `a3` in "paper a3 is late" is text, j147), on the user: answered, it waits on no one."""
    status = payload.get('status')
    if status and status.get('stuckOn') == 'user' and (status.get('stuck') in set(answered)
                                                        or set(map(int, ASK_NAME.findall(status.get('stuck') or ''))) & set(ids)):
        payload['status'] = _unstuck(status)


def _ask_line(item: Ask) -> str:
    return (f'a{item.id} ({_clock(item.at)}) {item.why}' + (f': {item.run}' if item.run else '')
            + (' (when you can)' if item.later else '') + (f' (answered: sessions.py {answer_verb(item)})' if item.answer else ''))
