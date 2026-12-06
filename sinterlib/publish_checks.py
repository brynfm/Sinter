"""j205 D4/D5 (spec docs/2026-11-27-two-repos-spec.md): the outgoing tree of a publish (good minus the
publish-ignore paths) and the checks that must all pass before `sinter.py publish` pushes it to the shared repo.
Shared history is fast-forward only, so a leak is permanent: every check fails closed. A check returns reasons
(`C<n> <where>: <what>`, empty = pass), never the name or key found, and never raises on content; a git failure is a
Refusal with git's first stderr line. Index work uses a temp GIT_INDEX_FILE only: home index and work tree untouched."""
from __future__ import annotations

import gzip
import importlib.util
import io
import os
import re
import socket
import subprocess
import tempfile
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import ModuleType

from sinterlib.config import Refusal
from sinterlib.old_names import OLD_PUBLIC_TERMS, OLD_PUBLISH_PERSON

IDENTITY = 'Sinter <sinter@example.invalid>'
PUBLISHED_FROM = 'Published-from: '
ATTRIBUTE = 'publish-ignore'
SCANNER = Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill' / 'prepush_scan.py'
UNPACK_LIMIT = 256 * 1024 * 1024  # bytes unpacked from one archive; past it -> other binary, no unbounded read
FULL_HASH = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
PUBLISH_PERSON = re.compile(rb'Sinter <sinter@example\.invalid> [0-9]+ \+0000')
PUBLISHED_LINE = re.compile(rb'Published-from: [0-9a-f]{40}')
# Last commit before the rename (set at rebase). Publish commits made under the old identity are genuine only when
# their Published-from source is this commit or an ancestor; None -> the old identity is refused (fails closed).
PRE_SINTER_COMMIT: str | None = '09e36a6e21324ed0fdef0b8ce76ea2d16ba4be56'
# Inherited variables that would point git at another repo, index, object store or attribute source.
DROPPED_VARIABLES = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
                     'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_ATTR_SOURCE', 'GIT_EXTERNAL_DIFF'}
# The temp index stays one plain file: no split index, untracked cache, fsmonitor or sparse index.
INDEX_CONFIGS = ('core.splitIndex=false', 'core.untrackedCache=false', 'core.fsmonitor=false', 'index.sparse=false')
PUBLIC_TERMS = {'sinter', 'sinter@example.invalid'}  # the publish identity: in every shared commit by design
FORMER_PUBLIC_TERMS = OLD_PUBLIC_TERMS  # the old publish identity: still in every shared commit from before
TEXT, ZIP, GZIP, BINARY, UNREADABLE = 'text', 'zip', 'gzip', 'other binary', 'unreadable archive'
COLLEAGUE_DOCS = frozenset({'docs/macos-clone.md', 'docs/linux-team-sandbox.md'})  # the -publish-ignore paths
# Owner-docs areas (root .gitattributes marks them): a path here, outside COLLEAGUE_DOCS, not ignored -> refuse.
# A guard only: the exclusion list stays .gitattributes alone.
OWNER_DOCS = re.compile(r'(?:docs|skills/[^/]+/docs|mods/docs)(?:/|$)')
# Mail hosts anyone uses, and reserved names (RFC 2606): their domain says nothing about the owner.
PUBLIC_MAIL_HOSTS = frozenset({'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com',
                               'yahoo.com', 'icloud.com', 'me.com', 'mac.com', 'aol.com', 'proton.me',
                               'protonmail.com', 'pm.me', 'gmx.com', 'gmx.net', 'gmx.de', 'web.de', 'mail.com',
                               'yandex.com', 'yandex.ru', 'zoho.com', 'fastmail.com', 'hey.com',
                               'users.noreply.github.com', 'example.com', 'example.net', 'example.org'})
RESERVED_SUFFIXES = ('.invalid', '.example', '.test', '.localhost')


