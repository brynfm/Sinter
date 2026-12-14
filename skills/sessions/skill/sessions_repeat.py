"""Duplicates (j478 task 6; spec P2.1, P2.4): a backlog copy from the same sender is caught exactly (nothing filed, or
a note on the existing job); a similar-titled new work job is filed and flagged a possible repeat (a `possible_repeat`
link row, new -> earlier), the sender told; the receiver clears the flag with `job jN --not-repeat`. Nothing merges,
closes or moves on a flag. Called by the commands only (spec R: never from store functions, outside filings or
imports). Every check runs before the first write (a Refusal commits what was written before it)."""
from __future__ import annotations

from collections.abc import Collection, Iterable
from pathlib import Path
from typing import TYPE_CHECKING

import sessions_notes_store as notes_store
import sessions_route as route
import sessions_store as store
from sessions_base import Refusal
from sessions_files import _writing
from sessions_route import OwnJob

if TYPE_CHECKING:
    from sessions_labels import Filing  # sessions_labels imports this module


# -- the possible-repeat flag -------------------------------------------------------------------------------------------

def flag_repeat(conn: store.Connection, new: int, owner_keys: Iterable[int], stamp: str,
                by: int | None, skip: Collection[int] = ()) -> str | None:
    """Job `new` just made, its title compared to the other open jobs of the receiver (`owner_keys`: its rows): the
    most similar one at REPEAT_SIMILARITY or more gets a `possible_repeat` row new -> earlier. The line for the sender,
    or None. Labelled work only: the caller skips notes and an R46 reuse. `skip`: jobs just folded under it."""
    made = store.job(conn, new)
    if made is None:
        return None
    earlier = [OwnJob(row['id'], row['title'] or '', row['text'] or '', row['origin_from'])
               for owner in set(owner_keys) for row in store.open_jobs(conn, owner)
               if row['id'] != new and row['id'] not in skip]
    found = route.looks_like(made['title'] or '', earlier)
    if found is None:
        return None
    notes_store.add_link(conn, new, found.id, 'possible_repeat', stamp, by)
    return f'j{new} may repeat j{found.id} "{found.title}".'


def flag_churn(conn: store.Connection, new: Iterable[int], dropped: Iterable[int], stamp: str,
               by: int | None) -> list[str]:
    """A `status --next` rewrite that dropped jobs and made new ones (spec P2.3): each new job whose title is
    similar (CHURN_SIMILARITY) to a dropped job's gets a `possible_repeat` row new -> the most similar dropped job.
    One line each, said to the session. Never reuses, retitles, reopens or merges: the dropped job stays closed."""
    earlier = [OwnJob(row['id'], row['title'] or '', '', None)
               for number in dropped if (row := store.job(conn, number)) is not None]
    said: list[str] = []
    for number in new:
        made = store.job(conn, number)
        found = route.looks_like(made['title'] or '', earlier, route.CHURN_SIMILARITY) if made is not None else None
        if found is None:
            continue
        notes_store.add_link(conn, number, found.id, 'possible_repeat', stamp, by)
        said.append(f'j{number} may repeat j{found.id} (dropped in this write): its history: sessions.py job '
                    f'j{found.id}; same work: sessions.py job j{found.id} reopen, then job j{number} --merge '
                    f'j{found.id}; else job j{number} --not-repeat.')
    return said


def clear_repeat(conn: store.Connection, job: int, stamp: str, by: int) -> list[int]:
    """`job jN --not-repeat`: a `not_repeat` row for each live pair of job `job` and a history row naming the earlier
    job; the earlier jobs. Owner only (`by` its row); no live flag: refused, nothing written."""
    found = store.job(conn, job)
    if found is None or found['owner'] != by:
        raise Refusal(f'j{job} is not a job of yours (sessions.py jobs lists yours).')
    earlier = notes_store.repeats_of(conn, job)
    if not earlier:
        raise Refusal(f'j{job} is not flagged as a possible repeat: nothing to clear.')
    for other in earlier:
        notes_store.add_link(conn, job, other, 'not_repeat', stamp, by)
        with store.classified(conn.path):  # a busy or read-only database: the store's error, as its neighbours'
            store._history(conn, job, found['stage'], stamp, 'session', f'not a repeat of j{other}')
    return earlier


def repeat_tags(flags: dict[int, list[int]], job: int) -> list[str]:
    """`may repeat j<N>` for a job line: the receiver's sight of the flag."""
    return [f'may repeat j{other}' for other in flags.get(job, [])]


# -- the backlog copy -----------------------------------------------------------------------------------------------

def file_copy(root: Path, filing: Filing, line: str, text: str, sender_ids: Collection[str], sender_name: str) -> bool:
    """`backlog add` work already held: an open job of this session from the same sender with the same title and the
    same or no text (nothing stored); the same title with other text, or other title and the same text (a note on that
    job, reason `copy of jN`: the text is never dropped, owner rule R9). True: the message is dealt with and its line
    printed (never the newest job id: no job was made); False: file it as new work."""
    with _writing(root) as conn:
        senders = {sender for each in sender_ids if (sender := store.key_of(conn, each)) is not None}
        if filing.sender is not None:
            senders.add(filing.sender)
        own = [OwnJob(row['id'], row['title'] or '', row['text'] or '', row['origin_from'])
               for row in store.open_jobs(conn, filing.target)]
        found = route.backlog_copy(line, text, own, senders)
        if found is None:
            return False
        way, number = found
        held = next(each.text for each in own if each.id == number)
        if way == 'title' and (not text.strip() or route.comparable(text) == route.comparable(held)):
            print(f'Already j{number} from {sender_name}: nothing new filed.')
            return True
        made = notes_store.add_note(conn, filing.target, line, text, f'copy of j{number}', 'handover', filing.stamp,
                                    origin_from=filing.sender, origin_name=sender_name, job=number)
    if way == 'title':
        print(f'Filed for {filing.target_name} as note n{made} on j{number}: {route.note_title(line)}')
    else:
        print(f'Same text as j{number} from {sender_name}: filed as note n{made} on j{number}, nothing new filed.')
    return True
