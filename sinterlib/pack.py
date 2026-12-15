"""sinter.py pack (j786 D2): a zip of Sinter's HEAD for a colleague, `Sinter/` inside, with VERSION (`<sha> <date>`).

Shipped paths = the archive's set: `.gitattributes` export-ignore leaves out the owner's docs and every test. Refused
while a shipped path has uncommitted changes (the zip is HEAD, so it would not be what the folder holds);
`machine.local.json`, a machine's own list, never counts."""
import os
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sinterlib import process, publish_checks
from sinterlib.config import Refusal, posix

GIT_TIMEOUT_S = 120  # an archive of the whole repo; local only
PREFIX = 'Sinter/'
NEVER_SHIPPED = ('machine.local.json',)  # also export-ignore in .gitattributes, if it were ever committed
PRIVATE_NAMES = 'private-names.local.txt'  # the owner's, gitignored: a list in git would leak what it guards


@dataclass
class _Done:
    returncode: int
    stdout: str
    stderr: str


def _git(sinter: Path, *args: str, stdin: str | None = None) -> _Done:
    ran = process.run_bounded(['git', '-C', str(sinter), *args], timeout=GIT_TIMEOUT_S,
                              env={**os.environ, **process.NO_PROMPT_ENV}, stdin_text=stdin)
    if ran is None:
        return _Done(-1, '', f'git did not run, or ran past {GIT_TIMEOUT_S} s')
    return _Done(ran.code, ran.out, ran.err)


def _inside(path: Path, folder: Path) -> bool:
    path, folder = path.resolve(), folder.resolve()
    return path == folder or folder in path.parents


