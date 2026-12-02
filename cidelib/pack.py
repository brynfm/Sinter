"""cide.py pack (j786 D2): a zip of CIDE's HEAD for a colleague, `CIDE/` inside, with VERSION (`<sha> <date>`).

Shipped paths = the archive's set: `.gitattributes` export-ignore leaves out the owner's docs and every test. Refused
while a shipped path has uncommitted changes (the zip is HEAD, so it would not be what the folder holds);
`machine.local.json`, a machine's own list, never counts."""
import os
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from cidelib import process
from cidelib.config import Refusal, posix

GIT_TIMEOUT_S = 120  # an archive of the whole repo; local only
PREFIX = 'CIDE/'
NEVER_SHIPPED = ('machine.local.json',)  # also export-ignore in .gitattributes, if it were ever committed
PRIVATE_NAMES = 'private-names.local.txt'  # the owner's, gitignored: a list in git would leak what it guards


@dataclass
class _Done:
    returncode: int
    stdout: str
    stderr: str


def _git(cide: Path, *args: str, stdin: str | None = None) -> _Done:
    ran = process.run_bounded(['git', '-C', str(cide), *args], timeout=GIT_TIMEOUT_S,
                              env={**os.environ, **process.NO_PROMPT_ENV}, stdin_text=stdin)
    if ran is None:
        return _Done(-1, '', f'git did not run, or ran past {GIT_TIMEOUT_S} s')
    return _Done(ran.code, ran.out, ran.err)


def _inside(path: Path, folder: Path) -> bool:
    path, folder = path.resolve(), folder.resolve()
    return path == folder or folder in path.parents


