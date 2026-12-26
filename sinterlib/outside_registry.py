"""What a release page, npm or PyPI offers, which version of it is old enough, and that version's files.

Ages are the host's own times, never the author's. Addresses are built here from checked parts, never taken from an answer.
"""
from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable
from urllib.parse import quote

from sinterlib.config import Refusal
from sinterlib.outside_archive import SHA512, archive, matches, sha256_of
from sinterlib.outside_names import refuse_unsafe, visible
from sinterlib.outside_publisher import identity
from sinterlib.outside_scan import Tree
from sinterlib.outside_sources import Caps, Row, Seen, is_carried, seen_day

Get = Callable[[str], bytes]
STABLE = re.compile(r'v?(\d{1,9}(?:\.\d{1,9}){0,3})')
EXACT = re.compile(r'\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,80})?')  # npm: one version, no range
GITHUB = re.compile(r'https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?')
WHEEL_ADDRESS = re.compile(r'https://files\.pythonhosted\.org/[A-Za-z0-9._/-]+-none-any\.whl')
WHEEL_INFO = re.compile(r'([^/-]+)-([^/-]+)\.(dist-info|data)/')
MAX_ANSWER = 60_000_000  # bytes of JSON; a long-lived package's full record is a few
NPM = 'https://registry.npmjs.org/'
DEPENDENCIES = ('peerDependencies', 'dependencies', 'optionalDependencies')  # npm installs all; the last one naming a package counts
RUN_AT_INSTALL = ('preinstall', 'install', 'postinstall')  # of a package's scripts
BUILDS = 'node-gyp rebuild'  # the install script npm puts in the record of a package with a binding.gyp
DEPRECATED = 200  # characters of a version's deprecation text
DEPRECATED_SHOWN = 20  # versions
CHANGED = 'changed after publication'
GIVEN_UP = 'deprecated by its owner'


@dataclass(frozen=True)
class Candidate:
    version: str
    hash: str
    published: datetime | None
    notes: str  # the release's own text, or the subjects of the commits since the pin
    later: tuple[str, ...]  # subjects of commits after it that touch what ships


@dataclass(frozen=True)
class Look:
    """`take` None and `held` '' = nothing newer. `observed`: what this batch saw first, also what is too young to take."""
    take: Candidate | None
    held: str
    observed: tuple[Seen, ...]


@dataclass(frozen=True)
class _Offer:
    version: str
    published: datetime
    hash: str
    notes: str = ''


def answer(get: Get, url: str) -> Any:
    data = get(url)
    if len(data) > MAX_ANSWER:
        raise Refusal(f'an answer over {MAX_ANSWER // 1_000_000} MB')
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise Refusal('an answer that is not JSON') from None


def _object(value: Any, what: str) -> dict:
    if not isinstance(value, dict):
        raise Refusal(f'an answer without {what}')
    return value


def _numbers(version: str) -> tuple[int, ...]:
    found = STABLE.fullmatch(version)
    return (*(int(part) for part in found.group(1).split('.')), 0, 0, 0)[:4] if found else ()


def _time(value: Any) -> datetime:
    try:
        found = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, ValueError):
        raise Refusal('a version without a publication time') from None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def waiting(day: Any) -> str:
    return f'waiting until {day.isoformat()}'


def is_waiting(held: str) -> bool:
    """Held for its age alone: nothing for anybody to decide."""
    return held.startswith('waiting until ')


