"""Labels, label warnings and duplicate checks for a message a session files for another (j478 task 4, spec P1, P2,
P3). Pure: callers pass the rows, nothing here reads a database or prints. Never changes a label; a pattern only
produces a warning line for the sender (spec R: called from the queue and backlog commands, never from stores)."""
from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Literal

# Release switch (plan Global Constraints): False -> an unlabelled message files as work plus `unlabelled_warning`,
# until the mod can parse the refusal.
REFUSE_UNLABELLED = True
NO_LABEL = ('Not filed: no label. Resend starting with Work:, Note: or Into j<N>: '
            '(or pass --work, --note, --into j<N>).')

# Original spec P1 patterns. Measured 2026-12-11, game project, 105 stale closes + 60 done jobs as control
# (in-sample, upper bounds): FYI words + report shape caught 18 of 27 R1 (information-only) closes, 1 real false hit in
# 60 done; add-on wording naming an open same-owner job caught 4 R2 + 3 R1, 1 of 60. j481 out-of-sample: ~38% of
# non-work caught, 10% of real work misfiled: warnings only, never routing.
FYI_WORDS = re.compile(r'\bFYI\b|for your notes|no action|no reply needed|nothing to (do|build)|heads up|'
                       r'no work needed', re.I)
# `Tell from`, `<Word> Tell` case-sensitive (R7): the sound-event shape is capitalised; `please tell the team`, `tell
# from the logs` are requests
REPORT_SHAPE = re.compile(r'Done for |(?-i:Tell from )|(?-i:\b\w+ Tell\b)|\bj\d+ (done|built|landed)\b|landed [0-9a-f]{7,}'
                          r'|(?<!\S)(?!not )[\w.-]+ landed \([\w.:-]{1,64} j[1-9][0-9]*\):', re.I)
ADD_ON = re.compile(r'\b(add to|add-on to|addition to|joins|input (for|to)|for|with|follow-up to|ruling for) j(\d+)\b',
                    re.I)
# Title Jaccard: P2.3 next-list churn flags a rewrite's new line as a repeat of a dropped one; P2.4 flags a new work
# job against the receiver's open jobs (>= 0.4 keeps false hits ~3% but catches only 2/17: a hint).
CHURN_SIMILARITY = 0.6
REPEAT_SIMILARITY = 0.4

FOLLOW_UP = 'follow up: '  # the mod's hand-back prefix (mods/coordinator/hooks/send.ts FOLLOW_UP)
_FOLLOW_UP = re.compile(re.escape(FOLLOW_UP), re.I)
# ASCII only (final review F3): re.I alone folds U+0130/U+0131 to i and U+212A to k
_FIRST_WORD = re.compile(r'(?:(?P<work>work)|note|into j(?P<job>\d+)):\s*', re.I | re.A)
_BARE = re.compile(r'(?:(?:close|cancel|drop)\s+)?j(\d+)', re.I)
_WORDS = re.compile(r'\w+')


@dataclass(frozen=True)
class Label:
    kind: Literal['work', 'note', 'into']
    title: str  # the label word and colon cut
    job: int | None = None  # the job an `into` label names
    unlabelled: bool = field(default=False, compare=False)  # work only because REFUSE_UNLABELLED is off


class LabelRefused(Exception):
    """str() is the line to print; no_label marks the unlabelled refusal (the mod does not send those live)."""

    def __init__(self, line: str, no_label: bool = False) -> None:
        super().__init__(line)
        self.no_label = no_label


@dataclass(frozen=True)
class OwnJob:
    id: int
    title: str
    text: str
    origin_from: int | None


def bare_job_reference(title: str) -> int | None:
    found = _BARE.fullmatch(' '.join(title.split()))
    return int(found.group(1)) if found else None


def bare_reference_line(number: int) -> str:
    return (f'"j{number}" is a job id, not work. To close it: its owner runs sessions.py job j{number} drop --why '
            f'"<line>"; the coordinator: sessions.py job j{number} drop --for-owner --why "<line>".')


def _first_word(title: str) -> Label | None:
    """The label a title's first word gives (leading blanks stripped as comparable() strips them; a leading
    follow-up prefix skipped, kept in the title), else None. The kind by which group matched, never by case folding."""
    title = title.lstrip()
    prefix_match = _FOLLOW_UP.match(title)
    prefix = prefix_match.group(0) if prefix_match else ''
    rest = title[len(prefix):].lstrip()  # blanks after the prefix too, as comparable() (re-review B2)
    found = _FIRST_WORD.match(rest)
    if not found:
        return None
    cut = prefix + rest[found.end():]
    if found.group('job') is not None:
        return Label('into', cut, int(found.group('job')))
    return Label('work' if found.group('work') is not None else 'note', cut)


def _flag_name(kind: str, job: int | None) -> str:
    return f'--into j{job}' if kind == 'into' else f'--{kind}'


