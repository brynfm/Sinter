"""j205 D4/D5 (spec docs/2026-11-27-two-repos-spec.md): the outgoing tree of a publish (good minus the
publish-ignore paths) and the checks that must all pass before `sinter.py publish` pushes it to the shared repo.
Shared history is fast-forward only, so a leak is permanent: every check fails closed. A check returns reasons
(`C<n> <where>: <what>`, empty = pass), never the name or key found, and never raises on content; a git failure is a
Refusal with git's first stderr line. Index work uses a temp GIT_INDEX_FILE only: home index and work tree untouched."""
from __future__ import annotations

import gzip
import importlib
import io
import os
import re
import sys
import tempfile
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

from sinterlib import git_start
from sinterlib import publish_media as media
from sinterlib.config import Refusal
from sinterlib.old_names import OLD_PUBLIC_TERMS, OLD_PUBLISH_PERSON

IDENTITY = 'brynfm <26072972+brynfm@users.noreply.github.com>'  # every public commit's (= the rebuilt history)
PUBLISHED_FROM = 'Published-from: '
ATTRIBUTE = 'publish-ignore'
PROJECT_CONFIG = '.claude/privacy.json'  # a shared project's privacy config: never shipped by `--repo` (casefolded)
# The one scanner (j277 privacy_scan) and its siblings: imported from the sessions skill folder, never a copy.
SCANNER = Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill' / 'privacy_scan.py'
UNPACK_LIMIT = 256 * 1024 * 1024  # bytes unpacked from one archive; past it -> other binary, no unbounded read
FULL_HASH = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')


def person_pattern(identity: str) -> re.Pattern[bytes]:
    """A publish commit's author or committer line value: `identity` at a whole-second time, +0000."""
    return re.compile(re.escape(identity.encode('utf-8')) + rb' [0-9]+ \+0000')


PUBLISH_PERSON = person_pattern(IDENTITY)
PUBLISHED_LINE = re.compile(rb'Published-from: [0-9a-f]{40}')
# Last commit before the rename (set at rebase). Publish commits made under the old identity are genuine only when
# their Published-from source is this commit or an ancestor; None -> the old identity is refused (fails closed).
PRE_SINTER_COMMIT: str | None = '09e36a6e21324ed0fdef0b8ce76ea2d16ba4be56'
# The rebuilt public tip. It and its ancestors pass C6, C7 and the audit's C5 though no publish
# commits; their content is still audited. None -> none accepted (fails closed). Once set, never back to None (C6
# would refuse every rebuilt commit), the old-identity removal follow-up included. Set with REBUILT_FIXTURE_BLOBS only.
REBUILT_TIP: str | None = 'b657a95fe8945fded143ec4a0b2f87810fa49d2c'
# Handover blob ids of the reviewed C3 accepts: in a rebuilt commit the audit notes them; anywhere else C3 fails.
REBUILT_FIXTURE_BLOBS: frozenset[str] = frozenset({
    '135aaac03f788fdb2b497bf4940ae6e4afe1e85b',
    '288a478e3ebb6ecf13905db2584f57eaf2de4783',
    '54ef7ca9fffbb8387e4f158877dcf61b3b6c0563',
    '55b1298c91f6dbd5c364e233ef8096bca85adc4f',
    '664292d8d84038f5a8414f97b43fda08fba70d12',
    'b02138eb5e20e2103d847fae982e22e4a8069c6e',
    'bdb2e8340e2b882058c81df5e69df798a945a4a1',
    'c44cea4613074128744f8cb5fbd745255a5cd66a',
    'ce607fc0d3373a7b8293acf960a136d3a10919ee',
})
# Inherited variables that would point git at another repo, index, object store or attribute source.
DROPPED_VARIABLES = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
                     'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_ATTR_SOURCE', 'GIT_EXTERNAL_DIFF'}
# The temp index stays one plain file: no split index, untracked cache, fsmonitor or sparse index.
INDEX_CONFIGS = ('core.splitIndex=false', 'core.untrackedCache=false', 'core.fsmonitor=false', 'index.sparse=false')
# The publish identity's name and email: in every public commit by design (also the public URL's owner).
PUBLIC_TERMS = frozenset(part.lower() for part in re.fullmatch(r'(.*) <(.*)>', IDENTITY).groups())
# Earlier publish identities, still in older commits; the second is also the dev repo's own git identity.
FORMER_PUBLIC_TERMS = OLD_PUBLIC_TERMS | {'sinter', 'sinter@example.invalid'}
TEXT, ZIP, GZIP, BINARY, UNREADABLE = 'text', 'zip', 'gzip', 'other binary', 'unreadable archive'
ARCHIVE_UNREAD, IMAGE_UNREAD = 'archive not fully readable', 'image not fully readable'  # finding kinds, refused always
DATA_URI = ' (data: URI)'  # kind suffix of a finding inside a decoded data: URI (publish_media), at the span's line
DATA_URI_DEPTH = 3  # data: URIs inside decoded data: URIs read this deep; deeper -> raw text only, nothing masked
COLLEAGUE_DOCS = frozenset({'docs/linux-team-sandbox.md'})  # the -publish-ignore paths
# Owner-docs areas (root .gitattributes marks them): a path here, outside COLLEAGUE_DOCS, not ignored -> refuse.
# A guard only: the exclusion list stays .gitattributes alone.
OWNER_DOCS = re.compile(r'(?:docs|skills/[^/]+/docs|mods/docs)(?:/|$)')