def _choose(offers: Iterable[_Offer], row: Row, caps: Caps, now: datetime, pinned: str, hashed: Callable[[str], str]) -> Look:
    """The newest offer old enough; `hashed` gives the hash of one its host names none for."""
    newer = sorted((offer for offer in offers if _numbers(offer.version) > _numbers(pinned)),
                   key=lambda offer: _numbers(offer.version))
    if not newer:
        return Look(None, '', ())
    age = timedelta(days=caps.min_age_days)
    ready = [offer for offer in newer if now - offer.published >= age]
    known = {entry.version: entry.hash for entry in row.seen}
    chosen = []
    for offer in dict.fromkeys((*ready[-1:], newer[-1])):
        chosen.append(offer if offer.hash else replace(offer, hash=known.get(offer.version) or hashed(offer.version)))
    day = seen_day(row, now)
    observed = tuple(Seen(offer.version, offer.hash, day) for offer in chosen if offer.version not in known)
    if not ready:
        return Look(None, waiting((min(offer.published for offer in newer) + age).date()), observed)
    take = chosen[0]
    if known.get(take.version, take.hash) != take.hash:
        return Look(None, CHANGED, ())
    return Look(Candidate(take.version, take.hash, take.published, take.notes, ()), '', observed)


def github(url: str) -> tuple[str, str] | None:
    found = GITHUB.fullmatch(url)
    return (found.group(1), found.group(2)) if found else None


# GitHub releases

def _asset_address(row: Row, version: str) -> str:
    owner, name = github(row.upstream) or ('', '')
    if not name or not STABLE.fullmatch(version):
        raise Refusal('not a release on GitHub')
    return f'https://github.com/{owner}/{name}/releases/download/{version}/{quote(row.asset, safe="")}'


def look_release(row: Row, caps: Caps, now: datetime, get: Get, pinned: str) -> Look:
    owner, name = github(row.upstream) or ('', '')
    offers = []
    releases = answer(get, f'https://api.github.com/repos/{owner}/{name}/releases?per_page=100')
    if not isinstance(releases, list):
        raise Refusal('an answer without releases')
    for release in releases:
        release = _object(release, 'releases')
        version, assets = release.get('tag_name'), release.get('assets')
        if release.get('draft') or release.get('prerelease') or not isinstance(version, str) or \
                not STABLE.fullmatch(version) or not isinstance(assets, list):
            continue
        for asset in assets:
            if isinstance(asset, dict) and asset.get('name') == row.asset:
                # An asset can be put in place of another long after the release: its own times count too.
                times = [_time(asset[field]) for field in ('created_at', 'updated_at') if asset.get(field)]
                notes = release.get('body')
                offers.append(_Offer(version, max([_time(release.get('published_at')), *times]),
                                     asset.get('digest') or '', notes if isinstance(notes, str) else ''))
    return _choose(offers, row, caps, now, pinned, lambda version: sha256_of(get(_asset_address(row, version))))


def release_trees(row: Row, old: str, old_hash: str, take: Candidate, get: Get) -> tuple[Tree, Tree]:
    before, after = get(_asset_address(row, old)), get(_asset_address(row, take.version))
    if not matches(after, take.hash):
        raise Refusal(CHANGED)
    return (_shipped(row, _pinned(before, old_hash, sha256_of(before), 'zip')),
            _shipped(row, _checked(after, take.hash, 'zip')))


# npm

def _package(name: str) -> str:
    return NPM + quote(name, safe='@')


def _integrity(version: Any) -> str:
    """A version's one sha512; npm may list more kinds beside it."""
    found = _object(_object(version, 'the version').get('dist'), 'a download').get('integrity')
    hashes = [part for part in found.split() if SHA512.fullmatch(part)] if isinstance(found, str) else []
    if len(hashes) != 1:
        raise Refusal('a version without a sha512')
    if found.count('sha512-') != 1:  # npm takes a package that fits any of them, one with options behind it too
        raise Refusal('a version with two sha512')
    return hashes[0]


def _address(name: str, version: str) -> str:
    return f'{NPM}{name}/-/{name.rsplit("/", 1)[-1]}-{version}.tgz'


def _tarball(get: Get, name: str, version: str) -> bytes:
    return get(_address(name, version))


