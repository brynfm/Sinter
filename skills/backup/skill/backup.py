"""The backup skill's reads (spec Sinter docs/2026-10-21-backup-role-design.md D3, D5). Reads only; writes nothing.

  backup.py discover   this machine's candidate backup resources, the project's git state, and what to ask the user
  backup.py check      the project's docs/backup.md record block against what exists: a report, never a gate
  backup.py where      the machine record's path (SINTER_BACKUP_MACHINE, else <data folder>/backup-machine.md:
                       ~/.claude/sinter, or ~/.gemini/sinter inside an Antigravity plugin)

Each finder is a function of its inputs (environment, paths, command output), so every OS's finder is tested on fake
trees on any OS. A finder that could not look says UNREADABLE: never the same as finding nothing. Never a client's
config, account or credential file: folder presence and a client's own listing command only."""
from __future__ import annotations

import argparse
import dataclasses
import fnmatch
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path

import git_start

# Windows: a git.exe in the starting folder must not run in place of git; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE = 2, 3, 4  # GetDriveTypeW
NETWORK_FS = {'nfs', 'nfs4', 'cifs', 'smb3', 'smbfs', 'sshfs', 'fuse.sshfs', 'fuse.rclone', 'davfs', 'fuse.davfs2'}
HOST_FS = {'9p', 'drvfs', 'v9fs'}  # WSL: the Windows machine's own disks
RESTORE_PROOF_DAYS = 90  # a restore proof older than this is a finding (spec Q2: the user's to change)
LIST_TIMEOUT_SECONDS = 10.0  # a destination not listed within this is unreachable: a disconnected share blocks 30 s+
COMMAND_TIMEOUT_SECONDS = 30
UNKNOWN = 'same machine: unknown'  # discover cannot tell a disk's physical place: the user confirms it (D3)
Runner = Callable[[Sequence[str]], tuple[int, str]]


@dataclasses.dataclass(frozen=True)
class Candidate:
    kind: str  # cloud, drive, removable, share, host disk, machine backup, git remote
    path: str
    evidence: str

    def line(self) -> str:
        return f'{self.kind}\t{self.path}\t{self.evidence}'


@dataclasses.dataclass(frozen=True)
class Ask:
    text: str

    def line(self) -> str:
        return f'ASK\t{self.text}'


@dataclasses.dataclass(frozen=True)
class Unreadable:
    what: str
    why: str

    def line(self) -> str:
        return f'UNREADABLE\t{self.what}\t{self.why}'


Found = Candidate | Ask | Unreadable


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read
ENV_PREFIX = 'SINTER_'
OLD_ENV_PREFIX = 'CIDE_'  # reader: a setting an old install's user set by hand keeps working
_NOTED_OLD_ENV: set[str] = set()  # old names already reported on stderr in this process


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def env_value(env: Mapping[str, str], suffix: str, prefix: str = ENV_PREFIX, old: str = OLD_ENV_PREFIX) -> str | None:
    """A setting a person sets by hand: `prefix`+`suffix`, else an old install's `old`+`suffix` (one stderr line per
    process per name). Runner-internal and test-only names are read directly, never through here."""
    def find(name: str) -> str | None:
        if name in env:
            return env[name]
        if os.name == 'nt':  # Windows names are case-insensitive; a plain dict may hold `Path` for `PATH`
            for key, found in env.items():
                if key.upper() == name.upper():
                    return found
        return None

    value = find(prefix + suffix)
    if value is not None or old == prefix:
        return value
    value = find(old + suffix)
    if value is not None and old + suffix not in _NOTED_OLD_ENV:
        _NOTED_OLD_ENV.add(old + suffix)
        print(f'{old}{suffix} is the old name of {prefix}{suffix}: set {prefix}{suffix} instead.', file=sys.stderr)
    return value


