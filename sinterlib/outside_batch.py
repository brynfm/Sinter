"""`sinter.py packs --batch FOLDER`: every outside source's change collected, sorted and packed for a reader.

No model and no step of a move here: the folder gets `batch.json`, a packet and its flags per source to read, and every
changed file as `files/<number>.txt` with its difference in `<number>.diff`, for security to open: a flag or the reader can
name any of them; sources.json learns what was seen and what was held. One source that cannot
be read is held with its reason, the others go on.
"""
from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Collection

from sinterlib import config, outside_packet, outside_text, packs, plan, update_check
from sinterlib.config import Refusal
from sinterlib.outside_fetch import Candidate, Get, https_get, is_waiting, look, origin_flags, places, trees
from sinterlib.outside_names import shown
from sinterlib.outside_ours import SinterFile, sinter_files
from sinterlib.outside_packet import Change, Packet
from sinterlib.outside_publisher import publisher_flags
from sinterlib.outside_scan import Flag, Scan, Tree, content_hash, in_order, kind_of, renames, scan, unread_flag
from sinterlib.outside_sources import Caps, Row, Seen, covers, load, pin, pin_hash, save, seen_since
from sinterlib.packs import SOURCES

NOT_HERE = "The weekly batch runs in Sinter's development repository."
LOCK_NAME = 'packs-batch.lock'
STALE_LOCK_SECONDS = 1800
RENEW_SECONDS = 60  # a running batch renews its lock, however long one source takes
WORKERS = 6
MAX_SCANNED = 20_000_000  # bytes of changed files, minutes of scanning; playwright-cli's bundles come near it
OWNER_DECIDES = 'owner: take, skip or drop'
HELD_TWICE = 2


@dataclass(frozen=True)
class Result:
    """`changed` and `packets`: paths in the escaped form the packet and flags hold, packet file names."""
    name: str
    state: str  # same | read | large | held
    old: str
    new: str
    tokens: int
    reason: str
    packets: tuple[str, ...]
    changed: tuple[str, ...]


@dataclass
class _Examined:
    """What one source's look, fetch and scan gave; the packet only while it may still be read."""
    row: Row
    state: str = 'held'
    old: str = ''
    new: str = ''
    tokens: int = 0
    reason: str = ''
    seen: tuple[Seen, ...] | None = None  # None: the look failed, the list keeps what it had
    found: Scan = Scan([], [], [], [], [])
    packet: Packet | None = None
    place: str = ''  # of a plugin: the new version's repository and folder
    packets: dict[str, str] = field(default_factory=dict)  # file name -> text
    seconds: float = 0.0

    def hold(self, reason: str) -> None:
        self.state, self.reason, self.packet, self.packets = 'held', reason, None, {}


def sort(scan: Scan, tokens: int, caps: Caps) -> str:
    if not scan.changed and not scan.flags:
        return 'same'
    return 'large' if tokens > caps.packet_tokens else 'read'


def lines(results: list[Result]) -> list[str]:
    found = []
    for result in results:
        moved = f'{_short(result.old)} -> {_short(result.new)}' if result.new else _short(result.old)
        size = f', {result.tokens} tokens' if result.tokens else ''
        packets = f' [{", ".join(result.packets)}]' if result.packets else ''
        reason = f': {result.reason}' if result.reason else ''
        found.append(f'{result.name}: {moved or "no pin"}{size}{packets}: {result.state}{reason}')
    return found


def _short(version: str) -> str:
    return version[:12] if len(version) >= 40 else version


def run(sinter_dir: Path, folder: str | None, only: str | None, large: str | None) -> int:
    """The command: its lines printed; 0, 1 with any source held, 2 where there is no list of sources."""
    if not (sinter_dir / SOURCES).is_file():
        print(NOT_HERE)
        return 2
    if not folder:
        raise Refusal('--only and --large go with --batch FOLDER.')
    results = collect(sinter_dir, Path(folder), datetime.now(timezone.utc), https_get, only or '', large or '')
    print('\n'.join(lines(results)))
    return 1 if any(result.state == 'held' for result in results) else 0