def look_npm(row: Row, caps: Caps, now: datetime, get: Get, pinned: str) -> Look:
    record = _object(answer(get, _package(row.upstream)), 'a package')
    latest = _object(record.get('dist-tags'), 'tags').get('latest')
    versions, times = _object(record.get('versions'), 'versions'), _object(record.get('time'), 'times')
    top = _numbers(latest.partition('-')[0]) if isinstance(latest, str) else ()
    if not top:
        raise Refusal('a package without a latest version')
    newer = {version: _object(about, 'the version') for version, about in versions.items()
             if STABLE.fullmatch(version) and EXACT.fullmatch(version) and _numbers(pinned) < _numbers(version) <= top}
    texts = {version: about['deprecated'] for version, about in newer.items() if about.get('deprecated')}
    notes = '\n'.join(f'{version} is deprecated: {visible(str(text)[:DEPRECATED])}'
                      for version, text in list(texts.items())[-DEPRECATED_SHOWN:])
    offers = [_Offer(version, _time(times.get(version)), _integrity(about), notes) for version, about in newer.items()
              if version not in texts]
    given_up = texts if texts and not offers else {pinned: own['deprecated']} \
        if isinstance(own := versions.get(pinned), dict) and own.get('deprecated') else {}
    if given_up:
        version, text = list(given_up.items())[-1]
        return Look(None, f'{GIVEN_UP}: {version}: {visible(str(text)[:DEPRECATED])}', ())
    return _choose(offers, row, caps, now, pinned, lambda version: '')


def npm_trees(row: Row, old: str, old_hash: str, take: Candidate, get: Get) -> tuple[Tree, Tree]:
    versions = _object(_object(answer(get, _package(row.upstream)), 'a package').get('versions'), 'versions')
    if old not in versions:
        raise Refusal('the pinned version is gone upstream')
    before = _unpacked(_pinned(_tarball(get, row.upstream, old), old_hash, _integrity(versions[old]), 'tgz'))
    after = _unpacked(_checked(_tarball(get, row.upstream, take.version), take.hash, 'tgz'))
    _agree(versions.get(take.version), after, _address(row.upstream, take.version))
    trees = []
    for version, main in ((old, before), (take.version, after)):
        parts = [_shipped(row, main)]
        publishers = {row.upstream: identity(versions[version])}
        taken = {name: _dependency(versions[version], name, get) for name in row.with_packages}
        for name, wanted in taken.items():
            record = answer(get, f'{_package(name)}/{wanted}')
            extra = _unpacked(_checked(_tarball(get, name, wanted), _integrity(record), 'tgz'))
            if version == take.version:
                _agree(record, extra, _address(name, wanted))
                if any(taken.get(other, needs) != needs for other, needs in _wants(record).items()):
                    raise Refusal('the packages it ships with want two versions of one of them')
            parts.append(_renamed(extra, lambda path, name=name: f'node_modules/{name}/{path}'))
            publishers[name] = identity(record)
        trees.append(replace(_together(parts), publishers=publishers))
    return trees[0], trees[1]


def _wants(record: Any) -> dict:
    record = _object(record, 'the version')
    for kind in DEPENDENCIES:
        wants = record.get(kind, {})
        if not isinstance(wants, dict) or not all(isinstance(wanted, str) for wanted in wants.values()):
            raise Refusal(f'{kind} that are no plain list of names and versions')
    return {name: wanted for kind in DEPENDENCIES for name, wanted in record.get(kind, {}).items()}


def _dependency(record: Any, name: str, get: Get) -> str:
    """The exact version of `name` that ships with a version, wanted by it or by the `playwright` it wants."""
    wants = _wants(record)
    if name not in wants and name == 'playwright-core' and EXACT.fullmatch(str(wants.get('playwright', ''))):
        wants = _wants(answer(get, f'{_package("playwright")}/{wants["playwright"]}'))
    if not EXACT.fullmatch(str(wants.get(name, ''))):
        raise Refusal(f'no exact version of {name} is named')
    return wants[name]