def antigravity_data_dir(here: Path | None = None) -> Path | None:
    """Sinter's data folder when this script runs inside an Antigravity plugin
    (<home>/.gemini/config/plugins/sinter/skills/<skill>/<script>): <home>/.gemini/sinter; else None (a Claude install).
    Absolute, never resolved: a linked skills folder must not hide the layout. Copied into every script that needs
    it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    here = Path(__file__).absolute() if here is None else here
    if len(here.parents) < 6:
        return None
    if tuple(here.parents[index].name for index in range(1, 6)) == ('skills', 'sinter', 'plugins', 'config', '.gemini'):
        return state_dir(here.parents[5])
    return None


def has_record(folder: Path) -> bool:
    """Whether config folder `folder` holds an install record: `sinter`'s, or an old install's in `cide` until the state
    move marked it left. Unreadable, or a link whose target is away -> OSError: never read as "no record", which would
    move the root."""
    def there(*parts: str) -> bool:
        try:
            os.stat(folder.joinpath(*parts))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    if there('sinter', 'installed.json') or (there('cide', 'installed.json') and not there('sinter', '.migrated')):
        return True
    if os.path.lexists(folder) and not os.path.exists(folder):
        raise OSError(f'{folder} is a link whose target cannot be reached')
    return False


def account_folders(home: Path) -> list[Path]:
    """Each account's `.claude-<name>` in the home folder with a record, by name. Lists it; unreadable -> OSError."""
    names = sorted(name for name in os.listdir(home) if os.path.normcase(name).startswith('.claude-'))
    return [home / name for name in names if has_record(home / name)]


def own_root(home: Path) -> Path | None:
    """Home's `.sinter` when Sinter is recorded there and in no Claude folder, else None."""
    own = home / '.sinter'
    return own if config_root({}, home) == own else None


def config_root(env: Mapping[str, str], home: Path | None = None) -> Path:
    """The folder Sinter works from: CLAUDE_CONFIG_DIR; home's `.sinter` when only it has a record; else home's
    `.claude`, also when an account's `.claude-<name>` has a record (it may be a hand copy: never picked here) or a
    folder is unreadable. Copied into every script that runs alone (source: sinterlib/roots.py);
    tests/test_sinter_data_dir.py keeps the copies equal."""
    value = env.get('CLAUDE_CONFIG_DIR')
    if value is None and os.name == 'nt' and env is not os.environ:  # a plain dict may hold the name in another case
        value = next((found for name, found in env.items() if name.upper() == 'CLAUDE_CONFIG_DIR'), None)
    if value:
        return Path(value)
    home = Path.home() if home is None else home
    claude, own = home / '.claude', home / '.sinter'
    try:  # the home folder is listed last: only a machine with an own record pays for it
        alone = not has_record(claude) and has_record(own) and not account_folders(home)
    except OSError:
        return claude
    return own if alone else claude


def machine_record_path(env: Mapping[str, str] | None = None) -> Path:
    """The machine record (D2): machine-local, never in a repository."""
    env = os.environ if env is None else env
    chosen = env_value(env, 'BACKUP_MACHINE')
    if chosen:
        return Path(chosen)
    home = Path.home()  # machine-wide: `~/.claude` whatever account runs, unless Sinter is only in its own folder
    own = None if env.get('CLAUDE_CONFIG_DIR') else own_root(home)  # a named folder may be Claude's in any place
    return (antigravity_data_dir() or state_dir(own or home / '.claude')) / 'backup-machine.md'


# ---- finders ---------------------------------------------------------------------------------------------------------

def _drive_key(path: Path | str) -> str:
    return os.path.normcase(str(path)).rstrip('\\/')


def windows_resources(env: Mapping[str, str], home: Path, drives: list[tuple[Path, int]] | None,
                      skip: Iterable[Path]) -> list[Found]:
    """Drive letters by type (None: the list could not be read), Google Drive for desktop (streamed: a drive whose
    root holds `My Drive`; mirrored: ~/My Drive), OneDrive, iCloud Drive, Dropbox. `skip`: the system and project
    drives."""
    found: list[Found] = []
    skipped = {_drive_key(path) for path in skip}
    if drives is None:
        found.append(Unreadable('drive letters', 'the drive list could not be read'))
    for root, kind in drives or []:
        if _drive_key(root) in skipped:
            continue
        if kind == DRIVE_REMOTE:  # never touched: a disconnected share blocks
            found.append(Candidate('share', str(root), f'network drive; {UNKNOWN}'))
            continue
        if kind not in (DRIVE_FIXED, DRIVE_REMOVABLE) or not os.path.exists(root):  # a card reader with no card
            continue
        if (root / 'My Drive').is_dir():
            found.append(Candidate('cloud', str(root / 'My Drive'), 'Google Drive for desktop (streamed); whose: ask'))
        elif kind == DRIVE_REMOVABLE:
            found.append(Candidate('removable', str(root), f'removable drive; {UNKNOWN}'))
        else:
            found.append(Candidate('drive', str(root), f'fixed drive (a USB disk can read as fixed); {UNKNOWN}'))
    if (home / 'My Drive').is_dir():
        found.append(Candidate('cloud', str(home / 'My Drive'), 'Google Drive for desktop (mirrored); whose: ask'))
    seen: set[str] = set()
    for name in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial'):
        value = env.get(name)
        if value and _drive_key(value) not in seen and Path(value).is_dir():
            seen.add(_drive_key(value))
            found.append(Candidate('cloud', value, f'OneDrive ({name}); whose: ask'))
    if (home / 'iCloudDrive').is_dir():
        found.append(Candidate('cloud', str(home / 'iCloudDrive'), 'iCloud Drive; whose: ask'))
    if (home / 'Dropbox').is_dir():
        found.append(Candidate('cloud', str(home / 'Dropbox'), 'Dropbox; whose: ask'))
    elif env.get('LOCALAPPDATA') and (Path(env['LOCALAPPDATA']) / 'Dropbox').is_dir():
        found.append(Ask('Dropbox is installed but its folder is not at ~/Dropbox: where is it, and is it yours to '
                         'use?'))
    found.append(Ask('Unmapped network shares (\\\\server\\share) cannot be seen: does this machine copy to one?'))
    return found


