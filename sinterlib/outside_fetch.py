"""Which newer version of an outside source may be taken, and the files of the old and the new one.

A commit is old enough when an earlier batch saw it as head: its own dates are the author's to choose. Registries:
outside_registry.py. Nothing fetched is run, checked out or installed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable

from sinterlib import outside_registry as registry
from sinterlib.config import Refusal
from sinterlib.outside_archive import archive, https_get, link_hash
from sinterlib.outside_attributes import ATTRIBUTES, unknown_setting
from sinterlib.outside_git import ADDRESS, COMMIT, EXECUTABLE_MODE, LINK_MODES, SUBMODULE, File, Repository, repository
from sinterlib.outside_links import refuse_loose_links
from sinterlib.outside_names import SHOWN_NAME, refuse_unsafe, shown, visible
from sinterlib.outside_registry import Candidate, Get, Look, is_waiting
from sinterlib.outside_scan import Flag, Tree, content_hash, source_flag
from sinterlib.outside_sources import WHOLE, Caps, Row, Seen, is_carried, seen_day

__all__ = ['Candidate', 'Get', 'Look', 'archive', 'https_get', 'is_waiting', 'look', 'origin_flags', 'places', 'trees']

MARKETPLACE = '.claude-plugin/marketplace.json'
ENTRY_FILE = 'marketplace-entry.json'  # what the marketplace says of a plugin, as a file of it: hooks and servers can stand there
SUBJECTS = 100  # commit subjects kept in a packet
REGISTRIES = {'release': (registry.look_release, registry.release_trees), 'npm': (registry.look_npm, registry.npm_trees),
              'pypi': (registry.look_pypi, registry.pypi_trees)}


@dataclass(frozen=True)
class _Place:
    """Where a git source stands: `head` = its newest commit, `tip` = the history it must be part of."""
    repository: Repository
    head: str
    tip: str
    folder: str  # of a plugin inside a shared repository, with its slash; else ''
    marketplace: Repository | None = None  # of a plugin
    is_inside: bool = False  # the plugin stands in the marketplace itself


def look(row: Row, caps: Caps, now: datetime, get: Get, work: Path, pinned: str = '') -> Look:
    """`now` is aware. `pinned`: only something newer than it is taken; without it the newest old enough is."""
    if row.channel in REGISTRIES:
        return REGISTRIES[row.channel][0](row, caps, now, get, pinned)
    place = _place(row, work)
    found = place.repository
    if row.carried == 'plugin' and place.marketplace:  # a machine takes it from a checkout of the marketplace's head
        _refuse_rewritten(place.marketplace, (place.marketplace.head(),))
        refuse_unsafe(place.marketplace.files(place.marketplace.head()))  # a twin of its folder changes nothing inside it
    entry_moved = _entry_moved(row, place, pinned)
    head = place.tip if entry_moved else place.head
    if pinned == head and _place_at(row, place, pinned) not in ('', _address(place)):
        raise Refusal('its marketplace names another folder of the same version')
    observed = () if any(entry.version == head for entry in row.seen) else (Seen(head, head, seen_day(row, now)),)
    if pinned and found.bring(pinned) and (found.is_ancestor(head, pinned) or not entry_moved and
                                           _listing(row, place, pinned) == _listing(row, place, head)):
        return Look(None, '', observed)
    newest_day = now.date() - timedelta(days=caps.min_age_days)
    ready = [entry for entry in row.seen if date.fromisoformat(entry.date) <= newest_day]
    take = next((entry.version for entry in ready if entry.version == head), ready[-1].version if ready else '')
    if not take or pinned and found.has(take) and found.has(pinned) and found.is_ancestor(take, pinned):
        first = next(entry for entry in (*row.seen, *observed) if entry not in ready)
        return Look(None, registry.waiting(date.fromisoformat(first.date) + timedelta(days=caps.min_age_days)), observed)
    if not found.has(take) or not found.is_ancestor(take, place.tip) or _taken_back(row, place, pinned, take):
        return Look(None, 'withdrawn upstream', observed)
    paths = _repository_paths(row, place)
    since = found.subjects(pinned, take, paths, SUBJECTS) if pinned and found.has(pinned) else ()
    return Look(Candidate(take, take, None, '\n'.join(since), found.subjects(take, place.tip, paths, SUBJECTS)), '', observed)


def _repository_paths(row: Row, place: _Place) -> list[str]:
    """The shipped entries from the repository's root; '' = all of it."""
    return [place.folder.rstrip('/') if path == WHOLE else f'{place.folder}{path}' for path in row.shipped]


def _taken_back(row: Row, place: _Place, pinned: str, take: str) -> bool:
    """A later commit says it reverts one that `take` brings."""
    paths = _repository_paths(row, place)
    named = place.repository.reverted(take, place.tip, paths)
    if not named:
        return False
    brought = place.repository.commits(pinned, take) if pinned and place.repository.has(pinned) else [take]
    return any(commit.startswith(tuple(named)) for commit in brought)