@dataclass(frozen=True)
class Outgoing:
    """One publish's inputs. new, good, shared_tip: full commit hashes (shared_tip None on the first publish)."""
    repo: Path
    new: str
    good: str
    shared_tip: str | None
    ignored: frozenset[str]
    message: str
    now: datetime


@dataclass(frozen=True)
class Entry:
    mode: str
    kind: str
    object: str
    path: str


def run_git(repo: Path, *args: str, stdin: bytes | None = None, ok: tuple[int, ...] = (0,),
            configs: tuple[str, ...] = (), extra_env: Mapping[str, str] | None = None) -> bytes:
    """A local git call as bytes; replace refs off (a stand-in object would be scanned in place of the one pushed);
    exit outside `ok` -> Refusal with git's first stderr line."""
    env = {key: value for key, value in os.environ.items() if key.upper() not in DROPPED_VARIABLES}
    env['GIT_NO_REPLACE_OBJECTS'] = '1'
    env.update(extra_env or {})
    command = ['git', *(part for config in configs for part in ('-c', config)), *args]
    try:
        done = subprocess.run(command, cwd=repo, input=stdin, capture_output=True, env=env)
    except OSError as error:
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


def _local_attributes_guard(repo: Path) -> None:
    """`info/attributes` outranks good's .gitattributes and cannot be switched off: naming publish-ignore -> refuse."""
    path = Path(_decode(run_git(repo, 'rev-parse', '--git-path', 'info/attributes')).strip())
    path = path if path.is_absolute() else repo / path
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return
    except OSError as error:
        raise Refusal(f'cannot read {path}: {error}') from error
    if ATTRIBUTE.encode() in data:
        raise Refusal(f'{path} (info/attributes) names {ATTRIBUTE}: only good\'s .gitattributes decides what publishes')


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


def _attributes_guard(repo: Path, staged: dict[str, tuple[str, str]]) -> None:
    """Root .gitattributes stays the one exclusion source: it must be a regular file (git ignores a link one,
    so every doc would publish), and no other .gitattributes in good may name publish-ignore in any form."""
    if staged.get('.gitattributes', ('', ''))[0] != '100644':
        raise Refusal('root .gitattributes missing from good or not a regular file (mode 100644): '
                      'nothing would be held back from publishing')
    others = {path: object_id for path, (_, object_id) in staged.items()
              if path != '.gitattributes' and path.rsplit('/', 1)[-1].lower() == '.gitattributes'}
    blobs = _objects(repo, list(dict.fromkeys(others.values())), 'blob') if others else {}
    for path, object_id in sorted(others.items()):
        if ATTRIBUTE.encode() in blobs[object_id]:
            raise Refusal(f'{path} names {ATTRIBUTE}: only the root .gitattributes decides what publishes')


def build_tree(repo: Path, good: str) -> tuple[str, frozenset[str]]:
    """Tree of `good` minus every path good's own .gitattributes marks publish-ignore, and those paths."""
    revision = _revision(good)
    _local_attributes_guard(repo)
    with tempfile.TemporaryDirectory(prefix='sinter-publish-') as folder:
        index = Path(folder).resolve() / 'index'
        no_attributes = Path(folder).resolve() / 'attributes'  # stands in for core.attributesFile
        no_attributes.write_bytes(b'')
        _index_git(repo, index, 'read-tree', '--no-sparse-checkout', revision)
        staged = _staged(_index_git(repo, index, 'ls-files', '-s', '-z'))
        _attributes_guard(repo, staged)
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
        unmarked = [path for path in paths
                    if OWNER_DOCS.match(path) and path not in COLLEAGUE_DOCS and path not in marked]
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


