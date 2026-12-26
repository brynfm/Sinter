"""`sinter.py packs`: is each copy in third-party/ still its source's current text? (the user, 2026-10-29)

Plugin packs (plugin_copies.PACKS): rebuilt from the plugin installed here and compared, SOURCE.md aside; a plugin
not installed here is not checked. A file SOURCE.md's "Local changes" names is compared with its lines marked
`Sinter local change` left out (blank runs as one), upstream's lines given there by hash left out too, files given
there as deleted not expected: the documented change reads current, any other difference behind. Git packs: SOURCE.md names the origin, the pinned commit and the upstream paths
copied; upstream's head is compared with the pin over those paths only (a blobless clone, read-only). Each run
records its date and result beside the install record. `install` reminds of the weekly batch, never of this look.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePath
from typing import Callable, Iterable

from sinterlib import plugin_copies, process

STALE_DAYS = 7
SOURCES = 'docs/third-party/sources.json'  # only the development repository holds docs/
REPORTS = 'docs/evidence/package-batch'  # <date>.md per batch
BATCHED = 'A new version comes with routine package-batch only.'  # where the list of sources stands
GIT_TIMEOUT_S = 300
GIT_COMMAND = ('git',)  # a test puts a stand-in here
COMMIT = re.compile(r'[Uu]pstream commit ([0-9a-f]{40})')
ORIGIN = re.compile(r'^Origin: (\S+)', re.MULTILINE)
FIELD = re.compile(r'^[A-Z][A-Za-z ]*: ')
LOCAL_MARK = b'Sinter local change'
NAMED_PATH = re.compile(r'`([^`\s]+/[^`\s]+)`')
DELETED = re.compile(r'^Deleted: `([^`\s]+/[^`\s]+)`\s*$', re.MULTILINE)
REPLACED = re.compile(r'^Replaced in `([^`\s]+/[^`\s]+)`: sha256 ([0-9a-f]{64})\s*$', re.MULTILINE)


@dataclass
class LocalChanges:
    paths: set[str]
    deleted: set[str]
    replaced: dict[str, list[str]]  # path -> sha256 per upstream line replaced, as build_pack writes it, stripped


@dataclass
class Source:
    url: str
    commit: str
    paths: list[str]


def parse_source(text: str) -> Source | None:
    """Origin URL, pinned commit and upstream paths from a git pack's SOURCE.md; None when it names none."""
    origin, commit = ORIGIN.search(text), COMMIT.search(text)
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith('Upstream paths: ')), None)
    if not (origin and commit) or start is None:
        return None
    block = [lines[start][len('Upstream paths: '):]]
    for line in lines[start + 1:]:  # wrapped lines, up to a blank line or the next `Field: ` line
        if not line.strip() or FIELD.match(line):
            break
        block.append(line)
    pairs = ' '.join(' '.join(block).split()).split(',')
    paths = [pair.split('->')[0].strip() for pair in pairs if '->' in pair]
    return Source(origin.group(1).rstrip('.,;'), commit.group(1), paths)


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    # A private or moved repo fails at once: no credential helper (Git Credential Manager opens a login window), no
    # terminal prompt. Upstreams here are public.
    # Without `cwd` in the temp folder: a repository's own config must not say which program answers for an address.
    # process.run_bounded (E-F5): git-remote-https, a grandchild, can hold the pipe past subprocess.run's timeout.
    env = {**os.environ, **process.NO_PROMPT_ENV}
    command = [*GIT_COMMAND, '-c', 'credential.helper=', *args]
    done = process.run_bounded(command, timeout=GIT_TIMEOUT_S, env=env, cwd=cwd or Path(tempfile.gettempdir()))
    if done is None:
        return subprocess.CompletedProcess(['git', *args], -1, '',
                                           f'git did not start, or did not finish within {GIT_TIMEOUT_S} s')
    return subprocess.CompletedProcess(['git', *args], done.code, done.out, done.err)


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), 'no message')


def remove_tree(path: Path) -> None:
    """rmtree that also takes git's read-only object files on Windows."""
    def writable(function, target, _info):
        os.chmod(target, stat.S_IWRITE)
        function(target)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable)
    else:
        shutil.rmtree(path, onerror=writable)


