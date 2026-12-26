"""Stand-ins for outside sources: local repositories behind an https address, archives and a stubbed `get`."""
import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from sinterlib import outside_git
from sinterlib.outside_sources import Row

HOST = 'https://git.example/'
CAPS = {'packet_tokens': 30000, 'batch_tokens': 90000, 'large_tokens': 220000, 'min_age_days': 3}
FIELDS = dict(name='x', carried='copy', channel='git', upstream=HOST + 'x', asset='', pin_file='', pin_pattern='',
              hash_pattern='', pin='', shipped=['.'], not_carried=[], red_flag_paths=[], with_packages=[], move_steps=[],
              smoke='', held_for='', seen=[], verdict='', verdict_version='', verdict_date='', last_turn='', held_since='', held_count=0, files_seen={}, places={})


def row(**more) -> Row:
    return Row(**{**{name: tuple(value) if isinstance(value, list) else value for name, value in FIELDS.items()}, **more})


def git(cwd: Path, *args: str, given: str | None = None, **env: str) -> str:
    quiet = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', **env}
    done = subprocess.run(['git', '-c', 'core.protectNTFS=false', '-c', 'user.name=u', '-c', 'user.email=u@example.com',
                           '-c', 'maintenance.auto=false', *args],  # else a commit starts git again to look for work
                          cwd=cwd, check=True, capture_output=True, env=quiet,
                          input=None if given is None else given.encode('utf-8'))  # bytes: text mode turns \n into \r\n here
    return done.stdout.decode('utf-8').strip()


_empty: tempfile.TemporaryDirectory | None = None


def _empty_repository() -> str:
    """Made by git once a process: a copy costs a tenth of the three commands."""
    global _empty
    if _empty is None:
        made = tempfile.TemporaryDirectory(prefix='outside-upstream-', ignore_cleanup_errors=True)
        git(Path(made.name), 'init', '-q', '-b', 'main', '--template=')
        git(Path(made.name), 'config', 'uploadpack.allowFilter', 'true')
        git(Path(made.name), 'config', 'uploadpack.allowAnySHA1InWant', 'true')
        _empty = made  # only once whole
    return _empty.name


class Upstreams:
    """The folder behind HOST. Only this lets git read file: addresses, and only through its own setting."""

    def __init__(self, tmp: Path, monkeypatch):
        self.folder = tmp / 'upstreams'
        self.folder.mkdir()
        monkeypatch.setattr(outside_git, 'FIXTURE_CONFIG', (
            '-c', 'protocol.file.allow=always', '-c', f'url.{self.folder.as_uri()}/.insteadOf={HOST}'))

    def repository(self, name: str = 'x') -> Path:
        path = self.folder / name
        shutil.copytree(_empty_repository(), path)
        return path


def commit(path: Path, files: dict, message: str = 'change', gone=(), **env: str) -> str:
    for name, content in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode())
    for name in gone:
        git(path, 'rm', '-q', '-r', name)
    git(path, 'add', '-A')
    git(path, 'commit', '-q', '-m', message, **env)
    head = (path / '.git' / 'HEAD').read_text(encoding='ascii').strip()
    return (path / '.git' / head.removeprefix('ref: ')).read_text(encoding='ascii').strip()  # just written, so loose


def commit_of_names(path: Path, names: list[str], mode: str = '100644') -> str:
    """A commit whose tree holds names no checkout could: written as objects, never as files."""
    blob = git(path, 'hash-object', '-w', '--stdin', given='text')
    nodes: dict = {}
    for name in names:
        node, *_ = [nodes]
        *folders, last = name.split('/')
        for folder in folders:
            node = node.setdefault(folder, {})
        node[last] = blob

    def tree(node: dict) -> str:
        entries = [f'040000 tree {tree(value)}\t{name}' if isinstance(value, dict) else
                   f'{mode} {"commit" if mode == "160000" else "blob"} {value}\t{name}' for name, value in node.items()]
        return git(path, 'mktree', '-z', given='\0'.join(entries) + '\0')
    made = git(path, 'commit-tree', '-p', 'HEAD', '-m', 'names', tree(nodes))
    git(path, 'update-ref', 'refs/heads/main', made)
    return made