@dataclass(frozen=True)
class Outgoing:
    """One publish's inputs. new, good, shared_tip: full commit hashes (shared_tip None on the first publish); good =
    the source (`--repo`: its source_ref's commit). identity: author and committer (`--repo`: privacy.json's)."""
    repo: Path
    new: str
    good: str
    shared_tip: str | None
    ignored: frozenset[str]
    message: str
    now: datetime
    identity: str = IDENTITY
    sinter_path: bool = False  # Sinter's own publish: rebuilt-history waivers; `--repo`: never


@dataclass(frozen=True)
class Entry:
    mode: str
    kind: str
    object: str
    path: str


def run_git(repo: Path, *args: str, stdin: bytes | None = None, ok: tuple[int, ...] = (0,),
            configs: tuple[str, ...] = (), extra_env: Mapping[str, str] | None = None) -> bytes:
    """A local git call as bytes; replace refs and grafts off (what they show would be scanned, not what is pushed);
    exit outside `ok` -> Refusal with git's first stderr line. A question goes by git_start: an object a partial clone
    lacks is missing there, never fetched, and every caller refuses or waives nothing on that. The rest, index and
    ref writes of its own too, with git_start's settings: no hook, no fetch. No time limit."""
    env = {key: value for key, value in os.environ.items() if key.upper() not in DROPPED_VARIABLES}
    env.update(GIT_NO_REPLACE_OBJECTS='1', GIT_GRAFT_FILE=os.path.abspath(__file__) + '/none')
    env.update(git_start.QUIET)
    env.update(extra_env or {})
    if args[0] not in git_start.READS:
        configs = (*git_start.OFF, *configs)
    command = [*(part for config in configs for part in ('-c', config)), *args]
    try:
        done = git_start.git(repo, *command, data=stdin, seconds=None, env=env, own=True)
    except (OSError, ValueError) as error:  # ValueError: a form git_start does not start
        raise Refusal(f'git did not run: {error}') from error
    if done.returncode not in ok:
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise Refusal(f'git {args[0]} failed: {first}')
    return done.stdout


def _index_git(repo: Path, index: Path, *args: str, stdin: bytes | None = None,
               configs: tuple[str, ...] = ()) -> bytes:
    """Every index call: the absolute temp GIT_INDEX_FILE, never the home index."""
    if not index.is_absolute():
        raise Refusal(f'temp index {index} is not absolute')
    return run_git(repo, *args, stdin=stdin, configs=INDEX_CONFIGS + configs,
                   extra_env={'GIT_INDEX_FILE': str(index), 'GIT_ATTR_NOSYSTEM': '1'})


def _decode(data: bytes) -> str:
    return data.decode('utf-8', 'surrogateescape')


def _encode(text: str) -> bytes:
    return text.encode('utf-8', 'surrogateescape')


def _revision(value: str) -> str:
    """A full hash or full ref name: never an option, never a short name git could read two ways."""
    if FULL_HASH.fullmatch(value) or (value.startswith('refs/') and not re.search(r'\s', value)):
        return value
    raise Refusal(f'{value!r} is not a full hash or full ref name')


def _local_attributes_guard(repo: Path, source: str = 'good') -> None:
    """`info/attributes` outranks the source's .gitattributes and cannot be switched off: naming publish-ignore ->
    refuse. `source`: what reasons call the commit published (`good`; `--repo`: the source commit)."""
    path = Path(_decode(run_git(repo, 'rev-parse', '--git-path', 'info/attributes')).strip())
    path = path if path.is_absolute() else repo / path
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return
    except OSError as error:
        raise Refusal(f'cannot read {path}: {error}') from error
    if ATTRIBUTE.encode() in data:
        raise Refusal(f'{path} (info/attributes) names {ATTRIBUTE}: only the .gitattributes of {source} decides what '
                      'publishes')


def _staged(listing: bytes) -> dict[str, tuple[str, str]]:
    """`ls-files -s -z` output -> path: (mode, object)."""
    staged: dict[str, tuple[str, str]] = {}
    for record in _decode(listing).split('\0'):
        if not record:
            continue
        head, tab, path = record.partition('\t')
        fields = head.split(' ')
        if not tab or len(fields) != 3 or fields[2] != '0':
            raise Refusal(f'git ls-files gave an entry it cannot read: {head[:80]!r}')
        staged[path] = (fields[0], fields[1])
    return staged


def _attributes_guard(repo: Path, staged: dict[str, tuple[str, str]], source: str = 'good') -> None:
    """Root .gitattributes stays the one exclusion source: it must be a regular file (git ignores a link one,
    so every doc would publish), and no other .gitattributes in `source` may name publish-ignore in any form."""
    if staged.get('.gitattributes', ('', ''))[0] != '100644':
        raise Refusal(f'root .gitattributes missing from {source} or not a regular file (mode 100644): '
                      'nothing would be held back from publishing')
    others = {path: object_id for path, (_, object_id) in staged.items()
              if path != '.gitattributes' and path.rsplit('/', 1)[-1].lower() == '.gitattributes'}
    blobs = _objects(repo, list(dict.fromkeys(others.values())), 'blob') if others else {}
    for path, object_id in sorted(others.items()):
        if ATTRIBUTE.encode() in blobs[object_id]:
            raise Refusal(f'{path} names {ATTRIBUTE}: only the root .gitattributes decides what publishes')