def collect(root: Path, folder: Path, now: datetime, get: Get, only: str = '', large: str = '') -> list[Result]:
    """`now` is aware. `folder`: new or empty, outside every repository."""
    caps, rows = load(root / SOURCES)
    for option, name in (('--only', only), ('--large', large)):
        if name and name not in {row.name for row in rows}:
            raise Refusal(f'{option} {name}: no such source in {SOURCES}')
    folder = _checked_folder(folder)
    lock, ended = _lock(folder, now), threading.Event()
    try:
        threading.Thread(target=_renew, args=(lock, folder, ended), daemon=True).start()
        folder.mkdir(parents=True, exist_ok=True)
        work = folder / 'work'
        work.mkdir()
        try:
            found = _examine_all([row for row in rows if not only or row.name == only], root, caps, now, get, work)
        finally:
            try:
                packs.remove_tree(work)
            except OSError:  # held open by a scanner; its names are ours
                pass
        _take_turns(found, caps, large)
        results = _written(found, folder, now, caps)
        _learned(root / SOURCES, found, root, now)
        return results
    finally:
        ended.set()
        _unlock(lock, folder)


def _checked_folder(folder: Path) -> Path:
    folder = folder.resolve()
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise Refusal(f'{folder} is not empty: a batch starts in a new or empty folder.')
    if any((parent / '.git').exists() for parent in (folder, *folder.parents)):
        raise Refusal(f'{folder} is inside a git repository: a batch goes outside every one.')
    return folder


def _lock_text(folder: Path) -> str:
    return f'{os.getpid()}\n{folder}\n'


def _lock(folder: Path, now: datetime) -> Path:
    lock = plan.record_path(config.config_dir(os.environ)).parent / LOCK_NAME
    lock.parent.mkdir(parents=True, exist_ok=True)
    if not update_check.take_lock(lock, datetime.now(timezone.utc), STALE_LOCK_SECONDS):
        try:
            holder = lock.read_text(encoding='utf-8').splitlines()[1]
        except (OSError, UnicodeDecodeError, IndexError):
            holder = 'a folder it has not named yet'
        raise Refusal(f'Another batch runs, into {holder}. Nothing was started; its lock: {lock}')
    lock.write_text(_lock_text(folder), encoding='utf-8')
    return lock


def _is_ours(lock: Path, folder: Path) -> bool:
    """False once another batch took it over as stale."""
    try:
        return lock.read_text(encoding='utf-8') == _lock_text(folder)
    except (OSError, UnicodeDecodeError):
        return False


def _renew(lock: Path, folder: Path, ended: threading.Event) -> None:
    while not ended.wait(RENEW_SECONDS):
        if _is_ours(lock, folder):
            with contextlib.suppress(OSError):
                os.utime(lock)


def _unlock(lock: Path, folder: Path) -> None:
    if _is_ours(lock, folder):
        with contextlib.suppress(OSError):
            lock.unlink()


def _examine_all(rows: list[Row], root: Path, caps: Caps, now: datetime, get: Get, work: Path) -> list[_Examined]:
    files = sinter_files(root)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(lambda row: _examine(row, root, caps, now, get, work, files), rows))


def _examine(row: Row, root: Path, caps: Caps, now: datetime, get: Get, work: Path, files: list[SinterFile]) -> _Examined:
    found, start = _Examined(row), time.monotonic()
    try:
        _read_source(found, root, caps, now, get, work, files)
    except Refusal as refusal:
        found.hold(str(refusal))
    except Exception as error:  # noqa: BLE001  whatever one upstream sends, the other sources go on
        found.hold(f'could not be read: {type(error).__name__}')
    found.seconds = round(time.monotonic() - start, 1)
    return found