def _place(row: Row, work: Path) -> _Place:
    found = repository(work, row.upstream)
    if row.channel == 'git':
        return _Place(found, found.head(), found.head(), '')
    url, commit, folder = _source(row, found, found.head())
    if not commit:
        return _Place(found, found.last_change(folder), found.head(), f'{folder}/', found, True)
    if row.carried == 'plugin':  # its entry can change while the commit it names stays, and nothing keeps the one last read
        raise Refusal('carried as a plugin from a repository of its own')
    plugin = repository(work, url)
    if not plugin.bring(commit):
        raise Refusal('the commit its marketplace names is not in its repository')
    return _Place(plugin, commit, commit, f'{folder}/' if folder else '', found)


def _entry(row: Row, marketplace: Repository, commit: str) -> dict:
    """What the marketplace says of the plugin at `commit`. A list with a root of its own for plugins is held: which
    sources a machine puts it before is not known."""
    listed = marketplace.files(commit).get(MARKETPLACE)
    if listed is None or listed.mode in LINK_MODES:
        raise Refusal('no marketplace list upstream')
    try:
        whole = json.loads(marketplace.contents([listed.blob])[listed.blob])
        has_root = 'pluginRoot' in whole or 'pluginRoot' in (whole.get('metadata') or {})
        found = [plugin for plugin in whole['plugins'] if plugin['name'] == row.name and 'source' in plugin]
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise Refusal('a marketplace list that cannot be read') from None
    if has_root:
        raise Refusal('its marketplace sets pluginRoot')
    if len(found) != 1:
        raise Refusal('not one entry in its marketplace')
    return found[0]


def _source(row: Row, marketplace: Repository, at: str) -> tuple[str, str, str]:
    """The plugin's repository, the commit the marketplace names and its folder; commit '' = in the marketplace itself."""
    source = _entry(row, marketplace, at)['source']
    if isinstance(source, str) and source.startswith('./'):
        return marketplace.url, '', _folder(source)
    if isinstance(source, dict) and COMMIT.fullmatch(str(source.get('sha'))) and ADDRESS.fullmatch(str(source.get('url'))):
        return source['url'], source['sha'], _folder(source['path']) if source.get('path') else ''
    raise Refusal('a marketplace entry without an exact commit')


def _entry_file(row: Row, place: _Place, commit: str) -> bytes:
    """The entry in the marketplace's own `commit`: only a plugin that stands there is carried as one."""
    entry = _entry(row, place.marketplace, commit)
    return (json.dumps(entry, indent=1, sort_keys=True, ensure_ascii=False) + '\n').encode('utf-8', 'surrogatepass')


def _address(place: _Place) -> str:
    return f'{place.repository.url} {place.folder or WHOLE}'


def _place_at(row: Row, place: _Place, commit: str) -> str:
    """The repository and folder the version in use was settled in; '' = not known, so all of it counts as new. Never from
    a list found at the commit: one of the plugin's own repository can hold a list and a folder its author made up."""
    if row.channel != 'plugin':
        return _address(place)
    settled = row.places.get(commit, '')
    return '' if place.is_inside and settled == _address(place) != _listed_at(row, place, commit) else settled


def _listed_at(row: Row, place: _Place, commit: str) -> str:
    """The folder the marketplace's list names at `commit`; '' = none that can be read."""
    if not place.repository.bring(commit):
        return ''
    try:
        url, elsewhere, folder = _source(row, place.repository, commit)
    except Refusal:
        return ''
    return '' if elsewhere else f'{url} {folder}/'


def places(row: Row, old: str, take: Candidate, work: Path) -> tuple[str, str]:
    """Where each version of a plugin stands: ('', '') for any other source."""
    if row.channel != 'plugin':
        return '', ''
    place = _place(row, work)
    return _place_at(row, place, old), _address(place)


def _old_entry(row: Row, place: _Place, commit: str) -> bytes | None:
    """None = not known, or of another folder: all of it counts as new."""
    if not place.is_inside or _place_at(row, place, commit) != _address(place):
        return None
    try:
        return _entry_file(row, place, commit)
    except Refusal:
        return None


def _entry_moved(row: Row, place: _Place, pinned: str) -> bool:
    """The entry has changed since the pin, for a copy its folder: a version of its own, though the folder has none."""
    if not pinned or not place.is_inside:
        return False
    old = _old_entry(row, place, pinned)
    return old is None or row.carried == 'plugin' and old != _entry_file(row, place, place.tip)


def _with_entry(tree: Tree, entry: bytes | None) -> Tree:
    if any(path.partition('/')[0].casefold() == ENTRY_FILE for path in (*tree.hashes, *tree.links)):
        raise Refusal(f'a file of its own named {ENTRY_FILE}')
    if entry is None:
        return tree
    return replace(tree, hashes={**tree.hashes, ENTRY_FILE: content_hash(entry)},
                   read=lambda path: entry if path == ENTRY_FILE else tree.read(path))


