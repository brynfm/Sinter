"""A session's next lines as jobs (spec 2026-10-15 "Stage 4"): which job each `status --next` line names. Pure:
rows come from sessions_store, writes go back through it. `jobs`: one session's open jobs, each with `id`, `title`,
`next_rank`, `current`."""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence

# A note, not a task: the whole line (D1: "None of the guns fire" is a task). The page's isTask is wider.
NOTE_LINE = re.compile(r'(nothing|none)(\s+(queued|else|next|yet|left|planned|more|for now|right now|to do|new|'
                       r'pending|further|at the moment))*(\s+(until|till)\s.+)?[.!]?', re.IGNORECASE)
HANDLE = re.compile(r'j([1-9][0-9]{0,8})(?=$|[ :,.;)])')  # a job named by its handle at a line's start


class NextRefused(ValueError):
    """A --next line the status command refuses; sessions.py says it as a Refusal."""


@dataclasses.dataclass(frozen=True)
class Listing:
    ids: tuple[int | None, ...]  # each kept line's job; None = a new job
    titles: tuple[str, ...]  # each kept line as written: a new job's title
    left_off: tuple[int, ...] = ()  # lines naming the current job
    skipped: tuple[str, ...] = ()  # what a lenient read left out, said


def folded(text: str) -> str:
    """A title as next lines compare it (R58): casefold, whitespace collapsed, trailing dots dropped."""
    return ' '.join(text.casefold().split()).rstrip('.').rstrip()


def handle_of(line: str) -> int | None:
    match = HANDLE.match(line.strip())
    return int(match.group(1)) if match is not None else None


def by_title(line: str, jobs: Sequence[Mapping]) -> int | None:
    """The job of the same title (folded), listed ones first, then the lowest id."""
    key = folded(line)
    named = sorted((job for job in jobs if key and folded(job['title'] or '') == key),
                   key=lambda job: (job['next_rank'] is None, job['id']))
    return named[0]['id'] if named else None


def job_named(line: str, jobs: Sequence[Mapping]) -> int | None:
    """The job a line names among `jobs`: its leading handle when that is one of them (a handle that is not never
    falls back to a title: D5), else by title."""
    number = handle_of(line)
    if number is not None:
        return number if any(job['id'] == number for job in jobs) else None
    return by_title(line, jobs)


def _set_aside(job: Mapping) -> bool:
    return 'set_aside' in job.keys() and job['set_aside'] is not None  # a plain mapping may lack the column


def resolve(lines: Sequence[str], jobs: Sequence[Mapping], closing: int | None = None,
            strict: bool = True) -> Listing:
    """Each line's job (R45-R47), against the jobs as the write will leave them (`closing`: the job --job-done
    closes, counted gone; the newest set-aside job then counted current, as the close promotes it). Strict (the status command): two equal lines, a handle naming no open job of the
    session's, two lines naming one job raise NextRefused. Lenient (upgrade, import): those are skipped, and a
    handle naming none is read as words. A line naming the current job is left off; a note is skipped."""
    open_jobs = [job for job in jobs if job['id'] != closing]
    current = next((job['id'] for job in open_jobs if job['current']), None)
    if closing is not None and current is None:  # store._promote's pick, same order (J12)
        current = max(((job['set_aside'], job['id']) for job in open_jobs if _set_aside(job)),
                      default=(None, None))[1]
    ids: list[int | None] = []
    titles: list[str] = []
    left_off: list[int] = []
    skipped: list[str] = []
    seen: set[str] = set()
    for line in lines:
        if NOTE_LINE.fullmatch(line.strip()):
            skipped.append(f'"{line}" is a note, not a task: left off')
            continue
        key = folded(line)
        if key in seen:
            if strict:
                raise NextRefused(f'--next "{line}" is there twice: one line, one task.')
            skipped.append(f'"{line}" is there twice: left off')
            continue
        seen.add(key)
        number = handle_of(line)
        if number is not None and not any(job['id'] == number for job in open_jobs):
            if strict:
                raise NextRefused(f'--next j{number}: not an open job of yours (sessions.py jobs lists them); '
                                  'name the task in words.')
            number = None
        if number is None:
            number = by_title(line, open_jobs)
        if number is not None and number == current:
            left_off.append(number)
            continue
        if number is not None and number in ids:
            if strict:
                raise NextRefused(f'--next names j{number} twice: one line, one task.')
            skipped.append(f'"{line}" names j{number} again: left off')
            continue
        ids.append(number)
        titles.append(line)
    return Listing(tuple(ids), tuple(titles), tuple(left_off), tuple(skipped))