def _read_source(found: _Examined, root: Path, caps: Caps, now: datetime, get: Get, work: Path,
                 files: list[SinterFile]) -> None:
    row = found.row
    found.old = pin(row, root)
    if row.held_for:
        return found.hold(row.held_for)
    printed = pin_hash(row, root)
    flags = origin_flags(row, found.old, get, work)  # first: a source whose host does not answer keeps its `seen`
    seen = look(row, caps, now, get, work, found.old)
    found.seen = seen_since((*row.seen, *seen.observed), found.old)
    if seen.held:
        return found.hold(seen.held)
    take = seen.take
    if take is None:
        if not flags:
            found.state = 'same'
            return None
        found.new = found.old  # nothing newer, but the source itself moved
        take = Candidate(found.old, found.old, None, '', ())
        stand = ('', '')
        before = after = Tree({}, lambda path: b'', {})
    else:
        found.new = take.version
        if row.verdict == 'stop' and row.verdict_version == take.version:
            return found.hold(f'stopped {row.verdict_date}')
        before, after = trees(row, found.old, take, get, work, printed)
        stand = places(row, found.old, take, work)
        found.place = stand[1]
        if reason := _too_much(before, after, caps):
            return found.hold(reason)
    result = scan(before, after, row)
    result = found.found = replace(result, flags=in_order([*flags, *publisher_flags(before, after), *result.flags]))
    empty = [entry for entry in row.shipped if not any(covers((entry,), path) for path in (*after.hashes, *after.links))]
    least = outside_packet.packet(row, found.old, take, Change(before, after, result, work), files, empty, stand)
    packet = least.filled(caps.large_tokens, caps.packet_tokens, lambda paths: _read_before(after, row, paths))
    if packet is None:
        found.tokens = outside_packet.tokens_of(least.whole())
        return found.hold('too large')
    unread = [unread_flag(path, after.read(path), size) for path, size in sorted(packet.unread.items())]
    found.found = replace(result, flags=[*result.flags, *unread])
    text = packet.whole()
    found.state = sort(found.found, outside_packet.tokens_of(text), caps)
    if found.state == 'same':
        return None
    parts = packet.parts(caps.packet_tokens) if found.state == 'large' else []
    found.packet = packet
    found.packets = {f'{row.name}-{number}.md': part for number, part in enumerate(parts, 1)} or {f'{row.name}.md': text}
    found.tokens = sum(map(outside_packet.tokens_of, found.packets.values()))
    return None


def _read_before(new: Tree, row: Row, paths: Collection[str]) -> set[str]:
    """Which of `paths` security read with the content they have now, at that path or at one they were renamed from."""
    if not row.files_seen:
        return set()
    names = {shown(path): content_hash(new.read(path)) if path in paths else '' for path in (*new.hashes, *new.links)}
    moved = renames(Tree(row.files_seen, lambda path: b'', {}), Tree(names, lambda path: b'', {}))
    return {path for path in paths if row.files_seen.get(shown(path)) == names[shown(path)] or shown(path) in moved}


def _too_much(before: Tree, after: Tree, caps: Caps) -> str:
    """Said before the scan where the new text alone is over the cap or the change would take minutes to scan."""
    moved, size, text = renames(before, after), 0, 0
    for path in after.hashes:
        if path in moved or after.digest(path) == before.digest(path):
            continue
        data = after.read(path)
        kind = kind_of(path)
        size += 0 if kind.asset else len(data)  # no rule searches an image or a font
        if kind.text and b'\0' not in data:
            old = Counter(outside_text.lines_of(outside_text.text_of(before.read(path)))) if path in before.hashes else Counter()
            added = Counter(outside_text.lines_of(outside_text.text_of(data))) - old
            text += sum(outside_packet.units_of(line) * times for line, times in added.items())
        if text > caps.large_tokens * outside_packet.UNITS_PER_TOKEN or size > MAX_SCANNED:
            return 'too large'
    return ''