def publish_identity_ok(repo: Path, raw: bytes) -> bool:
    """A publish commit's raw bytes: author and committer both the current publish identity at +0000 (always), or
    both the old one when every Published-from source is at or before PRE_SINTER_COMMIT; and a Published-from line."""
    head, separator, message = raw.partition(b'\n\n')
    headers = head.split(b'\n')
    authors = [line[7:] for line in headers if line.startswith(b'author ')]
    committers = [line[10:] for line in headers if line.startswith(b'committer ')]
    lines = [line for line in message.split(b'\n') if PUBLISHED_LINE.fullmatch(line)]
    if not (separator and len(authors) == 1 and len(committers) == 1 and lines):
        return False
    if PUBLISH_PERSON.fullmatch(authors[0]) and PUBLISH_PERSON.fullmatch(committers[0]):
        return True
    if OLD_PUBLISH_PERSON.fullmatch(authors[0]) and OLD_PUBLISH_PERSON.fullmatch(committers[0]):
        return _source_before_boundary(repo, [line[len(PUBLISHED_FROM):] for line in lines])
    return False


def is_publish_commit(repo: Path, commit: str) -> bool:
    """Publish identity at +0000 as author and committer, and a `Published-from: <40 hex>` line."""
    return publish_identity_ok(repo, _raw_commit(repo, commit))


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
    """C1b: a top-level entry the shared tip lacks needs naming (`--new-top`); first publish -> pass. Reasons masked."""
    if o.shared_tip is None:
        return []
    known = {entry.path for entry in _entries(o.repo, o.shared_tip, recursive=False)}
    return mask_reasons([f'C1b {name}: new top-level entry, not in the shared tip; name it with --new-top {name}'
                         for name in top_level(o) if name not in known and name not in new_top], names, terms)


@lru_cache(maxsize=1)
def _scanner() -> ModuleType:
    """prepush_scan by file path (shipped stdlib-only, so not on sinterlib's import path): its readings, never a copy."""
    spec = importlib.util.spec_from_file_location('sinter_publish_prepush_scan', SCANNER)
    if spec is None or spec.loader is None:
        raise Refusal(f'cannot load {SCANNER}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    terms: dict[str, list[str]]  # kind -> scan names
    every: list[str]
    keys: frozenset[str]


def _lists(names: list[str], terms: list[tuple[str, str]], scanner: ModuleType) -> _Lists:
    by_kind: dict[str, list[str]] = {}
    for kind, value in terms:
        if value:  # 6+ chars: inside longer words too; shorter: whole word (a leading `!`/`~` -> substring, stricter)
            by_kind.setdefault(kind, []).append(f'~{value}' if len(value) >= 6 or value[0] in '!~' else value)
    every = list(dict.fromkeys([*names, *(name for values in by_kind.values() for name in values)]))
    return _Lists(list(names), by_kind, every, frozenset(kind for kind, _ in scanner.KEYS))


def _has_name(scanner: ModuleType, line: str, names: list[str]) -> bool:
    return bool(names) and any(finding.startswith('private name ') for finding in scanner.scan(line, names))


def _findings(scanner: ModuleType, text: str, lists: _Lists) -> list[tuple[int, str]]:
    """(line, kind) per finding: a key kind, `private name` or `run-time term (<kind>)`; a name hit is told apart by
    re-scanning only its line."""
    found: list[tuple[int, str]] = []
    lines: list[str] | None = None
    for finding in scanner.scan(text, lists.every):
        kind, _, number_text = finding.rpartition(' at line ')
        number = int(number_text)
        if kind != 'private name':
            found.append((number, kind))
            continue
        lines = text.splitlines() if lines is None else lines
        line = lines[number - 1]
        kinds = (['private name'] if _has_name(scanner, line, lists.names) else []) + [
            f'run-time term ({term_kind})' for term_kind, values in lists.terms.items()
            if _has_name(scanner, line, values)]
        found += [(number, kind) for kind in kinds or ['private name']]
    return found


def _text_findings(scanner: ModuleType, data: bytes, lists: _Lists) -> list[tuple[int, str]]:
    """Bytes as UTF-8 with surrogates (prepush readings add UTF-16 per line); a BOM'd UTF-16 blob decoded whole too:
    per-line readings lose alignment after some characters."""
    found = _findings(scanner, _decode(data), lists)
    wide = _utf16_text(data)
    return found + (_findings(scanner, wide, lists) if wide is not None else [])


def _shown(text: str, scanner: ModuleType, lists: _Lists) -> str:
    """A reason fit to print or relay: names, terms and keys masked (`***`); undecodable bytes replaced."""
    pattern = scanner.private_pattern(lists.every)
    shown = pattern.sub('***', text) if pattern is not None else text
    for _, key in scanner.KEYS:
        shown = key.sub('***', shown)
    return _encode(shown).decode('utf-8', 'replace')


def mask_reasons(reasons: Sequence[str], names: Sequence[str] = (),
                 terms: Sequence[tuple[str, str]] = ()) -> list[str]:
    """The one mask every check's reasons pass through: names and run-time terms (C2's readings) and keys -> `***`.
    Keys are masked even with no names."""
    scanner = _scanner()
    lists = _lists(list(names), list(terms), scanner)
    return [_shown(reason, scanner, lists) for reason in reasons]


BlobScan = tuple[list[tuple[str, int | None, str]], str]  # ((where suffix, line, kind) per finding, content state)


def _scan_blob(scanner: ModuleType, data: bytes, lists: _Lists) -> BlobScan:
    """What one blob's bytes yield, path-free: findings keyed by the suffix after the path, and the state (text, zip,
    gzip, other binary, unreadable archive)."""
    found: list[tuple[str, int | None, str]] = [('', number, kind)
                                                for number, kind in _text_findings(scanner, data, lists)]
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
                          for number, found_kind in _text_findings(scanner, content, lists)]
    return found, state


