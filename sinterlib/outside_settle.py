"""`sinter.py packs --settle FOLDER [--record]`: what the readers and security said of a batch, as one verdict per source.

A reader's answer closes no flag; security's ruling closes only the ones it names by their whole id. Whatever is not
answered, or does not fit the batch exactly, holds. `--record` is the only writer of a verdict in sources.json;
a large source a reader answered for has had its turn, recorded or not.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sinterlib.config import Refusal
from sinterlib.outside_batch import NOT_HERE
from sinterlib.outside_folder import Folder, Source, printed
from sinterlib.outside_names import shown
from sinterlib.outside_scan import FLAG_RULES, Flag, in_order, kind_of, reader_flag
from sinterlib.outside_sources import Row, load, pin, save
from sinterlib.packs import SOURCES

READER_VERDICTS = ('pass', 'limits', 'security', 'stop')
HELD = 'held'
MOVES = True  # False: packages are read, settled and recorded, and none is moved
MOVES_OFF = 'moves are off: report only'


@dataclass(frozen=True)
class _Ruling:
    passed: tuple[str, ...] = ()
    limits: dict[str, str] = field(default_factory=dict)  # id -> note
    stopped: tuple[str, ...] = ()


@dataclass(frozen=True)
class Settled:
    verdict: str  # pass | limits | stop | held
    open: list[Flag]
    limits: list[dict]  # rule, path, line
    missing: tuple[str, ...]  # packets without an answer


# What the answers may hold

def _exactly(value: Any, names: tuple[str, ...], what: str) -> dict:
    if not isinstance(value, dict) or value.keys() != set(names):
        raise Refusal(f'{what}: not an object of exactly {", ".join(names)}')
    return value


def _list(value: Any, what: str) -> list:
    if not isinstance(value, list):
        raise Refusal(f'{what}: not a list')
    return value


def _place(source: Source, value: dict, what: str) -> tuple[str, int]:
    path, line = value['path'], value['line']
    if not isinstance(path, str) or path not in source.result.changed:
        raise Refusal(f'{what}: a path that did not change')
    if type(line) is not int or line < 0:
        raise Refusal(f'{what}: a line that is no number')
    return path, line


def _read_reply(source: Source, packet: str, value: Any) -> tuple[str, list[dict], list[Flag]]:
    what = f'the reply to {packet}'
    value = _exactly(value, ('name', 'verdict', 'limits', 'security'), what)
    if value['name'] != source.result.name:
        raise Refusal(f'{what}: names another source')
    verdict = value['verdict']
    if verdict not in READER_VERDICTS:
        raise Refusal(f'{what}: verdict: none of {", ".join(READER_VERDICTS)}')
    limits, flags = [], []
    for entry in _list(value['limits'], f'{what}: limits'):
        path, line = _place(source, _exactly(entry, ('rule', 'path', 'line'), f'{what}: limits'), f'{what}: limits')
        if not isinstance(entry['rule'], str) or entry['rule'] not in FLAG_RULES:
            raise Refusal(f'{what}: limits: no such rule')
        limits.append({'rule': entry['rule'], 'path': path, 'line': line})
    for entry in _list(value['security'], f'{what}: security'):
        flags.append(reader_flag(*_place(source, _exactly(entry, ('path', 'line'), f'{what}: security'), f'{what}: security')))
    if verdict == 'security' and not flags or verdict == 'limits' and not limits:
        raise Refusal(f'{what}: says {verdict} and names no place')
    return verdict, limits, flags


def _read_ruling(source: Source, value: Any, known: dict[str, Flag]) -> _Ruling:
    what = "security's ruling"
    value = _exactly(value, ('name', 'new', 'passed', 'limits', 'stopped', 'our_lines'), what)
    if (value['name'], value['new']) != (source.result.name, source.result.new):
        raise Refusal(f'{what}: for another source or version')
    noted = [_exactly(entry, ('id', 'note'), f'{what}: limits') for entry in _list(value['limits'], f'{what}: limits')]
    if any(not isinstance(entry['note'], str) or not entry['note'].strip() for entry in noted):
        raise Refusal(f'{what}: limits: one without a note')
    lists = [_list(value['passed'], f'{what}: passed'), [entry['id'] for entry in noted], _list(value['stopped'], f'{what}: stopped')]
    named = [name for ids in lists for name in ids]
    if any(not isinstance(name, str) or name not in known for name in named):
        raise Refusal(f'{what}: an id that is no whole id of an open flag')
    for entry in _list(value['our_lines'], f'{what}: our_lines'):  # outside_moved.py reads them
        entry = _exactly(entry, ('path', 'line'), f'{what}: our_lines')
        if not isinstance(entry['path'], str) or type(entry['line']) is not int or entry['line'] < 1:
            raise Refusal(f'{what}: our_lines: not a path and a line')
    if len(set(named)) != len(named):
        raise Refusal(f'{what}: one id twice')
    return _Ruling(tuple(lists[0]), {entry['id']: entry['note'] for entry in noted}, tuple(lists[2]))


# The verdict

def settle(source: Source, replies: dict[str, Any], ruling: Any | None) -> Settled:
    """`replies`: packet -> parsed answer; `ruling` None = none yet. Refusal: an answer that does not fit counts for nothing,
    nor do the others."""
    flags, verdicts, limits = {flag.id: flag for flag in source.flags}, [], []
    for packet, value in replies.items():
        verdict, named, sent = _read_reply(source, packet, value)
        verdicts.append(verdict)
        limits += named
        flags.update((flag.id, flag) for flag in sent)
    ruled = _Ruling() if ruling is None else _read_ruling(source, ruling, flags)
    limits += [{'rule': flags[name].rule, 'path': flags[name].path, 'line': flags[name].line} for name in ruled.limits]
    closed = {*ruled.passed, *ruled.limits}
    for name in closed:
        if flags[name].rule == 'unreadable' and not kind_of(flags[name].path).asset:  # where it comes from is the author's word
            raise Refusal(f"security's ruling: {name}: {printed(flags[name].path)} is no image or font and nobody can read it whole: it holds")
    still = in_order(flag for flag in flags.values() if flag.id not in closed)
    missing = tuple(packet for packet in source.result.packets if packet not in replies)
    verdict = 'stop' if 'stop' in verdicts or ruled.stopped else HELD if missing or still else \
        'limits' if limits or 'limits' in verdicts else 'pass'
    return Settled(verdict, still, limits, missing)


# What is printed: our own words, paths and numbers, nothing upstream wrote

def _held(settled: Settled) -> str:
    unread = len({flag.path for flag in settled.open if flag.rule == 'unread'})
    others = sum(flag.rule != 'unread' for flag in settled.open)
    said = [f'{unread} files not read'] * bool(unread) + [f'{others} flags open'] * bool(others) + \
        [f'{len(settled.missing)} replies missing'] * bool(settled.missing)
    return ', '.join(said)


def lines(source: Source, settled: Settled) -> list[str]:
    result, verdict = source.result, settled.verdict
    found = [f'{result.name}: {printed(result.old)} -> {printed(result.new)}: {verdict}{f": {_held(settled)}" if verdict == HELD else ""}']
    found += [f'  limits: {limit["rule"]} {printed(limit["path"])}:{limit["line"]}' for limit in settled.limits]
    found += [f'  no reply to {packet}' for packet in settled.missing]
    for flag in settled.open:
        file = source.files.get(flag.path)
        where = f'{printed(flag.path)}:{flag.line}' if flag.path else 'the source itself'
        found.append(f'  open {flag.id} {flag.rule} {where}' + (f' files/{file.number}.txt' if file else ''))
    return found


# What is kept

def learned(row: Row, source: Source, settled: Settled, day: str) -> dict:
    """The row's new fields: the verdict, and by path and hash what security read."""
    read = {flag.path for flag in source.flags} - {flag.path for flag in settled.open}  # a line the reader named alone is no file read
    kept = {**row.files_seen, **{path: file.hash for path, file in source.files.items() if file.side == 'new' and path in read}}
    places = {old: row.places[old] for old in (source.result.old,) if old in row.places}  # the pin moves later, or never
    places |= {source.result.new: source.place} if source.place else {}
    return {'verdict': settled.verdict, 'verdict_version': source.result.new, 'verdict_date': day, 'files_seen': dict(sorted(kept.items())), 'places': places}


