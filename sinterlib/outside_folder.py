"""A batch's folder read back: what collect wrote of each source, checked against itself, and the answers put beside it.

Answers: `<packet without .md>.reply.json`, a reader's; `<source>.security.json`, security's ruling.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, fields
from datetime import date
from pathlib import Path
from typing import Any

from sinterlib.config import Refusal
from sinterlib.outside_batch import Result
from sinterlib.outside_names import SHOWN_NAME, shown
from sinterlib.outside_scan import Flag, content_hash
from sinterlib.outside_sources import SAFE_NAME

REPLY, RULING = '.reply.json', '.security.json'
WHOLE_ID = re.compile(r'[0-9a-f]{32}')


@dataclass(frozen=True)
class File:
    number: str
    side: str  # new | old
    hash: str


@dataclass(frozen=True)
class Source:
    """One source of the batch; every path in the escaped form."""
    result: Result
    flags: tuple[Flag, ...]
    files: dict[str, File]
    place: str  # a plugin's repository and folder, else ''


def printed(text: str) -> str:
    """A name or path for our own output: plain ASCII on one line, cut."""
    text = text if text.isascii() and text.isprintable() else shown(text)
    return text if len(text) <= SHOWN_NAME else text[:SHOWN_NAME] + '[cut]'


def _once(pairs: list[tuple[str, Any]]) -> dict:
    if len(pairs) != len(dict(pairs)):
        raise ValueError('a name given twice')
    return dict(pairs)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes().decode('utf-8-sig'), object_pairs_hook=_once)
    except OSError as error:
        raise Refusal(f'{path.name}: cannot be read: {error.strerror}') from None
    except (ValueError, RecursionError):
        raise Refusal(f'{path.name}: not JSON with each name once') from None


class Folder:
    def __init__(self, folder: Path):
        self.folder = folder
        batch = read_json(folder / 'batch.json')
        try:
            self.entries = {entry['name']: entry for entry in batch['sources'] if entry['state'] in ('read', 'large')}
            self.files, self.day = batch['files'], date.fromisoformat(batch['date']).isoformat()
            packets = {packet for entry in self.entries.values() for packet in entry['packets']}
            whole = len({entry['name'] for entry in batch['sources']}) == len(batch['sources']) and \
                all(SAFE_NAME.fullmatch(name) and self._is_packet(name, packet) for name, entry in self.entries.items()
                    for packet in entry['packets']) and isinstance(self.files, dict)
        except (KeyError, TypeError, AttributeError, ValueError):
            whole = False
        if not whole:
            raise Refusal('batch.json: not what a batch of this version writes')
        known = {self._reply_name(packet) for packet in packets} | {f'{name}{RULING}' for name in self.entries}
        for path in sorted(folder.iterdir()):  # an answer under a wrong name would be taken for none
            if path.name.endswith((REPLY, RULING)) and path.name not in known:
                raise Refusal(f'{printed(path.name)}: belongs to no packet or source of this batch')

    @staticmethod
    def _is_packet(name: str, packet: str) -> bool:
        return re.fullmatch(rf'{re.escape(name)}(?:-[1-9]\d*)?\.md', packet) is not None

    @staticmethod
    def _reply_name(packet: str) -> str:
        return packet.removesuffix('.md') + REPLY

    def _replies(self, name: str) -> dict[str, Path]:
        places = {packet: self.folder / self._reply_name(packet) for packet in self.entries[name]['packets']}
        return {packet: place for packet, place in places.items() if place.exists()}

    def has_reply(self, name: str) -> bool:
        return bool(self._replies(name))

    def replies(self, name: str) -> dict[str, Any]:
        """Packet -> its reader's answer; a packet without one is left out."""
        return {packet: read_json(place) for packet, place in self._replies(name).items()}

    def ruling(self, name: str) -> Any | None:
        place = self.folder / f'{name}{RULING}'
        if not place.exists():
            return None
        found = read_json(place)
        if found is None:
            raise Refusal(f'{place.name}: empty')
        return found

    def source(self, name: str) -> Source:
        """Refusal where a flag, a file or a hash is missing or does not fit the rest."""
        entry = self.entries[name]
        try:
            result = Result(**{field.name: tuple(entry[field.name]) if isinstance(entry[field.name], list) else entry[field.name]
                               for field in fields(Result)})
            files = self._files(name)
            links, counts, place = set(entry['links']), entry['flag_counts'], str(entry['place'])
        except (KeyError, TypeError, AttributeError, ValueError):
            raise Refusal('batch.json: not what a batch of this version writes') from None
        if not result.packets:
            raise Refusal('no packet')
        flags = self._flags(name)
        if Counter(flag.rule for flag in flags) != counts:
            raise Refusal(f'{name}.flags.json: not the flags batch.json counted')
        for path in (*result.changed, *(flag.path for flag in flags if flag.path)):
            if path not in files and path not in links:
                raise Refusal(f'no file for {printed(path)}')
        for packet in result.packets:
            if not (self.folder / packet).is_file():
                raise Refusal(f'{packet}: missing')
        return Source(result, flags, files, place)

    def _files(self, name: str) -> dict[str, File]:
        found = {}
        for number, about in self.files.items():
            if about['source'] != name:
                continue
            place, path = self.folder / 'files' / f'{int(number)}.txt', about['path']
            if path in found:
                raise Refusal(f'batch.json: two files for {printed(path)}')
            if not place.is_file() or about['diff'] and not (self.folder / 'files' / f'{int(number)}.diff').is_file():
                raise Refusal(f'files/{int(number)}: missing')
            if content_hash(place.read_bytes()) != about['hash']:
                raise Refusal(f'files/{int(number)}.txt: not the file batch.json names')
            found[path] = File(str(int(number)), about['side'], about['hash'])
        return found

    def _flags(self, name: str) -> tuple[Flag, ...]:
        try:
            flags = tuple(Flag(**item) for item in read_json(self.folder / f'{name}.flags.json'))
            whole = all(WHOLE_ID.fullmatch(flag.id) and type(flag.line) is int and flag.line >= 0 and isinstance(flag.path, str) for flag in flags)
        except TypeError:
            whole, flags = False, ()
        if not whole:
            raise Refusal(f'{name}.flags.json: not a list of flags')
        if len({flag.id for flag in flags}) != len(flags):
            raise Refusal(f'{name}.flags.json: one id twice')
        return flags