def build_tree(repo: Path, good: str, *, owner_only: Sequence[str] | None = None) -> tuple[str, frozenset[str]]:
    """Tree of `good` minus every path good's own .gitattributes marks publish-ignore, and those paths. Guard: an
    owner-only path left unmarked -> Refusal; `owner_only` None = Sinter's owner-docs areas, else a project's
    privacy.json `owner_only` entries (`--repo`). `--repo` also never ships `.claude/privacy.json` (its private marks,
    identity and allow lists), whatever the attributes say."""
    revision = _revision(good)
    source = 'good' if owner_only is None else 'the source commit'
    _local_attributes_guard(repo, source)
    with tempfile.TemporaryDirectory(prefix='sinter-publish-') as folder:
        index = Path(folder).resolve() / 'index'
        no_attributes = Path(folder).resolve() / 'attributes'  # stands in for core.attributesFile
        no_attributes.write_bytes(b'')
        _index_git(repo, index, 'read-tree', '--no-sparse-checkout', revision)
        staged = _staged(_index_git(repo, index, 'ls-files', '-s', '-z'))
        _attributes_guard(repo, staged, source)
        paths = list(staged)
        answers = _decode(_index_git(repo, index, 'check-attr', '--cached', '-z', '--stdin', ATTRIBUTE,
                                     stdin=b''.join(_encode(path) + b'\0' for path in paths),
                                     configs=(f'core.attributesFile={no_attributes}',))).split('\0')
        if len(answers) != 3 * len(paths) + 1 or answers[-1] != '':
            raise Refusal(f'git check-attr gave {len(answers) // 3} answers for {len(paths)} paths')
        ignored = []
        for number, path in enumerate(paths):
            named, attribute, value = answers[3 * number:3 * number + 3]
            if named != path or attribute != ATTRIBUTE:
                raise Refusal(f'git check-attr answered out of order at path {number + 1}')
            if value == 'set':
                ignored.append(path)
            elif value not in ('unset', 'unspecified'):
                raise Refusal(f'{path}: {ATTRIBUTE} has a value; only set or unset is understood')
        marked = set(ignored)
        if owner_only is not None:
            _owner_only_guard([path for path in paths if path not in marked], owner_only)
            ignored += [path for path in paths if path.casefold() == PROJECT_CONFIG and path not in marked]
        unmarked = [] if owner_only is not None else [
            path for path in paths if OWNER_DOCS.match(path) and path not in COLLEAGUE_DOCS and path not in marked]
        if unmarked:
            raise Refusal(f'{len(unmarked)} paths under docs/, skills/*/docs/ or mods/docs/ (besides the colleague '
                          f'docs) are not marked {ATTRIBUTE}, first {unmarked[0]}: root .gitattributes lost '
                          'publish-ignore lines?')
        if ignored:
            _index_git(repo, index, 'update-index', '--force-remove', '-z', '--stdin',
                       stdin=b''.join(_encode(path) + b'\0' for path in ignored))
        tree = _decode(_index_git(repo, index, 'write-tree')).strip()
    if not FULL_HASH.fullmatch(tree):
        raise Refusal(f'git write-tree gave no tree id: {tree[:80]!r}')
    return tree, frozenset(ignored)


def _owner_only_guard(kept: list[str], owner_only: Sequence[str]) -> None:
    """A path at or under a privacy.json `owner_only` entry that would publish -> Refusal (fail closed). An entry with
    a backslash or a glob matches no git path here, so it would guard nothing: refused."""
    if any(isinstance(entry, str) and chr(92) in entry for entry in owner_only):
        raise Refusal('privacy.json owner_only holds an entry with a backslash, which matches no path: use / '
                      'between folder names')
    if any(isinstance(entry, str) and any(char in entry for char in '*?[') for entry in owner_only):
        raise Refusal('privacy.json owner_only holds a glob (*, ? or [), which this guard compares literally, so it '
                      'would guard nothing: name the folder or file instead')
    entries = [entry.strip().strip('/').casefold() for entry in owner_only
               if isinstance(entry, str) and entry.strip().strip('/')]
    if len(entries) != len(owner_only):
        raise Refusal('privacy.json owner_only holds an entry that is no path: fix it (privacy share)')
    unmarked = [path for path in kept  # case folded: stricter than any core.ignorecase
                if any(path.casefold() == entry or path.casefold().startswith(entry + '/') for entry in entries)]
    if unmarked:
        raise Refusal(f'{len(unmarked)} paths under privacy.json owner_only are not marked {ATTRIBUTE}, first '
                      f'{unmarked[0]}: commit .gitattributes with its {ATTRIBUTE} lines on the source branch '
                      '(privacy share adds the lines to the work tree; publish reads the source commit)')


def _entries(repo: Path, treeish: str, *, recursive: bool = True) -> list[Entry]:
    listing = run_git(repo, 'ls-tree', *(['-r'] if recursive else []), '-z', '--full-tree', _revision(treeish))
    found = []
    for record in _decode(listing).split('\0'):
        if not record:
            continue
        info, tab, path = record.partition('\t')
        fields = info.split(' ')
        if not tab or len(fields) != 3:
            raise Refusal(f'git ls-tree gave an entry not understood: {record[:80]!r}')
        found.append(Entry(fields[0], fields[1], fields[2], path))
    return found