def zipped(files: dict, links=(), executable=()) -> bytes:
    made = io.BytesIO()
    with zipfile.ZipFile(made, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            entry = zipfile.ZipInfo('placeholder')
            entry.filename = entry.orig_filename = name  # the constructor would turn a backslash
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = (0o120777 if name in links else 0o100755 if name in executable else 0o100644) << 16
            archive.writestr(entry, content)
    return made.getvalue()


def tgz(files: dict, links=(), executable=()) -> bytes:
    made = io.BytesIO()
    # A short name in letters outside ASCII stands in the header itself: Python's default form writes `?` there.
    shape = tarfile.DEFAULT_FORMAT if ''.join(files).isascii() else tarfile.GNU_FORMAT
    with tarfile.open(fileobj=made, mode='w:gz', format=shape, encoding='utf-8') as archive:
        for name, content in files.items():
            data = content if isinstance(content, bytes) else content.encode()
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o755 if name in executable else 0o644
            if name in links:
                entry.type, entry.linkname, entry.size = tarfile.SYMTYPE, data.decode(), 0
            archive.addfile(entry, io.BytesIO(data))
    return made.getvalue()


def sha256(data: bytes) -> str:
    return 'sha256:' + hashlib.sha256(data).hexdigest()


def sha512(data: bytes) -> str:
    return 'sha512-' + base64.b64encode(hashlib.sha512(data).digest()).decode()


class Web:
    """A `get` that knows only the addresses given to it."""

    def __init__(self, **answers):
        self.answers = answers
        self.asked: list[str] = []

    def add(self, url: str, answer) -> None:
        self.answers[url] = answer if isinstance(answer, bytes) else json.dumps(answer).encode()

    def __call__(self, url: str) -> bytes:
        self.asked.append(url)
        if url not in self.answers:
            raise OSError(f'no answer for {url}')
        return self.answers[url]


RELEASES = 'https://api.github.com/repos/o/r/releases?per_page=100'


def release(web: Web, versions: dict[str, tuple[str, bytes]], digest: bool = True, **more) -> None:
    """GitHub's answers for o/r: version -> (publication time, x.zip)."""
    listed = []
    for version, (time, data) in versions.items():
        about = {'tag_name': version, 'published_at': time, 'draft': False, 'prerelease': False, 'body': f'notes of {version}',
                 'assets': [{'name': 'x.zip', 'digest': sha256(data) if digest else None}]}
        listed.append({**about, **more.get(version, {})})
        web.add(f'https://github.com/o/r/releases/download/{version}/x.zip', data)
    web.add(RELEASES, listed)
    web.add('https://api.github.com/repos/o/r', {'full_name': 'o/r'})


def npm(web: Web, name: str, versions: dict[str, tuple[str, dict, dict]], latest: str, by: dict | None = None,
        scripts: dict | None = None) -> None:
    """The registry's record: version -> (publication time, files, dependencies). `by`: version -> its `_npmUser`."""
    record = {'dist-tags': {'latest': latest}, 'versions': {}, 'time': {}}
    for version, (time, files, wants) in versions.items():
        own = json.dumps({'name': name, 'version': version, 'dependencies': wants, **({'scripts': scripts} if scripts else {})})
        data = tgz({'package/package.json': own, **{f'package/{path}': content for path, content in files.items()}})
        address = f'https://registry.npmjs.org/{name}/-/{name.rsplit("/", 1)[-1]}-{version}.tgz'
        record['versions'][version] = {'dependencies': wants, 'dist': {'integrity': sha512(data), 'tarball': address},
                                       **({'_npmUser': by[version]} if by and version in by else {})}
        record['time'][version] = time
        web.add(address, data)
        web.add(f'https://registry.npmjs.org/{name.replace("/", "%2F")}/{version}', record['versions'][version])
    web.add(f'https://registry.npmjs.org/{name.replace("/", "%2F")}', record)