def _changed(cide: Path) -> list[str]:
    """Every path with an uncommitted change: staged, unstaged, deleted, untracked (not gitignored); both sides of
    a rename."""
    done = _git(cide, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if done.returncode != 0:
        raise Refusal(f'git status failed in {posix(cide)}: {done.stderr.strip()}')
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


def _set_paths(cide: Path, paths: list[str], attribute: str) -> set[str]:
    """The paths whose `attribute` is set."""
    if not paths:
        return set()
    done = _git(cide, 'check-attr', '--stdin', '-z', attribute, stdin='\0'.join(paths) + '\0')
    if done.returncode != 0:
        raise Refusal(f'git check-attr failed in {posix(cide)}: {done.stderr.strip()}')
    fields = done.stdout.split('\0')
    return {fields[index] for index in range(0, len(fields) - 2, 3) if fields[index + 2] == 'set'}


def _shipped(cide: Path, paths: list[str]) -> list[str]:
    """The paths export-ignore does not leave out of the archive."""
    ignored = _set_paths(cide, paths, 'export-ignore')
    return [path for path in paths if path not in ignored]


def _dirty(cide: Path) -> list[str]:
    return sorted(path for path in _shipped(cide, _changed(cide)) if path not in NEVER_SHIPPED)


def _common_dir(cide: Path) -> Path | None:
    """The git common dir, absolute; git < 2.31 lacks --path-format and echoes the flag back (exit 0): the relative
    form, joined to the folder."""
    first = _git(cide, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    value = first.stdout.strip() if first.returncode == 0 else ''
    if value and '\n' not in value and not value.startswith('-') and os.path.isabs(value):
        return Path(value)
    second = _git(cide, 'rev-parse', '--git-common-dir')
    value = second.stdout.strip() if second.returncode == 0 else ''
    if not value or '\n' in value or value.startswith('-'):
        return None
    return Path(value) if os.path.isabs(value) else cide / value


def names_file(cide: Path) -> Path:
    """The list's path: the folder's own when present, else a linked worktree's main checkout's (gitignored, so a
    worktree has none); any git failure -> the folder's."""
    own = cide / PRIVATE_NAMES
    if own.exists():
        return own
    common = _common_dir(cide)
    if common is None or common.name != '.git':
        return own
    return common.parent / PRIVATE_NAMES


def _names(cide: Path) -> list[str]:
    """The owner's list: one a line, `name` or `name = what text says instead`; `#` a comment."""
    try:
        lines = names_file(cide).read_text(encoding='utf-8').splitlines()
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


def unchecked_note(cide: Path) -> list[str]:
    """A missing list turns the private-name guard off: say so (not a refusal: a colleague's clone has no list)."""
    return [] if _names(cide) else [f'Private names not checked: no {PRIVATE_NAMES}.']


def private_hits(cide: Path) -> list[str]:
    """`path: name` for each tracked file holding a listed name (j7): a clone holds them all, so export-ignore is no
    shelter. Binaries skipped. Paths marked publish-ignore (docs/, never published; spec D7) are skipped: the private
    repo may name names there."""
    names = _names(cide)
    if not names:
        return []
    listed = _git(cide, 'ls-files', '-z')
    if listed.returncode != 0:
        raise Refusal(f'git ls-files failed in {posix(cide)}: {listed.stderr.strip()}')
    pattern = private_pattern(names)
    tracked = [path for path in listed.stdout.split('\0') if path]
    unpublished = _set_paths(cide, tracked, 'publish-ignore')
    hits = []
    for path in sorted(path for path in tracked if path not in unpublished):
        try:
            raw = (cide / path).read_bytes()
        except OSError:
            continue
        if b'\0' not in raw:
            found = pattern.findall(raw.decode('utf-8', 'replace'))
            hits += [f'{path}: {name}' for name in sorted({each.lower() for each in found})]
    return hits


def shown_paths(paths: list[str]) -> str:
    return ', '.join(paths[:10]) + (f' and {len(paths) - 10} more' if len(paths) > 10 else '')


def install_dirty(cide: Path) -> list[str]:
    """What install would send out unlike HEAD (j2). A zip has no commit to differ from; a git that cannot read this
    folder must not stop an install, which needs no git: nothing to say in both."""
    if not (cide / '.git').exists():
        return []
    try:
        return _dirty(cide)
    except Refusal:
        return []


def pack(cide: Path, out_dir: Path, now: datetime) -> list[str]:
    out_dir = Path(os.path.abspath(out_dir))  # git -C resolves a relative -o against the repo, zipfile the cwd
    head = _git(cide, 'rev-parse', '--verify', 'HEAD')
    if head.returncode != 0 or not (cide / '.git').exists():
        raise Refusal(f'pack runs on a clone of CIDE with a commit; {posix(cide)} is none.')
    sha = head.stdout.strip()
    dirty = _dirty(cide)
    if dirty:
        raise Refusal(f'Shipped paths have uncommitted changes, and the zip is HEAD: commit them first ({shown_paths(dirty)}).')
    private = private_hits(cide)
    if private:
        raise Refusal(f'Tracked files hold a private name ({PRIVATE_NAMES}): reword them first ({shown_paths(private)}).')
    if _inside(out_dir, cide):  # the zip would be an untracked shipped path: the next pack would refuse
        raise Refusal(f'The zip cannot go inside the CIDE folder ({posix(out_dir)}): pass --out a folder outside it.')
    date = now.date().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f'CIDE-{date}-{sha[:7]}.zip'
    part = out_dir / f'{path.name}.part'
    try:
        done = _git(cide, 'archive', '--format=zip', f'--prefix={PREFIX}', '-o', str(part), 'HEAD')
        if done.returncode != 0:
            raise Refusal(f'git archive failed: {done.stderr.strip()}')
        with zipfile.ZipFile(part, 'a', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f'{PREFIX}VERSION', f'{sha} {date}\n')
            names = archive.namelist()
        if f'{PREFIX}cide.py' not in names:  # the archive is HEAD: without cide.py it is never right
            raise Refusal(f'The archive holds no {PREFIX}cide.py ({len(names)} entries): nothing written.')
        count = sum(1 for name in names if not name.endswith('/'))
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)  # gone after the replace; after a failure no .part is left
    lines = [f'Packed {posix(path)}: {path.stat().st_size} bytes, {count} files.']
    lines += unchecked_note(cide)
    return lines