def _objects(repo: Path, ids: list[str], kind: str) -> dict[str, bytes]:
    """Each object's raw bytes from one `git cat-file --batch` process."""
    unique = list(dict.fromkeys(ids))
    if not unique:
        return {}
    out = run_git(repo, 'cat-file', '--batch', stdin=''.join(f'{object_id}\n' for object_id in unique).encode())
    found, position = {}, 0
    for object_id in unique:
        end = out.find(b'\n', position)
        header = out[position:end].split(b' ') if end >= 0 else []
        if len(header) != 3 or header[0].decode() != object_id or header[1].decode() != kind:
            raise Refusal(f'git cat-file --batch: {object_id} is missing or not a {kind}')
        size, start = int(header[2]), end + 1
        if out[start + size:start + size + 1] != b'\n':
            raise Refusal(f'git cat-file --batch: {object_id} cut short')
        found[object_id] = out[start:start + size]
        position = start + size + 1
    return found


def _raw_commit(repo: Path, commit: str) -> bytes:
    return run_git(repo, 'cat-file', 'commit', _revision(commit))


def _source_before_boundary(repo: Path, sources: list[bytes]) -> bool:
    """Every Published-from source is PRE_SINTER_COMMIT or its ancestor. A missing boundary or source object (a
    shallow clone), a git failure or an unreadable value -> False."""
    boundary = PRE_SINTER_COMMIT
    if not sources or not boundary or not FULL_HASH.fullmatch(boundary):
        return False
    for source in sources:
        try:
            run_git(repo, 'merge-base', '--is-ancestor', f'{source.decode("ascii")}^{{commit}}',
                    f'{boundary}^{{commit}}')
        except Refusal:  # exit 1 = not an ancestor; 128 = an object is missing
            return False
    return True


def rebuilt_commits(repo: Path, tip: str | None) -> frozenset[str]:
    """REBUILT_TIP and its ancestry when it exists and is `tip` or an ancestor of it; else (unset, missing, off tip's
    history, a git failure) empty: nothing waived. Three git calls, replace refs off (run_git)."""
    boundary = REBUILT_TIP
    if not tip or not boundary or not FULL_HASH.fullmatch(boundary):
        return frozenset()
    try:
        if _decode(run_git(repo, 'rev-parse', '--verify', '--quiet', f'{boundary}^{{commit}}')).strip() != boundary:
            return frozenset()
        run_git(repo, 'merge-base', '--is-ancestor', boundary, f'{_revision(tip)}^{{commit}}')
        return frozenset(_decode(run_git(repo, 'rev-list', boundary, '--')).split())
    except Refusal:  # exit 1 = missing or not an ancestor; 128 = an object is missing
        return frozenset()


def publish_identity_ok(repo: Path, raw: bytes, identity: str = IDENTITY) -> bool:
    """A publish commit's raw bytes: author and committer both `identity` at +0000 (always), or, for Sinter's own
    identity only, both the old one when every Published-from source is at or before PRE_SINTER_COMMIT; and a
    Published-from line."""
    head, separator, message = raw.partition(b'\n\n')
    headers = head.split(b'\n')
    authors = [line[7:] for line in headers if line.startswith(b'author ')]
    committers = [line[10:] for line in headers if line.startswith(b'committer ')]
    lines = [line for line in message.split(b'\n') if PUBLISHED_LINE.fullmatch(line)]
    if not (separator and len(authors) == 1 and len(committers) == 1 and lines):
        return False
    person = PUBLISH_PERSON if identity == IDENTITY else person_pattern(identity)
    if person.fullmatch(authors[0]) and person.fullmatch(committers[0]):
        return True
    if (identity == IDENTITY and OLD_PUBLISH_PERSON.fullmatch(authors[0])
            and OLD_PUBLISH_PERSON.fullmatch(committers[0])):
        return _source_before_boundary(repo, [line[len(PUBLISHED_FROM):] for line in lines])
    return False


def is_publish_commit(repo: Path, commit: str, identity: str = IDENTITY) -> bool:
    """`identity` at +0000 as author and committer, and a `Published-from: <40 hex>` line."""
    return publish_identity_ok(repo, _raw_commit(repo, commit), identity)


def tree_matches(o: Outgoing, *, names: Sequence[str] = (), terms: Sequence[tuple[str, str]] = ()) -> list[str]:
    """C1: the outgoing tree is good's minus the ignored paths, entry for entry (mode, type, object, path).
    Reasons masked (`mask_reasons`) with the caller's names and terms."""
    return mask_reasons(_tree_reasons(o), names, terms)


def _tree_reasons(o: Outgoing) -> list[str]:
    new = _entries(o.repo, o.new)
    expected = [entry for entry in _entries(o.repo, o.good) if entry.path not in o.ignored]
    if new == expected:
        return []
    by_new, by_expected = {e.path: e for e in new}, {e.path: e for e in expected}
    reasons = []
    for path in sorted(set(by_new) | set(by_expected)):
        if path not in by_expected:
            reasons.append(f'C1 {path}: in the outgoing tree, not in good minus the ignored paths')
        elif path not in by_new:
            reasons.append(f'C1 {path}: in good, missing from the outgoing tree')
        elif by_new[path] != by_expected[path]:
            reasons.append(f'C1 {path}: differs from good (mode, type or object)')
    return reasons or ['C1 tree: entries differ from good minus the ignored paths']


def top_level(o: Outgoing) -> list[str]:
    return [entry.path for entry in _entries(o.repo, o.new, recursive=False)]