def _take_turns(found: list[_Examined], caps: Caps, large: str) -> None:
    """One large source a batch, first the one whose last turn is longest ago, whatever came of it; of the others as many as the batch cap holds, the longest
    held first, then the smallest."""
    waiting = sorted((one for one in found if one.state == 'large'),
                     key=lambda one: (one.row.name != large, one.row.last_turn, one.row.held_since or '9'))
    for one in waiting[1:]:
        one.hold('waiting for its turn')
    room = caps.batch_tokens
    for one in sorted((one for one in found if one.state == 'read'), key=lambda one: (one.row.held_since or '9', one.tokens)):
        if one.tokens > room:
            one.hold('batch full')
        else:
            room -= one.tokens


def _held_count(one: _Examined, today: str) -> int:
    """Batches that held it, a second one on the first's day not counted; age alone is not a hold to decide on, nor is ours."""
    row = one.row
    if row.held_for:
        return 0
    return row.held_count if is_waiting(one.reason) or row.held_since == today else row.held_count + 1


def _written(found: list[_Examined], folder: Path, now: datetime, caps: Caps) -> list[Result]:
    """The folder's files, batch.json last: a folder without it is no batch."""
    today, results, sources, files = now.date().isoformat(), [], [], {}
    (folder / 'files').mkdir()
    for one in found:
        links: list[str] = []
        if one.state in ('read', 'large'):
            for name, text in one.packets.items():
                _write_new(folder / name, text.encode('utf-8', 'replace'))
            _write_new(folder / f'{one.row.name}.flags.json', _json([_flag(flag) for flag in one.found.flags]))
            for path in dict.fromkeys(filter(None, (*(flag.path for flag in one.found.flags), *one.found.changed))):
                data, side = _opened(one, path)
                if data is None:
                    links.append(shown(path))
                else:
                    number = str(len(files) + 1)
                    _write_new(folder / 'files' / f'{number}.txt', data)
                    difference = one.packet.difference(path)
                    if difference is not None:
                        _write_new(folder / 'files' / f'{number}.diff', difference.encode('utf-8', 'replace'))
                    files[number] = {'source': one.row.name, 'path': shown(path), 'side': side, 'hash': content_hash(data),
                                     'diff': '' if difference is None else f'files/{number}.diff'}
        reason = one.reason
        if one.state == 'held' and _held_count(one, today) >= HELD_TWICE:
            reason = f'{reason}; {OWNER_DECIDES}'
        result = Result(one.row.name, one.state, shown(one.old), shown(one.new), one.tokens, reason, tuple(one.packets),
                        tuple(map(shown, one.found.changed)))
        counts = Counter(flag.rule for flag in one.found.flags)
        results.append(result)
        sources.append({**asdict(result), 'verdict': '', 'verdict_version': '', 'verdict_date': '',
                        'flag_counts': dict(sorted(counts.items())), 'links': links, 'place': shown(one.place), 'seconds': one.seconds})
    _write_new(folder / 'batch.json', _json({'date': today, 'caps': asdict(caps), 'sources': sources, 'files': files}))
    return results


def _opened(one: _Examined, path: str) -> tuple[bytes | None, str]:
    for tree, side in ((one.packet.change.new, 'new'), (one.packet.change.old, 'old')):
        if path in tree.hashes:
            return tree.read(path), side
    return None, ''


def _flag(flag: Flag) -> dict:
    return {**asdict(flag), 'path': shown(flag.path)}


def _json(value: object) -> bytes:
    return (json.dumps(value, indent=1) + '\n').encode('ascii')


def _write_new(path: Path, data: bytes) -> None:
    with open(path, 'xb') as handle:
        handle.write(data)


def _learned(path: Path, found: list[_Examined], root: Path, now: datetime) -> None:
    """This batch's findings into sources.json."""
    today, changes = now.date().isoformat(), {}
    for one in found:
        row, fields = one.row, {}
        if one.seen is not None:
            fields['seen'] = one.seen
        if one.state != 'held':
            fields.update(held_since='', held_count=0)
        if one.state == 'large':
            fields['last_turn'] = today
        if one.state == 'held' and not is_waiting(one.reason) and not row.held_for:
            fields.update(held_since=row.held_since or today, held_count=_held_count(one, today))
        changes[row.name] = fields
    save(path, changes)