def content_clean(o: Outgoing, names: list[str], terms: list[tuple[str, str]], allow_binary: list[str], *,
                  binary_rule: bool = True, blob_findings: dict[str, BlobScan] | None = None
                  ) -> tuple[list[str], list[str]]:
    """C2 (names, run-time terms, binaries) and C3 (keys) over every blob, path and archive member of the outgoing
    tree and the message. `blob_findings`: a caller's dict, blob id -> that blob's scan (kept across calls for one
    fixed names/terms set): a blob already in it is neither read nor scanned again. Paths, message and the binary
    rule are always per call."""
    scanner = _scanner()
    lists = _lists(names, terms, scanner)
    c2: list[str] = [] if names else ['C2 no private-names list']
    c3: list[str] = []
    cache: dict[str, BlobScan] = {} if blob_findings is None else blob_findings

    def add(where: str, findings: list[tuple[int | None, str]]) -> None:
        for number, kind in findings:
            line = f'{where}:{number}' if number is not None else where
            (c3 if kind in lists.keys else c2).append(f'{"C3" if kind in lists.keys else "C2"} {line}: {kind}')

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
            add(f'{where}{suffix}', [(number, kind)])
        if state == UNREADABLE:  # content no check read: refused whatever the binary rule or allow list says
            c2.append(f'C2 {where}: archive not fully readable')
        elif (state == BINARY and binary_rule and shared.get(entry.path) != entry.object
                and entry.path not in allow_binary):
            c2.append(f'C2 {where}: other binary, new or changed since the shared tip; allow with --allow-binary {where}')
    add('message', list(_findings(scanner, o.message, lists)))
    return (list(dict.fromkeys(_shown(reason, scanner, lists) for reason in c2)),
            list(dict.fromkeys(_shown(reason, scanner, lists) for reason in c3)))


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
        return ['C5 shared tip: not a full hash']  # a ref name here would only ever fail as "parent line differs"
    message = publish_message(o.now, o.good)
    reasons = [] if o.message == message else ['C5 message: not the publish message for now and good']
    raw = _raw_commit(o.repo, o.new)
    head, _, body = raw.partition(b'\n\n')
    actual = _headers(head)
    tree = actual[0][1][5:].decode('ascii', 'replace') if actual and actual[0][0] == 'tree' else ''
    person = f'{IDENTITY} {int(o.now.timestamp())} +0000'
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
    """C6: new reaches only the shared tip's history plus itself, and every commit in it is a publish commit.
    Reasons masked."""
    return mask_reasons(_reach_reasons(o), names, terms)