def top_level_known(o: Outgoing, new_top: list[str], *, names: Sequence[str] = (),
                    terms: Sequence[tuple[str, str]] = ()) -> list[str]:
    """C1b: a top-level entry the published tip lacks needs naming (`--new-top`); first publish -> pass. Reasons
    masked."""
    if o.shared_tip is None:
        return []
    known = {entry.path for entry in _entries(o.repo, o.shared_tip, recursive=False)}
    return mask_reasons([f'C1b {name}: new top-level entry, not in the published tip; name it with --new-top {name}'
                         for name in top_level(o) if name not in known and name not in new_top], names, terms)


@lru_cache(maxsize=1)
def _skill_modules() -> None:
    """Once: the sessions skill folder last on sys.path (nothing already importable is shadowed), so the scanner and
    its siblings import each other by name."""
    folder = str(SCANNER.parent)
    if folder not in sys.path:
        sys.path.append(folder)


def _skill_module(name: str) -> ModuleType:
    _skill_modules()
    try:
        return importlib.import_module(name)
    except ImportError as error:
        raise Refusal(f'cannot load {name} from {SCANNER.parent}: {error}') from error


def _scanner() -> ModuleType:
    """privacy_scan: matcher, keys, terms, masks (shipped stdlib-only, beside the hooks that run it)."""
    return _skill_module('privacy_scan')


def _prepush() -> ModuleType:
    """prepush_scan: SHARED_URL_KEY (defined there) and normalise_url."""
    return _skill_module('prepush_scan')


def _metadata() -> ModuleType:
    """privacy_metadata (j277 Task 11: D19 fields); loaded only when called."""
    return _skill_module('privacy_metadata')


def _terminal_gate() -> Callable[[Mapping[str, str]], None]:
    """Plan P5: sessions_directory._terminal_only (a session's variable, or a Claude Code or Pi process above, ->
    refused), its refusal raised as ours; loaded only when called (`--config-changed`)."""
    directory = _skill_module('sessions_directory')

    def gate(env: Mapping[str, str]) -> None:
        try:
            directory._terminal_only(env)
        except directory.Refusal as refusal:
            raise Refusal(f'Refused: --config-changed runs only from your own terminal. {refusal}') from refusal
    return gate


def _kind(data: bytes) -> str:
    if data.startswith((b'PK\x03\x04', b'PK\x05\x06')):
        return ZIP
    if data.startswith(b'\x1f\x8b'):
        return GZIP
    return TEXT if _utf16_text(data) is not None or (b'\x00' not in data and _utf8(data)) else BINARY


def _utf8(data: bytes) -> bool:
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return True