def _word_name(chosen: Label) -> str:
    return f'Into j{chosen.job}:' if chosen.kind == 'into' else f'{chosen.kind.capitalize()}:'


def label(title: str, *, work: bool = False, note: bool = False, into: int | None = None) -> Label:
    flags: list[tuple[Literal['work', 'note', 'into'], int | None]] = []
    if work:
        flags.append(('work', None))
    if note:
        flags.append(('note', None))
    if into is not None:
        flags.append(('into', into))
    if len(flags) > 1:
        names = ' and '.join(_flag_name(kind, number) for kind, number in flags)
        raise LabelRefused(f'Not filed: {names} given together. Pass one label.')
    word = _first_word(title)
    if flags:
        kind, number = flags[0]
        if word is None:
            return Label(kind, title, number)
        if (word.kind, word.job) != (kind, number):
            raise LabelRefused(f'Not filed: the flag {_flag_name(kind, number)} and the first word '
                               f'{_word_name(word)} disagree. Keep one.')
        return Label(kind, word.title, number)
    if word is not None:
        return word
    if REFUSE_UNLABELLED:
        raise LabelRefused(NO_LABEL, no_label=True)
    return Label('work', title, unlabelled=True)


def note_title(title: str) -> str:
    """End a filing confirmation once, without changing the stored title."""
    return title if title.endswith(('.', '!', '?', '…')) else title + '.'


def unlabelled_warning(filed: str) -> str:
    return (f'Filed as work {filed}; no label. Start the message with Work:, Note: or Into j<N>: '
            f'(or pass --work, --note, --into j<N>) next time.')


def only_work(chosen: Label, target_name: str, outside: bool, waiting: bool) -> None:
    """An outside row reads work only (inbox) and a sender waiting on the target awaits an answer as work."""
    if chosen.kind == 'work':
        return
    if outside:
        why = f'{target_name} is an outside session and reads work only (sessions.py inbox)'
    elif waiting:
        why = f'you are waiting on {target_name}, and its answer comes as work'
    else:
        return
    raise LabelRefused(f'Not filed: {why}. Resend as --work.')


def warnings(chosen: Label, filed: str, text: str, own_jobs: Sequence[OwnJob]) -> list[str]:
    """Spec P1 warning lines for a filed message (filed = `j<N>` or `n<id>`); never changes the label."""
    lines: list[str] = []
    checked = f'{chosen.title}\n{text}'
    if chosen.kind == 'work':
        reason = 'fyi' if FYI_WORDS.search(checked) else 'report' if REPORT_SHAPE.search(checked) else ''
        if reason:
            lines.append(f'Filed as work {filed}; it reads like a note ({reason}). '
                         f'If it is: sessions.py relabel {filed} --note.')
    if chosen.kind in ('work', 'note'):
        owned = {each.id for each in own_jobs}
        for found in ADD_ON.finditer(checked):
            number = int(found.group(3))
            if number in owned:
                lines.append(f'Filed as {chosen.kind} {filed}; it names j{number}: if it belongs there, '
                             f'sessions.py relabel {filed} --into j{number}.')
                break
    return lines


def similar(first: str, second: str) -> float:
    left = set(_WORDS.findall(first.lower()))
    right = set(_WORDS.findall(second.lower()))
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def looks_like(title: str, jobs: Sequence[OwnJob], at_least: float = REPEAT_SIMILARITY) -> OwnJob | None:
    """The most similar job at or above the threshold; ties go to the lowest id."""
    best: OwnJob | None = None
    best_score = 0.0
    for each in sorted(jobs, key=lambda candidate: candidate.id):
        score = similar(title, each.title)
        if score >= at_least and score > best_score:
            best, best_score = each, score
    return best


def _squeeze(text: str) -> str:
    return ' '.join(text.split())


def backlog_copy(title: str, text: str, jobs: Sequence[OwnJob],
                 senders: Collection[int]) -> tuple[Literal['title', 'text'], int] | None:
    """Spec P2.1: an open job from the same sender with the same title, else the same non-empty text."""
    mine = sorted((each for each in jobs if each.origin_from is not None and each.origin_from in senders),
                  key=lambda each: each.id)
    wanted_title, wanted_text = _squeeze(title), _squeeze(text)
    if wanted_title:
        for each in mine:
            if _squeeze(each.title) == wanted_title:
                return 'title', each.id
    if wanted_text:
        for each in mine:
            if _squeeze(each.text) == wanted_text:
                return 'text', each.id
    return None


def comparable(text: str) -> str:
    """The text without the first line's follow-up prefix and label word, whitespace collapsed (refused/resend match)."""
    rest = text.lstrip()
    prefix_match = _FOLLOW_UP.match(rest)
    if prefix_match:
        rest = rest[prefix_match.end():].lstrip()
    found = _FIRST_WORD.match(rest)
    return _squeeze(rest[found.end():] if found else rest)