def check_git_pack(name: str, source: Source, batched: str = '') -> tuple[bool, str]:
    listed = _git('ls-remote', '--', source.url, 'HEAD')
    if listed.returncode != 0 or not listed.stdout.strip():
        return False, f'{name}: could not reach upstream {source.url}: {_first_line(listed.stderr)}'
    head = listed.stdout.split()[0]
    if head == source.commit:
        return True, f'{name}: current (upstream {head[:12]}).'
    work = Path(tempfile.mkdtemp(prefix='sinter-packs-'))
    try:
        clone = work / 'upstream'
        cloned = _git('clone', '--quiet', '--filter=blob:none', '--no-checkout', '--', source.url, str(clone))
        if cloned.returncode != 0:
            return False, f'{name}: could not fetch upstream {source.url}: {_first_line(cloned.stderr)}'
        head = _git('rev-parse', 'HEAD', cwd=clone).stdout.strip()
        if _git('cat-file', '-e', f'{source.commit}^{{commit}}', cwd=clone).returncode != 0:
            return False, (f'{name}: pinned commit {source.commit[:12]} is not upstream any more (history '
                           'rewritten?): look by hand.')
        changed = []
        for path in source.paths:
            listing = _git('ls-tree', 'HEAD', '--', path, cwd=clone)  # trees only: no blob fetch, no network
            if listing.returncode != 0:
                return False, f'{name}: could not list {path} upstream: {_first_line(listing.stderr)}'
            if not listing.stdout.strip():
                changed.append(f'{path} (gone upstream)')
                continue
            files = _git('diff', '--name-only', '--no-renames', source.commit, 'HEAD', '--', path, cwd=clone)
            if files.returncode != 0:
                return False, f'{name}: git diff failed: {_first_line(files.stderr)}'
            count = len(files.stdout.split())
            if count:
                changed.append(f'{path} ({count} file{"s" if count != 1 else ""} changed)')
        moved = f'{source.commit[:12]} -> {head[:12]}'
        if changed:
            return False, f'{name}: BEHIND upstream {moved}: {", ".join(changed)}. {batched or f"Refresh as third-party/{name}/SOURCE.md says."}'
        commits = _git('rev-list', '--count', f'{source.commit}..HEAD', cwd=clone).stdout.strip() or '?'
        return True, (f'{name}: current; upstream moved {moved} ({commits} commit{"s" if commits != "1" else ""}), '
                      'nothing copied changed.')
    finally:
        remove_tree(work)


def _files(folder: Path) -> dict[str, bytes]:
    # Line endings aside: git may check text out with CRLF while the plugin cache holds LF.
    return {path.relative_to(folder).as_posix(): path.read_bytes().replace(b'\r\n', b'\n')
            for path in sorted(folder.rglob('*'))
            if path.is_file() and path != folder / 'SOURCE.md' and not plugin_copies.SKIPPED & set(path.parts)}


def local_changes(source: str) -> LocalChanges:
    """What SOURCE.md's `## Local changes` documents; paths are pack-relative (`dir/file`, backticked)."""
    section = source.partition('\n## Local changes')[2].split('\n## ', 1)[0]
    replaced: dict[str, list[str]] = {}
    for path, digest in REPLACED.findall(section):
        replaced.setdefault(path, []).append(digest)
    return LocalChanges(set(NAMED_PATH.findall(section)), set(DELETED.findall(section)), replaced)


def _line_hash(line: bytes) -> str:
    return hashlib.sha256(line.strip()).hexdigest()


def _without(data: bytes, left_out: Callable[[bytes], bool]) -> bytes:
    """The text less the lines `left_out` picks, each run of blank lines as one."""
    kept: list[bytes] = []
    for line in data.split(b'\n'):
        if left_out(line) or (not line.strip() and kept and not kept[-1].strip()):
            continue
        kept.append(line)
    return b'\n'.join(kept)


def _same(built: dict[str, bytes], copy: dict[str, bytes], changes: LocalChanges) -> bool:
    """Whether only documented changes differ. Limit: a replaced line upstream only moves is not seen (no new text)."""
    # A documented deletion back in the copy is behind; so is a hash not matching one upstream line per listing.
    if built.keys() - changes.deleted != copy.keys():
        return False
    for path, digests in changes.replaced.items():
        found = Counter(map(_line_hash, built.get(path, b'').split(b'\n')))
        if any(found[digest] != count for digest, count in Counter(digests).items()):
            return False

    def same_file(path: str, data: bytes) -> bool:
        replaced = changes.replaced.get(path, [])
        if not replaced and built[path] == data:
            return True
        # Marked lines are left out of the copy only: one in upstream's text is upstream's.
        return path in changes.paths and (_without(built[path], lambda line: _line_hash(line) in replaced)
                                          == _without(data, lambda line: LOCAL_MARK in line))
    return all(same_file(path, data) for path, data in copy.items())