def _utf16_text(data: bytes) -> str | None:
    """Text of a UTF-16 blob with its BOM; None otherwise. NUL inside (UTF-32) -> None: readings would miss names."""
    for bom, codec in ((b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be')):
        if data.startswith(bom):
            try:
                text = data[2:].decode(codec)
            except UnicodeDecodeError:
                return None
            return None if '\x00' in text else text
    return None


def _members(data: bytes, kind: str) -> tuple[list[tuple[str, bytes | None]], str]:
    """Archive members one level down (name, bytes; None for a folder), and the archive's state: UNREADABLE when any
    part went unread (corrupt, encrypted, unknown method, past UNPACK_LIMIT, a nested archive: content no check
    read, so no --allow-binary may clear it); else BINARY for a binary member, TEXT otherwise."""
    members: list[tuple[str, bytes | None]] = []
    budget = UNPACK_LIMIT
    try:
        if kind == GZIP:
            content = gzip.GzipFile(fileobj=io.BytesIO(data)).read(budget + 1)
            members.append(('', content))
            budget -= len(content)
        else:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        members.append((info.filename, None))
                        continue
                    with archive.open(info) as member:
                        content = member.read(budget + 1)
                    members.append((info.filename, content))
                    budget -= len(content)
                    if budget < 0:
                        break
    except Exception:  # any unpacking error (zlib.error, LZMAError, ...): never raise on content
        return members, UNREADABLE
    kinds = {_kind(content) for _, content in members if content is not None}
    if budget < 0 or kinds & {ZIP, GZIP}:
        return members, UNREADABLE
    return members, BINARY if BINARY in kinds else TEXT


@dataclass(frozen=True)
class _Lists:
    names: list[str]
    terms: dict[str, list[str]]  # kind -> entry texts (scanner.term_forms)
    every: list[str]
    keys: frozenset[str]
    matcher: object  # privacy_scan.Matcher over every (P16): built once per call
    emails: tuple[str, ...] | None = None  # D11 email check's allow list (`--repo`); None = not run (Sinter, P4)


def _lists(names: list[str], terms: list[tuple[str, str]], scanner: ModuleType,
           emails: Sequence[str] | None = None) -> _Lists:
    by_kind = scanner.term_forms(terms)
    every = list(dict.fromkeys([*names, *(name for values in by_kind.values() for name in values)]))
    return _Lists(list(names), by_kind, every, frozenset(kind for kind, _ in scanner.KEYS), scanner.matcher_of(every),
                  None if emails is None else tuple(emails))


def _has_name(hit: set[str], names: list[str]) -> bool:
    """Did the matcher hit an entry of `names` (entry texts as `every` holds them)?"""
    return not hit.isdisjoint(names)


def _findings(scanner: ModuleType, text: str, lists: _Lists) -> list[tuple[int, str]]:
    """(line, kind) per finding: a key kind, `private name` or `run-time term (<kind>)`, from each line and its
    UTF-16 readings (a line holding NULs); the entry the matcher hit tells which list it came from. With an email
    allow list: `email address` per line with an address not allowed (D11), from the same readings."""
    matcher: Any = lists.matcher
    allow = None if lists.emails is None else list(lists.emails)
    plain = '\x00' not in text  # no NUL: each line's one reading is the line itself, so the whole text reads alike
    emails = [] if allow is None or not plain else [(finding.line, finding.kind)
                                                    for finding in scanner.email_findings(text, allow)]
    if plain and not matcher.may_hit(text) and not any(key.search(text) for _, key in scanner.KEYS):
        return emails
    found: list[tuple[int, str]] = emails
    for number, line in enumerate(text.splitlines(), 1):
        readings = scanner.line_readings(line)
        if allow is not None and not plain and any(scanner.email_findings(reading, allow) for reading in readings):
            found.append((number, 'email address'))
        keys = [kind for kind, key in scanner.KEYS if any(key.search(reading) for reading in readings)]
        hit = {entry.text for reading in readings for entry in matcher.hits(reading)}
        kinds = (['private name'] if _has_name(hit, lists.names) else []) + [
            f'run-time term ({term_kind})' for term_kind, values in lists.terms.items() if _has_name(hit, values)]
        found += [(number, kind) for kind in keys + kinds]
    return found


def _text_findings(scanner: ModuleType, data: bytes, lists: _Lists, depth: int = 0) -> list[tuple[int, str]]:
    """Bytes as UTF-8 with surrogates (prepush readings add UTF-16 per line); a BOM'd UTF-16 blob decoded whole too:
    per-line readings lose alignment after some characters."""
    found = _reading_findings(scanner, _decode(data), lists, depth)
    wide = _utf16_text(data)
    return found + (_reading_findings(scanner, wide, lists, depth) if wide is not None else [])


def _reading_findings(scanner: ModuleType, text: str, lists: _Lists, depth: int) -> list[tuple[int, str]]:
    """One text reading. Each data: URI's decoded bytes scanned as a blob (findings at its line, kind + DATA_URI); a
    base64 payload that is one whole binary file masked from the word scan (publish_media), every other kept."""
    if depth >= DATA_URI_DEPTH:
        return _findings(scanner, text, lists)
    masked, decoded = media.decoded_spans(text, UNPACK_LIMIT)
    found = _findings(scanner, masked, lists)
    for item in decoded:
        inner, state = _scan_blob(scanner, item.data, lists, depth + 1)
        kinds = [kind for _, _, kind in inner] + ([ARCHIVE_UNREAD] if state == UNREADABLE else [])
        found += [(item.line, kind if kind.endswith(DATA_URI) else kind + DATA_URI) for kind in kinds]
    return found


def _shown(text: str, scanner: ModuleType, lists: _Lists) -> str:
    """A reason fit to print or relay: names, terms and keys masked (`***`); undecodable bytes replaced."""
    return str(scanner.mask_path(text, lists.matcher))


def mask_reasons(reasons: Sequence[str], names: Sequence[str] = (),
                 terms: Sequence[tuple[str, str]] = ()) -> list[str]:
    """The one mask every check's reasons pass through: names and run-time terms (C2's readings) and keys -> `***`.
    Keys are masked even with no names."""
    scanner = _scanner()
    lists = _lists(list(names), list(terms), scanner)
    return [_shown(reason, scanner, lists) for reason in reasons]


def blob_name_hits(data: bytes, names: Sequence[str]) -> tuple[list[str], bool] | None:
    """None for plain UTF-8 text with no NUL (the caller reads it); else (where one blob holds a listed name, as C2
    reads it (UTF-16 readings, zip and gzip members): `''` = the blob, `!member`, ` (unpacked)`; names masked (D20),
    whether an archive went partly unread: C2's `archive not fully readable`). pack's binaries (j261, audit M6)."""
    if _kind(data) == TEXT and b'\x00' not in data:
        return None
    scanner = _scanner()
    lists = _lists(list(names), [], scanner)
    found, state = _scan_blob(scanner, data, lists)
    kinds = [(suffix, kind.removesuffix(DATA_URI)) for suffix, _, kind in found]
    where = list(dict.fromkeys(_shown(suffix, scanner, lists) for suffix, kind in kinds if kind == 'private name'))
    return where, state == UNREADABLE or any(kind in (ARCHIVE_UNREAD, IMAGE_UNREAD) for _, kind in kinds)


BlobScan = tuple[list[tuple[str, int | None, str]], str]  # ((where suffix, line, kind) per finding, content state)


def _scan_blob(scanner: ModuleType, data: bytes, lists: _Lists, depth: int = 0) -> BlobScan:
    """What one blob's bytes yield, path-free: findings keyed by the suffix after the path, and the state (text, zip,
    gzip, other binary, unreadable archive). A PNG's text chunks too (` (PNG text)`; part unread -> IMAGE_UNREAD)."""
    found: list[tuple[str, int | None, str]] = [('', number, kind)
                                                for number, kind in _text_findings(scanner, data, lists, depth)]
    if data.startswith(media.PNG_MAGIC):
        texts, complete = media.png_text(data)
        found += [(' (PNG text)', None, kind) for _, kind in _findings(scanner, '\n'.join(texts), lists)]
        found += [] if complete else [('', None, IMAGE_UNREAD)]
    kind = state = _kind(data)
    if kind in (ZIP, GZIP):
        members, state = _members(data, kind)
        for member, content in members:
            inside = f'!{member}' if kind == ZIP else ' (unpacked)'
            if kind == ZIP:
                found += [(f'{inside} (member name)', None, found_kind)
                          for _, found_kind in _findings(scanner, member, lists)]
            if content is not None:
                found += [(inside, number, found_kind)
                          for number, found_kind in _text_findings(scanner, content, lists, depth)]
    return found, state


def content_clean(o: Outgoing, names: list[str], terms: list[tuple[str, str]], allow_binary: list[str], *,
                  binary_rule: bool = True, blob_findings: dict[str, BlobScan] | None = None,
                  emails: Sequence[str] | None = None, metadata: bool = False,
                  allow_patterns: Sequence[str] = (), note_blobs: frozenset[str] = frozenset(),
                  notes: list[str] | None = None) -> tuple[list[str], list[str]]:
    """C2 (names, run-time terms, binaries; with `emails`, an allow list, D11 addresses too) and C3 (keys) over every
    blob, path and archive member of the outgoing tree and the message. `blob_findings`: a caller's dict, blob id ->
    that blob's scan (kept across calls for one fixed names/terms/emails set): a blob already in it is neither read
    nor scanned again. Paths, message and the binary rule are always per call. `metadata` (`--repo` only, plan PF9):
    each blob's D19 fields through privacy_metadata; `allow_patterns` (privacy.json allow.binaries) allow a binary as
    `allow_binary` does and clear a D19 location too (lead ruling: the flag never does). A blob unchanged since the
    published tip, or allowed, is never `not fully checked`. `notes` given: a key in the content of a `note_blobs`
    blob goes there, masked, not to C3 (audit: the reviewed fixtures in rebuilt commits)."""
    scanner = _scanner()
    meta = _metadata() if metadata else None
    lists = _lists(names, terms, scanner, emails)
    c2: list[str] = [] if any(name[:1] != '-' for name in names) else ['C2 no private-names list']
    c3: list[str] = []
    cache: dict[str, BlobScan] = {} if blob_findings is None else blob_findings

    noted: list[str] = []

    def add(where: str, findings: list[tuple[int | None, str]], note: bool = False) -> None:
        for number, kind in findings:
            line = f'{where}:{number}' if number is not None else where
            if kind.removesuffix(DATA_URI) in lists.keys:
                (noted if note and notes is not None else c3).append(f'C3 {line}: {kind}')
            else:
                c2.append(f'C2 {line}: {kind}')

    entries = _entries(o.repo, o.new)
    shared = {entry.path: entry.object for entry in _entries(o.repo, o.shared_tip)} if o.shared_tip else {}
    blobs = _objects(o.repo, [entry.object for entry in entries if entry.kind == 'blob' and entry.object not in cache],
                     'blob')
    for entry in entries:
        where = entry.path  # every reason masked once at the end
        add(f'{where} (path)', [(None, kind) for _, kind in _findings(scanner, entry.path, lists)])
        if entry.kind != 'blob':
            continue
        if entry.object not in cache:
            cache[entry.object] = _scan_blob(scanner, blobs[entry.object], lists)
        found, state = cache[entry.object]
        for suffix, number, kind in found:
            add(f'{where}{suffix}', [(number, kind)], note=entry.object in note_blobs)
        configured = meta is not None and meta.allowed(entry.path, allow_patterns)  # allow.binaries: also a location
        allowed = entry.path in allow_binary or configured
        if meta is not None:
            if entry.object not in blobs:  # scanned by an earlier call (blob_findings): bytes not fetched here
                blobs.update(_objects(o.repo, [entry.object], 'blob'))
            published = shared.get(entry.path) == entry.object  # on the shared tip already: not `not fully checked`
            for label, data in [(where, blobs[entry.object]), *_data_uri_images(where, blobs[entry.object])]:
                c2 += [f'C2 {reason}' for reason in meta.refusals(label, data, lists.matcher,
                                                                   allowed=allowed or published,
                                                                   location_allowed=configured, names=lists.names,
                                                                   terms=lists.terms)]
        if state == UNREADABLE:  # content no check read: refused whatever the binary rule or allow list says
            c2.append(f'C2 {where}: {ARCHIVE_UNREAD}')
        elif state == BINARY and binary_rule and shared.get(entry.path) != entry.object and not allowed:
            c2.append(f'C2 {where}: other binary, new or changed since the published tip; allow with '
                      f'--allow-binary {where}')
    add('message', list(_findings(scanner, o.message, lists)))
    if notes is not None:
        notes += list(dict.fromkeys(_shown(reason, scanner, lists) for reason in noted))
    return (list(dict.fromkeys(_shown(reason, scanner, lists) for reason in c2)),
            list(dict.fromkeys(_shown(reason, scanner, lists) for reason in c3)))


def _data_uri_images(where: str, data: bytes) -> list[tuple[str, bytes]]:
    """(`path:line (data: URI)`, bytes) per decoded data: URI image in a text blob (publish_media.is_image): the
    metadata reading a binary file gets (D19)."""
    if _kind(data) != TEXT:
        return []
    readings = [_decode(data), *([wide] if (wide := _utf16_text(data)) is not None else [])]
    return [(f'{where}:{item.line}{DATA_URI}', item.data) for text in readings
            for item in media.decoded_spans(text, UNPACK_LIMIT)[1] if media.is_image(item)]


def publish_message(now: datetime, good: str) -> str:
    return f'Publish {now.astimezone(timezone.utc):%Y-%m-%d %H:%M}Z\n\n{PUBLISHED_FROM}{good}\n'


def _headers(head: bytes) -> list[tuple[str, bytes]]:
    """(name, whole line) per header; continuation lines (a leading space) belong to the one before."""
    return [(line.split(b' ', 1)[0].decode('ascii', 'replace'), line)
            for line in head.split(b'\n') if line and not line.startswith(b' ')]


def identity_exact(o: Outgoing, *, names: Sequence[str] = (), terms: Sequence[tuple[str, str]] = ()) -> list[str]:
    """C5: the raw commit object is exactly tree, parent (shared tip, if any), author and committer as the publish
    identity at `now` +0000, blank line, the publish message: no gpgsig, encoding or other header. Reasons masked."""
    return mask_reasons(_identity_reasons(o), names, terms)


def _identity_reasons(o: Outgoing) -> list[str]:
    if o.now.tzinfo is None or o.now.utcoffset() != timedelta(0):
        return ['C5 now: not an aware UTC time']
    if not FULL_HASH.fullmatch(o.good):
        return ['C5 good: not a full hash']
    if o.shared_tip is not None and not FULL_HASH.fullmatch(o.shared_tip):
        return ['C5 published tip: not a full hash']  # a ref name here would only ever fail as "parent line differs"
    message = publish_message(o.now, o.good)
    reasons = [] if o.message == message else ['C5 message: not the publish message for now and good']
    raw = _raw_commit(o.repo, o.new)
    head, _, body = raw.partition(b'\n\n')
    actual = _headers(head)
    tree = actual[0][1][5:].decode('ascii', 'replace') if actual and actual[0][0] == 'tree' else ''
    person = f'{o.identity} {int(o.now.timestamp())} +0000'
    lines = [f'tree {tree}', *([f'parent {o.shared_tip}'] if o.shared_tip else []), f'author {person}',
             f'committer {person}']
    expected = ('\n'.join(lines) + '\n\n' + message).encode('utf-8')
    if raw == expected:
        return reasons
    where = f'C5 commit {o.new}'
    wanted = [(line.split(' ', 1)[0], line.encode('utf-8')) for line in lines]
    for name, line in wanted:
        found = [whole for label, whole in actual if label == name]
        if not found:
            reasons.append(f'{where}: {name} line missing')
        elif found[0] != line:
            reasons.append(f'{where}: {name} line differs from the expected')
    names = [name for name, _ in wanted]
    for label, _ in actual:
        if label in names:
            names.remove(label)
        else:
            reasons.append(f'{where}: extra header {label if re.fullmatch(r"[a-z-]+", label) else "(unnamed)"}')
    if body != message.encode('utf-8'):
        reasons.append(f'{where}: message differs from the expected')
    return reasons or [f'{where}: raw object differs from the expected bytes']


def reach_only_publish(o: Outgoing, *, names: Sequence[str] = (),
                       terms: Sequence[tuple[str, str]] = ()) -> list[str]:
    """C6: new reaches only the published tip's history plus itself, and every commit in it is a publish commit or,
    on Sinter's path only, a rebuilt one (`rebuilt_commits`). Reasons masked."""
    return mask_reasons(_reach_reasons(o), names, terms)


def _reach_reasons(o: Outgoing) -> list[str]:
    new = _decode(run_git(o.repo, 'rev-parse', '--verify', f'{_revision(o.new)}^{{commit}}')).strip()
    reached = _decode(run_git(o.repo, 'rev-list', new, '--')).split()
    before = _decode(run_git(o.repo, 'rev-list', _revision(o.shared_tip), '--')).split() if o.shared_tip else []
    expected = set(before) | {new}
    reasons = [f'C6 commit {commit}: reachable from new, not from the published tip'
               for commit in reached if commit not in expected]
    reasons += [f"C6 commit {commit}: in the published tip's history, not reachable from new"
                for commit in before if commit not in set(reached)]
    rebuilt = rebuilt_commits(o.repo, o.shared_tip) if o.sinter_path else frozenset()
    raws = _objects(o.repo, [commit for commit in reached if commit not in rebuilt], 'commit')
    reasons += [f'C6 commit {commit}: not a publish commit' for commit in reached
                if commit not in rebuilt and not publish_identity_ok(o.repo, raws[commit], o.identity)]
    return reasons


def tip_is_publish(repo: Path, tip: str | None, *, names: Sequence[str] = (),
                   terms: Sequence[tuple[str, str]] = (), identity: str = IDENTITY, sinter_path: bool = False
                   ) -> list[str]:
    """C7: the published tip, when there is one, is a publish commit (made by `identity`) or, on Sinter's path only,
    exactly REBUILT_TIP. Reasons masked."""
    if tip is None or (sinter_path and tip == REBUILT_TIP and tip in rebuilt_commits(repo, tip)) \
            or is_publish_commit(repo, tip, identity):
        return []
    return mask_reasons([f'C7 published tip {tip}: not a publish commit'], names, terms)


def run_time_terms(env: Mapping[str, str], repo: Path, urls: list[str], *, sinter_path: bool = False
                   ) -> list[tuple[str, str]]:
    """C2's run-time terms as (kind, text): the scanner's, URL owners included (publish only), minus the publish
    identity: former always, current on Sinter's path only (`--repo` as before) (a value dropped there
    never hid another: the scanner dedupes by kind and value).
    A git failure -> Refusal."""
    scanner = _scanner()
    public = FORMER_PUBLIC_TERMS | (PUBLIC_TERMS if sinter_path else frozenset())
    try:
        terms = scanner.run_time_terms(env, repo, urls, owner_terms=True)
    except scanner.ScanFailed as error:
        raise Refusal(str(error)) from error
    return [(kind, value) for kind, value in terms if value.lower() not in public]