def _changed(sinter: Path) -> list[str]:
    """Every path with an uncommitted change: staged, unstaged, deleted, untracked (not gitignored); both sides of
    a rename."""
    done = _git(sinter, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if done.returncode != 0:
        raise Refusal(f'git status failed in {posix(sinter)}: {done.stderr.strip()}')
    fields = done.stdout.split('\0')
    paths, index = [], 0
    while index < len(fields):
        field = fields[index]
        index += 1
        if len(field) < 4:
            continue
        paths.append(field[3:])
        if field[0] in 'RC':  # the next field is the rename's old path
            paths.append(fields[index])
            index += 1
    return paths


def _set_paths(sinter: Path, paths: list[str], attribute: str) -> set[str]:
    """The paths whose `attribute` is set."""
    if not paths:
        return set()
    done = _git(sinter, 'check-attr', '--stdin', '-z', attribute, stdin='\0'.join(paths) + '\0')
    if done.returncode != 0:
        raise Refusal(f'git check-attr failed in {posix(sinter)}: {done.stderr.strip()}')
    fields = done.stdout.split('\0')
    return {fields[index] for index in range(0, len(fields) - 2, 3) if fields[index + 2] == 'set'}


def _shipped(sinter: Path, paths: list[str]) -> list[str]:
    """The paths export-ignore does not leave out of the archive."""
    ignored = _set_paths(sinter, paths, 'export-ignore')
    return [path for path in paths if path not in ignored]


def _dirty(sinter: Path) -> list[str]:
    return sorted(path for path in _shipped(sinter, _changed(sinter)) if path not in NEVER_SHIPPED)


def _common_dir(sinter: Path) -> Path | None:
    """The git common dir, absolute; git < 2.31 lacks --path-format and echoes the flag back (exit 0): the relative
    form, joined to the folder."""
    first = _git(sinter, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    value = first.stdout.strip() if first.returncode == 0 else ''
    if value and '\n' not in value and not value.startswith('-') and os.path.isabs(value):
        return Path(value)
    second = _git(sinter, 'rev-parse', '--git-common-dir')
    value = second.stdout.strip() if second.returncode == 0 else ''
    if not value or '\n' in value or value.startswith('-'):
        return None
    return Path(value) if os.path.isabs(value) else sinter / value


def names_file(sinter: Path) -> Path:
    """The list's path: the folder's own when present, else a linked worktree's main checkout's (gitignored, so a
    worktree has none); any git failure -> the folder's."""
    own = sinter / PRIVATE_NAMES
    if own.exists():
        return own
    common = _common_dir(sinter)
    if common is None or common.name != '.git':
        return own
    return common.parent / PRIVATE_NAMES


def _names(sinter: Path) -> list[str]:
    """The owner's list: one a line, `name` or `name = what text says instead`; `#` a comment."""
    try:
        lines = names_file(sinter).read_text(encoding='utf-8-sig').splitlines()  # a BOM is no name's part
    except OSError:
        return []
    names = (line.split('#', 1)[0].split('=', 1)[0].strip() for line in lines)
    return [name for name in names if name]


def private_pattern(names: list[str]) -> re.Pattern:
    """`name`: any case, whole word. `!name`: exact case, whole word. `~name`: any case, inside a longer word too: a
    whole-word match alone missed a project's name in `<name>Only`."""
    def part(name: str) -> str:
        if name.startswith('~'):
            return f'(?i:{re.escape(name[1:])})'
        if name.startswith('!'):
            return rf'(?<!\w){re.escape(name[1:])}(?!\w)'
        return rf'(?<!\w)(?i:{re.escape(name)})(?!\w)'
    return re.compile('|'.join(part(name) for name in names))


def unchecked_note(sinter: Path) -> list[str]:
    """A missing list turns the private-name guard off: say so (not a refusal: a colleague's clone has no list)."""
    return [] if _names(sinter) else [f'Private names not checked: no {PRIVATE_NAMES}.']


def private_hits(sinter: Path, unchecked: list[str] | None = None) -> list[str]:
    """`path: private name` for each tracked file holding a listed name (j7; never the name itself): a clone holds
    them all, so export-ignore is no shelter. A binary or archive is read as publish reads it
    (publish_checks.blob_name_hits; j261, audit M6), its hit `path!member: private name`. `unchecked` (a caller's list)
    gets `path: archive not fully readable` per archive publish cannot read whole: no refusal here, publish gates.
    Paths marked publish-ignore (docs/, never published; spec D7) are skipped: the private repo may name names there."""
    names = _names(sinter)
    if not names:
        return []
    listed = _git(sinter, 'ls-files', '-z')
    if listed.returncode != 0:
        raise Refusal(f'git ls-files failed in {posix(sinter)}: {listed.stderr.strip()}')
    pattern = private_pattern(names)
    tracked = [path for path in listed.stdout.split('\0') if path]
    unpublished = _set_paths(sinter, tracked, 'publish-ignore')
    hits = []
    for path in sorted(path for path in tracked if path not in unpublished):
        try:
            raw = (sinter / path).read_bytes()
        except OSError:
            continue
        binary = publish_checks.blob_name_hits(raw, names)
        if binary is not None:
            where, unread = binary
            hits += [f'{path}{each}: private name' for each in where]
            if unread and unchecked is not None:
                unchecked.append(f'{path}: archive not fully readable')
            continue
        if pattern.search(raw.decode('utf-8', 'replace')):
            hits.append(f'{path}: private name')
    return hits


def shown_paths(paths: list[str]) -> str:
    return ', '.join(paths[:10]) + (f' and {len(paths) - 10} more' if len(paths) > 10 else '')


def install_dirty(sinter: Path) -> list[str]:
    """What install would send out unlike HEAD (j2). A zip has no commit to differ from; a git that cannot read this
    folder must not stop an install, which needs no git: nothing to say in both."""
    if not (sinter / '.git').exists():
        return []
    try:
        return _dirty(sinter)
    except Refusal:
        return []


def pack(sinter: Path, out_dir: Path, now: datetime) -> list[str]:
    out_dir = Path(os.path.abspath(out_dir))  # git -C resolves a relative -o against the repo, zipfile the cwd
    head = _git(sinter, 'rev-parse', '--verify', 'HEAD')
    if head.returncode != 0 or not (sinter / '.git').exists():
        raise Refusal(f'pack runs on a clone of Sinter with a commit; {posix(sinter)} is none.')
    sha = head.stdout.strip()
    dirty = _dirty(sinter)
    if dirty:
        raise Refusal(f'Shipped paths have uncommitted changes, and the zip is HEAD: commit them first ({shown_paths(dirty)}).')
    unchecked: list[str] = []
    private = private_hits(sinter, unchecked)
    if private:
        raise Refusal(f'Tracked files hold a private name ({PRIVATE_NAMES}): reword them first ({shown_paths(private)}).')
    if _inside(out_dir, sinter):  # the zip would be an untracked shipped path: the next pack would refuse
        raise Refusal(f'The zip cannot go inside the Sinter folder ({posix(out_dir)}): pass --out a folder outside it.')
    date = now.date().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f'Sinter-{date}-{sha[:7]}.zip'
    part = out_dir / f'{path.name}.part'
    try:
        done = _git(sinter, 'archive', '--format=zip', f'--prefix={PREFIX}', '-o', str(part), 'HEAD')
        if done.returncode != 0:
            raise Refusal(f'git archive failed: {done.stderr.strip()}')
        with zipfile.ZipFile(part, 'a', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f'{PREFIX}VERSION', f'{sha} {date}\n')
            names = archive.namelist()
        if f'{PREFIX}sinter.py' not in names:  # the archive is HEAD: without sinter.py it is never right
            raise Refusal(f'The archive holds no {PREFIX}sinter.py ({len(names)} entries): nothing written.')
        count = sum(1 for name in names if not name.endswith('/'))
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)  # gone after the replace; after a failure no .part is left
    lines = [f'Packed {posix(path)}: {path.stat().st_size} bytes, {count} files.']
    lines += unchecked + unchecked_note(sinter)
    return lines