def _version(text: str) -> tuple[int, ...] | None:
    """A dotted numeric version as a tuple; None for anything else (a commit id, a label)."""
    return tuple(int(part) for part in text.split('.')) if re.fullmatch(r'\d+(\.\d+)*', text) else None


def check_plugin_pack(name: str, key: str, claude: Path, folder: Path, batched: str = '') -> tuple[bool, str]:
    try:
        source, version, commit = plugin_copies.installed(claude, key)
    except (OSError, ValueError, KeyError, IndexError):
        return True, f'{name}: {key} is not installed here: not checked.'
    changes = local_changes(_read(folder / 'SOURCE.md'))
    work = Path(tempfile.mkdtemp(prefix='sinter-packs-'))
    try:
        built = work / name
        plugin_copies.build_pack(source, key, version, commit, built, 'today')
        same = _same(_files(built), _files(folder), changes)
    except (OSError, ValueError) as error:  # a recorded install folder since removed, a plugin with no skills/
        return False, f'{name}: the installed plugin {key} {version} could not be read ({error}): not checked.'
    finally:
        remove_tree(work)
    if same:
        return True, f'{name}: current (plugin {key} {version}).'
    copied = re.search(r'version (\S+?),', _read(folder / 'SOURCE.md'))
    label = copied.group(1) if copied else ''
    installed, copy = _version(version), _version(label)
    if installed and copy and installed < copy:  # never copy an older install over it
        if batched:  # the batch moves the copy, nothing moves the plugin
            return True, f'{name}: {label}, newer than the installed plugin {key} {version}: not compared here. {batched}'
        return False, (f'{name}: the installed plugin {key} {version} is older than the copy ({label}): '
                       f'claude plugin update {key}, then check again.')
    if batched:
        return False, f'{name}: BEHIND the installed plugin {key} {version}. {batched}'
    refresh = 'python sinter.py copy-plugins'
    if changes.paths:  # right after a copy the same line comes again: only the second half is left to do
        refresh += ' (unless just run), then re-apply SOURCE.md\'s "Local changes" by hand'
    return False, f'{name}: BEHIND the installed plugin {key} {version}: {refresh}.'


def _read(path: Path) -> str:
    """A SOURCE.md as text: a BOM dropped, bytes not in UTF-8 replaced, a missing file empty."""
    try:
        return path.read_bytes().decode('utf-8-sig', errors='replace')
    except OSError:
        return ''


def stamp_path(claude: Path) -> Path:
    return claude / 'sinter' / 'packs-checked.json'


def check_all(claude: Path, third_party: Path, now: datetime) -> tuple[list[str], bool]:
    """One line per pack and whether all are current; the result is recorded."""
    lines, ok = [], True
    batched = BATCHED if (third_party.parent / SOURCES).is_file() else ''
    folders = sorted(path for path in third_party.iterdir() if path.is_dir() and not path.name.startswith(
        ('.', '_'))) if third_party.is_dir() else []
    for folder in folders:
        if folder.name in plugin_copies.PACKS:
            fine, line = check_plugin_pack(folder.name, plugin_copies.PACKS[folder.name], claude, folder, batched)
        else:
            source = parse_source(_read(folder / 'SOURCE.md'))
            if source is None:
                fine, line = False, f'{folder.name}: no upstream commit and paths in its SOURCE.md: cannot be checked.'
            else:
                fine, line = check_git_pack(folder.name, source, batched)
        ok = ok and fine
        lines.append(line)
    stamp = stamp_path(claude)
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(json.dumps({'checked': now.isoformat(timespec='seconds'), 'ok': ok}) + '\n',
                         encoding='utf-8')
    except OSError as error:  # the lines still stand; the older record stays
        lines.append(f'Could not record this check ({error}).')
        ok = False
    return lines, ok


def report_days(paths: Iterable[str | Path]) -> list[date]:
    """The days of the weekly batches' reports among these files."""
    days = []
    for path in map(PurePath, paths):
        with contextlib.suppress(ValueError):
            days += [date.fromisoformat(path.stem)] if path.suffix == '.md' else []
    return days


def reminder(sinter_dir: Path, now: datetime) -> list[str]:
    """install's line when the last weekly batch's report is STALE_DAYS old or there is none; only where the batch can run."""
    if not (sinter_dir / SOURCES).is_file():
        return []
    last = max(report_days((sinter_dir / REPORTS).glob('*.md')), default=None)
    if last and (now.date() - last).days < STALE_DAYS:
        return []
    return [f'Weekly package batch due (last: {last or "none"}): queue routine package-batch.']