def _time_machine(text: str | None) -> list[Found]:
    if text is None:
        return [Unreadable('Time Machine', 'tmutil refused or is absent')]
    found: list[Found] = []
    for block in re.split(r'^=+\s*$', text, flags=re.MULTILINE):
        fields = dict((key.strip(), value.strip()) for key, _, value in
                      (line.partition(':') for line in block.splitlines() if ':' in line))
        if 'Name' in fields:
            found.append(Candidate('machine backup', fields.get('Mount Point') or fields['Name'],
                                   f'Time Machine destination {fields["Name"]} ({fields.get("Kind", "kind unknown")})'))
    return found


def macos_resources(home: Path, volumes: Path, tmutil: str | None,
                    realpath: Callable[[Path], str] = os.path.realpath, root: str = '/') -> list[Found]:
    """~/Library/CloudStorage (the folder name, account included, is evidence of whose), iCloud Drive, /Volumes
    except the boot volume's alias, Time Machine destinations (`tmutil destinationinfo`; None: refused)."""
    found: list[Found] = []
    storage = home / 'Library' / 'CloudStorage'
    if storage.is_dir():
        for folder in sorted(storage.iterdir()):
            if folder.is_dir():
                found.append(Candidate('cloud', str(folder), f'{folder.name}; whose: ask'))
    icloud = home / 'Library' / 'Mobile Documents' / 'com~apple~CloudDocs'
    if icloud.is_dir():
        found.append(Candidate('cloud', str(icloud), "iCloud Drive (the Apple ID signed in here); whose: ask"))
    if volumes.is_dir():
        for volume in sorted(volumes.iterdir()):
            if realpath(volume) != root:
                found.append(Candidate('drive', str(volume), f'volume; {UNKNOWN}'))
    return found + _time_machine(tmutil)


def _unescape(field: str) -> str:
    return re.sub(r'\\([0-7]{3})', lambda match: chr(int(match.group(1), 8)), field)


def _block_device(device: str) -> str:
    name = device.rsplit('/', 1)[-1]
    split = re.fullmatch(r'((?:nvme\d+n\d+)|(?:mmcblk\d+))(?:p\d+)?', name)
    return split.group(1) if split else name.rstrip('0123456789')


def linux_resources(mounts: str | None, removable: Mapping[str, bool], rclone: str | None,
                    rclone_failed: bool = False) -> list[Found]:
    """/proc/mounts (None: unreadable): network file systems, WSL's host disks, removable devices
    (`/sys/block/*/removable`); rclone remotes from `rclone listremotes` (None: no rclone)."""
    found: list[Found] = []
    if mounts is None:
        found += [Unreadable('/proc/mounts', 'could not be read (a sandboxed host?)'),
                  Ask('The network or backup disks mounted here could not be listed: which does this machine have?')]
    for line in (mounts or '').splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        device, point, kind = _unescape(fields[0]), _unescape(fields[1]), fields[2]
        if kind in NETWORK_FS:
            found.append(Candidate('share', point, f'{kind} from {device}; {UNKNOWN}'))
        elif kind in HOST_FS:
            found.append(Candidate('host disk', point, f"{kind}: the Windows machine's own disk under WSL; same "
                                                       'machine: yes'))
        elif device.startswith('/dev/') and removable.get(_block_device(device)):
            found.append(Candidate('removable', point, f'{device}; {UNKNOWN}'))
    if rclone_failed:
        found.append(Unreadable('rclone', 'rclone listremotes failed'))
    for remote in (rclone or '').split():
        if remote.endswith(':'):
            found.append(Candidate('cloud', remote, 'rclone remote; whose: ask'))
    return found