def _turns(batch: Folder, rows: dict[str, Row]) -> dict[str, dict]:
    """Any answer counts, a refused one too: a source nobody can settle must not keep the turn for ever."""
    return {name: {'last_turn': batch.day} for name, entry in batch.entries.items()
            if entry['state'] == 'large' and name in rows and rows[name].last_turn < batch.day and batch.has_reply(name)}


def _refuse_outdated(row: Row, source: Source, settled: Settled, collected: str, root: Path) -> None:
    """An older folder's verdict would take the place of a newer one; a stop of the very version recorded may always."""
    if shown(pin(row, root)) != source.result.old:
        raise Refusal('this batch started from another version than the one in use now')
    if collected < row.verdict_date and (settled.verdict, source.result.new) != ('stop', row.verdict_version):
        raise Refusal('a verdict was recorded after this batch was collected')


def run(sinter_dir: Path, folder: str, only: str | None, record: bool) -> int:
    """The command: 0 = every reply there, nothing open, no stop; else 1. 2 where there is no list of sources."""
    if not (sinter_dir / SOURCES).is_file():
        print(NOT_HERE)
        return 2
    batch, day = Folder(Path(folder)), datetime.now(timezone.utc).date().isoformat()
    if only and only not in batch.entries:
        raise Refusal(f'--only {only}: nothing to settle of that name in this batch')
    rows = {row.name: row for row in load(sinter_dir / SOURCES)[1]}
    if turns := _turns(batch, rows):
        save(sinter_dir / SOURCES, turns)
    done, verdicts = {}, []
    for name in [only] if only else batch.entries:
        try:
            source, ruling = batch.source(name), batch.ruling(name)
            settled = settle(source, batch.replies(name), ruling)
            print('\n'.join(lines(source, settled)))
            verdicts.append(settled.verdict)
            if name in rows:
                if record:
                    _refuse_outdated(rows[name], source, settled, batch.day, sinter_dir)
                done[name] = learned(rows[name], source, settled, day)
        except Refusal as refusal:
            print(f'{name}: refused, nothing of it counts: {refusal}')
            verdicts.append('refused')
    if not verdicts:
        print('Nothing to settle in this batch.')
    if record:
        if {HELD, 'refused'} & set(verdicts) or len(done) != len(verdicts):
            raise Refusal('--record: not every source is settled: nothing was recorded.')
        save(sinter_dir / SOURCES, done)
        print(f'Recorded: {", ".join(done) or "nothing"}.')
    if not MOVES:
        print(MOVES_OFF)
    return 0 if set(verdicts) <= {'pass', 'limits'} else 1