def _folder(path: object) -> str:
    if not isinstance(path, str):
        raise Refusal('a marketplace entry without a readable folder')
    path = path.removeprefix('./').rstrip('/')
    refuse_unsafe([path])
    return path


def _inside(place: _Place, commit: str) -> dict[str, File]:
    return {path[len(place.folder):]: file for path, file in place.repository.files(commit).items()
            if path.startswith(place.folder)}


def _listing(row: Row, place: _Place, commit: str) -> dict[str, File]:
    return {path: file for path, file in _inside(place, commit).items() if is_carried(row, path)}


def trees(row: Row, old: str, take: Candidate, get: Get, work: Path, old_hash: str = '') -> tuple[Tree, Tree]:
    """The shipped files of both versions; `old_hash`: what the pin's page prints for the old download."""
    if row.channel in REGISTRIES:
        before, after = REGISTRIES[row.channel][1](row, old, old_hash, take, get)
        return _checked(before, after)
    place = _place(row, work)
    found = place.repository
    whole = _inside(place, take.version)
    new = _listing(row, place, take.version)
    if place.is_inside and _listed_at(row, place, take.version) != _address(place):
        raise Refusal('its marketplace names another folder since that version')
    refuse_unsafe(found.files(take.version))  # of the whole commit: on a disk a file can land in a folder it does not name
    known = found.bring(old)
    _refuse_rewritten(found, (old, take.version) if known else (take.version,))
    # A pin upstream no longer has: everything counts as new.
    known = known and _place_at(row, place, old) == _address(place)  # nor is another folder's content what is in use
    was_whole, previous = (_inside(place, old), _listing(row, place, old)) if known else ({}, {})
    changed = {path for path in new.keys() | previous.keys() if new.get(path) != previous.get(path)}
    blobs = found.contents(file.blob for side in (previous, new) for path, file in side.items()
                           if file.mode != SUBMODULE and (path in changed or file.mode in LINK_MODES))
    before, after = _checked(_tree(found, was_whole, previous, blobs), _tree(found, whole, new, blobs))
    if row.carried != 'plugin':
        return before, after
    if place.marketplace is None:
        raise Refusal('a plugin without a marketplace')
    return _with_entry(before, _old_entry(row, place, old)), _with_entry(after, _entry_file(row, place, take.version))


def _refuse_rewritten(found: Repository, commits: Iterable[str]) -> None:
    """Refusal where a checkout or an archive of a commit may not hold the bytes that were scanned."""
    listed = {(path, file) for commit in commits for path, file in found.files(commit).items()
              if path.rpartition('/')[2].lower() == ATTRIBUTES}
    texts = found.contents(file.blob for _, file in listed if file.mode not in LINK_MODES)
    for path, file in sorted(listed):
        if held := 'a link' if file.mode in LINK_MODES else unknown_setting(texts[file.blob]):
            raise Refusal(f'a checkout may change its files: {shown(path)[:SHOWN_NAME]} holds {held}')


def _tree(found: Repository, whole: dict[str, File], listing: dict[str, File], blobs: dict[str, bytes]) -> Tree:
    files = {path: file.blob for path, file in listing.items() if file.mode not in LINK_MODES}
    links = {path: (file.mode, file.blob.encode() if file.mode == SUBMODULE else blobs[file.blob])
             for path, file in listing.items() if file.mode in LINK_MODES}

    def read(path: str) -> bytes:
        if files[path] not in blobs:  # an unchanged file: all of them in one request
            blobs.update(found.contents(files.values()))
        return blobs[files[path]]
    return Tree(files, read,
                {path: link_hash(mode, target) for path, (mode, target) in links.items()},
                {path: target.decode('utf-8', 'surrogateescape') for path, (mode, target) in links.items() if mode != SUBMODULE},
                frozenset(path for path, file in listing.items() if file.mode == EXECUTABLE_MODE),
                {path: file.blob for path, file in whole.items() if path not in listing})


def _checked(old: Tree, new: Tree) -> tuple[Tree, Tree]:
    if not new.hashes:
        raise Refusal('nothing at its shipped paths in the new version')
    refuse_loose_links(new)
    return old, new


def origin_flags(row: Row, pinned: str, get: Get, work: Path) -> list[Flag]:
    """What moved about the source itself: its pin gone from its history, its repository under another name."""
    flags, url = [], row.upstream
    if row.channel in ('git', 'plugin'):
        place = _place(row, work)
        url = place.repository.url
        if not place.repository.bring(pinned) or not place.repository.is_ancestor(pinned, place.tip):
            flags.append(source_flag('pin-gone', f'pinned commit {pinned[:40]}'))
    known = registry.github(url) if row.channel in ('git', 'plugin', 'release') else None
    if known:
        name = '/'.join(known)
        about = registry.answer(get, f'https://api.github.com/repos/{name}')
        now_named = about.get('full_name') if isinstance(about, dict) else None
        if not isinstance(now_named, str):
            raise Refusal('an answer without a repository name')
        if now_named.casefold() != name.casefold():
            flags.append(source_flag('owner', f'repository {name} is now {visible(now_named)}'))
    return flags