def machine_asks() -> list[Ask]:
    """What no finder can see, asked on every machine (D1 machine mode)."""
    return [Ask('Is this machine itself backed up (a VM snapshot, an enterprise backup agent, a backup app)? If so: '
                'what it covers, how long it keeps copies, how to get a file back.'),
            Ask('For each candidate: whose is it, what may it be used for, and is it a different disk that leaves '
                'this machine?')]


def _under(child: Path, parent: str) -> bool:
    inner, outer = _drive_key(os.path.abspath(child)), _drive_key(os.path.abspath(parent))
    return inner == outer or inner.startswith(outer + os.sep)


def sync_asks(project: Path, found: Iterable[Found], home: Path, system: str) -> list[Ask]:
    """The project folder inside a sync client (spec I2): someone else's sync receives every file, and a repository
    inside a sync client can be corrupted."""
    asks = [Ask(f'The project lies inside {item.path} ({item.evidence.split(";")[0]}): whose sync is it? A '
                'repository inside a sync client can be corrupted, and the sync receives every file.')
            for item in found if isinstance(item, Candidate) and item.kind == 'cloud' and _under(project, item.path)]
    if system == 'Darwin' and any(_under(project, str(home / name)) for name in ('Desktop', 'Documents')):
        asks.append(Ask("The project is under ~/Desktop or ~/Documents: is iCloud's Desktop & Documents sync on, and "
                        'whose Apple ID is it?'))
    return asks


# ---- git -------------------------------------------------------------------------------------------------------------

@dataclasses.dataclass
class GitState:
    remotes: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    ahead: list[tuple[str, int]] = dataclasses.field(default_factory=list)
    no_upstream: list[str] = dataclasses.field(default_factory=list)
    stashes: int = 0
    error: str | None = None


def git_state(project: Path, run: Runner) -> GitState:
    """Remotes, every local branch's upstream state (`[gone]` counts as none), the stash count."""
    state = GitState()
    code, out = run(['remote', '-v'])
    if code != 0:
        state.error = f'git remote failed in {project} (exit {code}): not a repository, or no git'
        return state
    for line in out.splitlines():
        name, _, rest = line.partition('\t')
        url = rest.rsplit(' (', 1)[0]
        if name and (name, url) not in state.remotes:
            state.remotes.append((name, url))
    code, out = run(['for-each-ref', '--format=%(refname:short)%09%(upstream:short)%09%(upstream:track)',
                     'refs/heads'])
    if code != 0:
        state.error = f'git for-each-ref failed (exit {code})'
        return state
    for line in out.splitlines():
        branch, upstream, track = (line.split('\t') + ['', ''])[:3]
        if not upstream or track == '[gone]':
            state.no_upstream.append(branch)
        elif ahead := re.search(r'ahead (\d+)', track):
            state.ahead.append((branch, int(ahead.group(1))))
    code, out = run(['stash', 'list'])
    if code != 0:
        state.error = f'git stash list failed (exit {code})'
        return state
    state.stashes = len(out.splitlines())
    return state


def git_lines(state: GitState) -> list[Found]:
    if state.error:
        return [Unreadable('git', state.error)]
    found: list[Found] = [Candidate('git remote', url, f'remote {name}') for name, url in state.remotes]
    if not state.remotes:
        found.append(Ask('This repository has no remote: its commits exist only on this machine. Push it somewhere?'))
    found += [Candidate('git branch', branch, f'{count} commits not pushed') for branch, count in state.ahead]
    found += [Candidate('git branch', branch, 'no upstream (never pushed)') for branch in state.no_upstream]
    if state.stashes:
        found.append(Candidate('git stash', str(state.stashes), 'stashes are in no remote'))
    return found


def git_findings(state: GitState) -> list[str]:
    if state.error:
        return [f'git: {state.error}']
    found = [] if state.remotes else ['no git remote: commits exist only on this machine']
    found += [f'branch {branch}: {count} commit{"" if count == 1 else "s"} not pushed' for branch, count in state.ahead]
    found += [f'branch {branch}: no upstream (never pushed)' for branch in state.no_upstream]
    if state.stashes:
        found.append(f'{state.stashes} stash{"" if state.stashes == 1 else "es"}: in no remote')
    return found