def _agree(record: Any, tree: Tree, address: str) -> None:
    """npm goes by the registry's record: where the package lies, what it installs beside it, runs and puts on the PATH.
    Only the package's own file is scanned for that, so the record may name nothing the file does not."""
    record = _object(record, 'the version')
    if _object(record.get('dist'), 'a download').get('tarball') != address:
        raise Refusal('the registry names another address for the package')
    try:
        own = json.loads(tree.read('package.json')) if 'package.json' in tree.hashes else {}
    except (ValueError, RecursionError):
        own = {}
    own = own if isinstance(own, dict) else {}
    wants, listed = _wants(own), _wants(record)
    if any(wants.get(name) != wanted for name, wanted in listed.items()) or \
            _optional_peers(own) & set(listed) - _optional_peers(record) or \
            record.get('acceptDependencies') not in (None, {}, own.get('acceptDependencies')):
        raise Refusal('the registry names other dependencies than the package itself')
    if _bundled(own) - _bundled(record) or \
            'npm-shrinkwrap.json' in tree.hashes and record.get('_hasShrinkwrap') is not True:
        raise Refusal('the registry leaves out dependencies the package brings along')
    scripts, run = _plain_map(own.get('scripts')), _plain_map(record.get('scripts'))
    if 'binding.gyp' in tree.hashes and not scripts.keys() & {'preinstall', 'install'}:
        scripts['install'] = BUILDS
    if any(name in run and run[name] != scripts.get(name) for name in RUN_AT_INSTALL):
        raise Refusal('the registry names other install scripts than the package itself')
    if _commands(record, tree).items() - _commands(own, tree).items():
        raise Refusal('the registry names other commands than the package itself')


def _plain_map(value: Any) -> dict[str, str]:
    """What npm keeps of a list of names and texts."""
    return {name: text for name, text in value.items() if isinstance(text, str)} if isinstance(value, dict) else {}


def _optional_peers(about: dict) -> set[str]:
    meta = about.get('peerDependenciesMeta')
    return {name for name, says in meta.items() if isinstance(says, dict) and says.get('optional')} \
        if isinstance(meta, dict) else set()


def _bundled(about: dict) -> set[str]:
    named = about.get('bundleDependencies', about.get('bundledDependencies'))
    if named is True:
        return set(_plain_map(about.get('dependencies')))
    return {name for name in named if isinstance(name, str)} if isinstance(named, (list, dict)) else set()


def _commands(about: dict, tree: Tree) -> dict[str, str]:
    """Command -> file, as npm links them: `bin` as one path or a map, else each file below `directories.bin`."""
    named, folders = about.get('bin'), about.get('directories')
    if isinstance(named, str):
        named = {str(about.get('name')): named}
    if not named and isinstance(folders, dict) and isinstance(folders.get('bin'), str):
        inside = f'{_inside(folders["bin"])}/'.lstrip('/')
        named = {path.rsplit('/', 1)[-1]: path for path in tree.hashes if path.startswith(inside)}
    return {re.split(r'[\\/:]', name)[-1]: _inside(path) for name, path in _plain_map(named).items()}


def _inside(path: str) -> str:
    """As npm takes a path of a package: `./x`, `/x` and `../x` are all x."""
    return posixpath.normpath('/' + path.replace('\\', '/')).lstrip('/')


def _unpacked(tree: Tree) -> Tree:
    """As npm unpacks it: without the first folder, whatever its name."""
    return _renamed(tree, lambda path: path.partition('/')[2])


# PyPI

def look_pypi(row: Row, caps: Caps, now: datetime, get: Get, pinned: str) -> Look:
    offers = [_Offer(version, _time(wheel.get('upload_time_iso_8601')), _wheel_hash(wheel))
              for version, files in _pypi_releases(row, get).items() if _numbers(version) > _numbers(pinned)
              for wheel in _wheels(files)]
    return _choose(offers, row, caps, now, pinned, lambda version: '')


def _pypi_releases(row: Row, get: Get) -> dict:
    return _object(_object(answer(get, f'https://pypi.org/pypi/{quote(row.upstream, safe="")}/json'), 'a package')
                   .get('releases'), 'releases')