def _reach_reasons(o: Outgoing) -> list[str]:
    new = _decode(run_git(o.repo, 'rev-parse', '--verify', f'{_revision(o.new)}^{{commit}}')).strip()
    reached = _decode(run_git(o.repo, 'rev-list', new, '--')).split()
    before = _decode(run_git(o.repo, 'rev-list', _revision(o.shared_tip), '--')).split() if o.shared_tip else []
    expected = set(before) | {new}
    reasons = [f'C6 commit {commit}: reachable from new, not from the shared tip'
               for commit in reached if commit not in expected]
    reasons += [f"C6 commit {commit}: in the shared tip's history, not reachable from new"
                for commit in before if commit not in set(reached)]
    raws = _objects(o.repo, reached, 'commit')
    reasons += [f'C6 commit {commit}: not a publish commit' for commit in reached if not publish_identity_ok(o.repo, raws[commit])]
    return reasons


def tip_is_publish(repo: Path, tip: str | None, *, names: Sequence[str] = (),
                   terms: Sequence[tuple[str, str]] = ()) -> list[str]:
    """C7: the shared tip, when there is one, is a publish commit. Reasons masked."""
    if tip is None or is_publish_commit(repo, tip):
        return []
    return mask_reasons([f'C7 shared tip {tip}: not a publish commit'], names, terms)


def _global_config(repo: Path, key: str) -> list[str]:
    out = run_git(repo, 'config', '--global', '--includes', '--get-all', key, ok=(0, 1))
    return [line.strip() for line in _decode(out).splitlines()]


def _url_owner(normalised: str) -> str:
    """The owner login of a host URL (`github.com/<owner>/<repo>`); none for a local path."""
    parts = normalised.split('/')
    host_like = re.fullmatch(r'[a-z0-9.-]+\.[a-z0-9-]+(:[0-9]+)?', parts[0]) is not None
    return parts[1] if host_like and len(parts) >= 3 else ''


def run_time_terms(env: Mapping[str, str], repo: Path, urls: list[str]) -> list[tuple[str, str]]:
    """C2's run-time terms as (kind, text): this machine's user, host, home (both slash forms), global git name,
    email and the email's domain (not a public mail host), each URL and its owner. Empty values and the publish
    identity dropped."""
    scanner = _scanner()
    found: list[tuple[str, str]] = []
    backslash = chr(92)

    def add(kind: str, value: str) -> None:
        value = value.strip()
        if value and value.lower() not in PUBLIC_TERMS | FORMER_PUBLIC_TERMS and (kind, value.lower()) not in {
                (known, text.lower()) for known, text in found}:
            found.append((kind, value))

    for key in ('USERNAME', 'USER'):
        add('user name', env.get(key, ''))
    for key in ('COMPUTERNAME', 'HOSTNAME'):
        add('host name', env.get(key, ''))
    add('host name', socket.gethostname())  # HOSTNAME is seldom exported on Linux
    for key in ('USERPROFILE', 'HOME'):
        home = env.get(key, '').rstrip('/' + backslash)
        if home and not re.fullmatch(r'[A-Za-z]:', home):  # a bare root or drive is no one's home
            add('home path', home.replace(backslash, '/'))
            add('home path', home.replace('/', backslash))
    for value in _global_config(repo, 'user.name'):
        add('git name', value)
    for value in _global_config(repo, 'user.email'):
        add('git email', value)
        domain = value.strip().rpartition('@')[2].lower()
        if '@' in value and domain not in PUBLIC_MAIL_HOSTS and not domain.endswith(RESERVED_SUFFIXES):
            add('git email domain', domain)  # the domain alone (a work domain) is the owner's too
    for url in urls:
        normalised = scanner.normalise_url(url)
        add('url', normalised)
        add('url owner', _url_owner(normalised))
    return found