# ---- gathering on this machine ---------------------------------------------------------------------------------------

def _command(args: Sequence[str], timeout: float = COMMAND_TIMEOUT_SECONDS) -> tuple[int, str]:
    try:
        done = subprocess.run(list(args), capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        return 127, ''
    return done.returncode, done.stdout


def git_runner(project: Path) -> Runner:
    def run(args: Sequence[str]) -> tuple[int, str]:
        try:
            done = git_start.git(project, *args, seconds=COMMAND_TIMEOUT_SECONDS, own=True)
        except (OSError, ValueError, subprocess.SubprocessError):
            return 127, ''
        return done.returncode, done.stdout.decode('utf-8', 'replace')
    return run


def _windows_drives() -> list[tuple[Path, int]] | None:
    try:
        import ctypes
        kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
        mask = kernel.GetLogicalDrives()
    except (AttributeError, OSError):
        return None
    if not mask:
        return None
    roots = [f'{chr(65 + index)}:\\' for index in range(26) if mask >> index & 1]
    return [(Path(root), kernel.GetDriveTypeW(ctypes.c_wchar_p(root))) for root in roots]


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None


def _removable() -> dict[str, bool]:
    try:
        return {entry.name: (_read(str(entry / 'removable')) or '').strip() == '1'
                for entry in Path('/sys/block').iterdir()}
    except OSError:
        return {}


def discover(project: Path, env: Mapping[str, str] | None = None) -> list[Found]:
    env = os.environ if env is None else env
    home, system = Path.home(), platform.system()
    if system == 'Windows':
        system_drive = Path(env.get('SystemDrive', 'C:') + '\\')
        found = windows_resources(env, home, _windows_drives(), skip=(system_drive, Path(project.anchor)))
    elif system == 'Darwin':
        code, out = _command(['tmutil', 'destinationinfo']) if shutil.which('tmutil') else (127, '')
        found = macos_resources(home, Path('/Volumes'), out if code == 0 else None)
    else:
        rclone, failed = None, False
        if shutil.which('rclone'):
            code, out = _command(['rclone', 'listremotes'])
            rclone, failed = (out, False) if code == 0 else (None, True)
        found = linux_resources(_read('/proc/mounts'), _removable(), rclone, failed)
    found += sync_asks(project, found, home, system)
    return found + git_lines(git_state(project, git_runner(project))) + machine_asks()


def discover_report(found: Sequence[Found]) -> str:
    counts = [sum(1 for item in found if isinstance(item, kind)) for kind in (Candidate, Ask, Unreadable)]
    head = f'backup discover: {counts[0]} candidates, {counts[1]} to ask, {counts[2]} unreadable'
    return '\n'.join([head, *(item.line() for item in found)])


# ---- check -----------------------------------------------------------------------------------------------------------

def parse_record(text: str) -> dict[str, list[str]] | None:
    """The `## Record` block of docs/backup.md (D5): `Key: value` lines, a key repeatable; None when absent."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.strip() == '## Record'), None)
    if start is None:
        return None
    record: dict[str, list[str]] = {}
    for line in lines[start + 1:]:
        if line.startswith('## '):
            break
        key, colon, value = line.strip().removeprefix('- ').partition(':')
        if colon and key.strip():
            record.setdefault(key.strip(), []).append(value.strip())
    return record


def _listing(folder: Path) -> list[tuple[str, float]]:
    with os.scandir(folder) as entries:
        return [(entry.name, entry.stat().st_mtime) for entry in entries if entry.is_file()]


def _listed(list_dir: Callable[[Path], list[tuple[str, float]]], folder: Path,
            timeout: float) -> tuple[list[tuple[str, float]] | None, str]:
    """A destination's files, or None and why: listed in a thread, so an unreachable share never hangs the check."""
    box: dict = {}

    def work() -> None:
        try:
            box['files'] = list_dir(folder)
        except OSError as error:
            box['error'] = error.strerror or str(error)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return None, f'no listing within {timeout:g} s'
    if 'error' in box:
        return None, box['error']
    return box['files'], ''


def _whole(value: str | None) -> int | None:
    return int(value) if value is not None and value.isdigit() and int(value) > 0 else None


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _record_findings(record: dict[str, list[str]], now: datetime, list_dir: Callable[[Path], list[tuple[str, float]]],
                     timeout: float) -> list[str]:
    found: list[str] = []
    destinations = record.get('Destination', [])
    mounted = [value for value in destinations if not value.startswith('by hand:')]
    archive, interval_text = (record.get('Archive') or [None])[0], (record.get('Interval') or [None])[0]
    interval = _whole(interval_text)
    if not destinations:
        found.append('Record: no Destination line')
    if archive is None:
        found.append('Record: Archive is missing')
    if interval_text is None:
        found.append('Record: Interval is missing')
    elif interval is None:
        found.append(f'Record: Interval must be a whole number of days, not {interval_text!r}')
    keep = (record.get('Keep') or [None])[0]
    if mounted and keep is None:
        found.append('Record: Keep is missing (archives kept in a mounted destination)')
    elif keep is not None and _whole(keep) is None:
        found.append(f'Record: Keep must be a whole number, not {keep!r}')
    proof_text = (record.get('Last restore proof') or [None])[0]
    proof = None if proof_text is None else _day(proof_text)
    if proof_text is not None and proof is None:
        found.append(f'Record: Last restore proof must be a date like 2026-10-21, not {proof_text!r}')
    copies: dict[str, date | None] = {}
    for value in record.get('Last copy', []):
        name, _, when = value.rpartition(' ')
        copies[name.strip()] = _day(when)
        if copies[name.strip()] is None:
            found.append(f'Record: Last copy for {name.strip() or value} must end in a date like 2026-10-21, not '
                         f'{value!r}')
    for value in destinations:
        if value.startswith('by hand:'):
            name = value.removeprefix('by hand:').strip()
            when = copies.get(name)
            if name not in copies:
                found.append(f'{name}: no Last copy line (by-hand destinations record their date)')
            elif when is not None and interval is not None and (now.date() - when).days > interval:
                found.append(f'{name}: last copy {when.isoformat()} is {(now.date() - when).days} days old, over '
                             f'the {interval}-day interval')
            continue
        files, why = _listed(list_dir, Path(value), timeout)
        if files is None:
            found.append(f'{value}: unreachable ({why})')
            continue
        matching = [(mtime, name) for name, mtime in files if archive is not None and fnmatch.fnmatch(name, archive)]
        if not matching:
            found.append(f'{value}: no archive matching {archive}')
            continue
        newest, name = max(matching)
        age = (now - datetime.fromtimestamp(newest, timezone.utc)).days
        if interval is not None and age > interval:
            found.append(f'{value}: newest archive {name} is {age} days old, over the {interval}-day interval')
    if proof_text is None:
        found.append('no Last restore proof: prove the backup by a restore (plan mode)')
    elif proof is not None and (now.date() - proof).days > RESTORE_PROOF_DAYS:
        age = (now.date() - proof).days
        found.append(f'last restore proof {proof.isoformat()} is {age} days old, over {RESTORE_PROOF_DAYS}: restore '
                     'it again')
    return found


def check(project: Path, now: datetime, run: Runner,
          list_dir: Callable[[Path], list[tuple[str, float]]] = _listing,
          timeout: float = LIST_TIMEOUT_SECONDS) -> list[str]:
    """Findings, one sentence each: the method and its record block (D5), each destination's newest copy against the
    interval, the restore proof's age, and git's unpushed work."""
    method = project / 'docs' / 'backup.md'
    try:
        text = method.read_text(encoding='utf-8')
    except OSError:
        return ['no docs/backup.md: run the backup skill (project, then plan)']
    record = parse_record(text)
    if record is None:
        return ['docs/backup.md has no ## Record block: plan mode writes it']
    return _record_findings(record, now, list_dir, timeout) + git_findings(git_state(project, run))


def check_report(found: Sequence[str]) -> str:
    return '\n'.join([f'backup check: {len(found)} finding{"" if len(found) == 1 else "s"}', *found])


# ---- command line ----------------------------------------------------------------------------------------------------

def _project_root(start: Path) -> Path:
    return next((folder for folder in (start, *start.parents) if (folder / '.git').exists()), start)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='backup.py', description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('discover', "this machine's candidate backup resources and what to ask"),
                       ('check', "the project's docs/backup.md record against what exists"),
                       ('where', "the machine record's path")):
        command = commands.add_parser(name, help=text)
        command.add_argument('--project', help='the project folder (default: the git root above the current folder)')
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')
    project = Path(args.project).resolve() if args.project else _project_root(Path.cwd())
    if args.command == 'discover':
        print(discover_report(discover(project)))
    elif args.command == 'check':
        print(check_report(check(project, datetime.now(timezone.utc), git_runner(project))))
    else:
        print(machine_record_path())
    return 0


if __name__ == '__main__':
    sys.exit(main())