def _wheels(files: Any) -> list[dict]:
    """The one wheel for every machine, unless taken back."""
    return [file for file in files if isinstance(file, dict) and file.get('packagetype') == 'bdist_wheel'
            and not file.get('yanked') and WHEEL_ADDRESS.fullmatch(str(file.get('url')))][:1] if isinstance(files, list) else []


def _wheel_hash(wheel: dict) -> str:
    found = _object(wheel.get('digests'), 'a hash').get('sha256')
    return f'sha256:{found}'


def pypi_trees(row: Row, old: str, old_hash: str, take: Candidate, get: Get) -> tuple[Tree, Tree]:
    releases, trees = _pypi_releases(row, get), []
    for version, expected in ((old, old_hash), (take.version, take.hash)):
        wheel = next(iter(_wheels(releases.get(version))), None)
        if wheel is None:
            raise Refusal('a version without a wheel for every machine')
        data = get(wheel['url'])
        tree = _pinned(data, expected, _wheel_hash(wheel), 'zip') if version == old else _checked(data, expected, 'zip')
        trees.append(_shipped(row, _renamed(tree, lambda path, version=version: _without_version(path, row.upstream, version))))
    return trees[0], trees[1]


def _without_version(path: str, package: str, version: str) -> str:
    """The wheel's own two folders without its version, which would make every file there new each time."""
    found = WHEEL_INFO.match(path)
    if not found or found.group(2) != version or _plain(found.group(1)) != _plain(package):
        return path
    return f'{found.group(1)}.{found.group(3)}/{path[found.end():]}'


def _plain(package: str) -> str:
    """PyPI takes these spellings for one package."""
    return re.sub(r'[-_.]+', '-', package).lower()


# Trees

def _pinned(data: bytes, printed: str, listed: str, kind: str) -> Tree:
    """The version Sinter stands on, against the hash its page prints, else the one its host lists."""
    try:
        return archive(data, printed or listed, kind)
    except Refusal as refusal:
        raise Refusal(f'the pinned version: {refusal}') from None


def _checked(data: bytes, expected: str, kind: str) -> Tree:
    try:
        return archive(data, expected, kind)
    except Refusal as refusal:
        raise Refusal(f'the new version: {refusal}') from None


def _renamed(tree: Tree, rename: Callable[[str], str]) -> Tree:
    places = {path: rename(path) for path in (*tree.hashes, *tree.links)}
    if '' in places.values():
        raise Refusal('a file outside its folder in the archive')
    refuse_unsafe(places.values())
    old = {new: path for path, new in places.items()}
    hashes, links, targets = ({places[path]: value for path, value in values.items() if path in places}
                              for values in (tree.hashes, tree.links, tree.targets))
    return Tree(hashes, lambda path: tree.read(old[path]), links, targets, frozenset(places[path] for path in tree.executable))


def _shipped(row: Row, tree: Tree) -> Tree:
    out = {path: tree.digest(path) for path in (*tree.hashes, *tree.links) if not is_carried(row, path)}
    hashes, links = ({path: digest for path, digest in kind.items() if path not in out} for kind in (tree.hashes, tree.links))
    return replace(tree, hashes=hashes, links=links, left_out=out)


def _together(trees: list[Tree]) -> Tree:
    owner = {path: tree for tree in trees for path in (*tree.hashes, *tree.links)}
    if sum(len(tree.hashes) + len(tree.links) for tree in trees) != len(owner):
        raise Refusal('two packages with a file of one name')
    return Tree({path: tree.hashes[path] for path, tree in owner.items() if path in tree.hashes},
                lambda path: owner[path].read(path),
                {path: tree.links[path] for path, tree in owner.items() if path in tree.links},
                {path: tree.targets[path] for path, tree in owner.items() if path in tree.targets},
                frozenset().union(*(tree.executable for tree in trees)),
                {path: digest for tree in trees for path, digest in tree.left_out.items()})
