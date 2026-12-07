"""Clone-location rule (spec install-from-link, Location codes): where Sinter's own folder may live.
`codes` = what is wrong with a path, in table order; `report` pairs each with its level. refuse = ask again with the
default; warn = say why, the user may keep it. Path text by the platform's flavour (`probes.platform`), never the
host's; the filesystem (`.realpath`, `.exists` for `.git`) only when the platform is the host's and never on a UNC
path (network stall). Every input injected: `env`, `home`, `claude_dir`, `probes` (`.platform`,
`.network(Path) -> bool | None`, `.temp_roots` or None for the platform default, `.exists(str) -> bool`,
`.realpath(str) -> str`)."""
import ntpath
import os
import posixpath
import re
import sys
from pathlib import Path
from typing import Mapping

from sinterlib.process import Ran, run_bounded

DEFAULT_FOLDER = 'sinter'
REFUSE = ('inside_repo', 'config')
WARN = ('temporary', 'cleaned', 'synced', 'network')
LEVELS: dict[str, str] = {**{code: 'refuse' for code in REFUSE}, **{code: 'warn' for code in WARN}}
POSIX_TEMP_ROOTS = ('/tmp', '/var/tmp', '/private/var/folders')
TEMP_ENV = ('TEMP', 'TMP', 'TMPDIR')
SYNC_ENV = ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial')
SYNC_PARTS = ('dropbox', 'google drive', 'iclouddrive')
MAC_SYNCED = ('Documents', 'Desktop', 'Library/CloudStorage', 'Library/Mobile Documents')
NETWORK_TYPES = frozenset({'nfs', 'nfs4', 'smbfs', 'smb', 'cifs', 'afpfs', 'afp', 'sshfs', 'fuse.sshfs'})
DRIVE_REMOTE = 4
PROBE_SECONDS = 10.0


def default_temp_roots(platform: str) -> tuple[str, ...]:
    return () if platform == 'win32' else POSIX_TEMP_ROOTS


def default_folder(home: Path) -> Path:
    return home / DEFAULT_FOLDER


def _flavour(platform: str):
    return ntpath if platform == 'win32' else posixpath


def _normal(text: str | Path, probes) -> str:
    """Absolute, normalised text; symlinks resolved only where the filesystem is the platform's own."""
    flavour = _flavour(probes.platform)
    text = flavour.normpath(str(text))
    if not _on_host_disk(text, probes):
        return text
    try:
        return probes.realpath(text)
    except (OSError, ValueError):
        return text


def _on_host_disk(text: str, probes) -> bool:
    """The filesystem may be asked: host platform's path, not UNC (a lookup there would hit the network)."""
    return probes.platform == sys.platform and not _is_unc(text, probes)


def _fold(text: str, platform: str) -> str:
    return text.casefold() if platform in ('win32', 'darwin') else text


def _under(path: str, base: str, probes) -> bool:
    """`path` is `base` or inside it (whole parts), case-blind on Windows and macOS."""
    if not base:
        return False
    flavour = _flavour(probes.platform)
    left = _fold(path, probes.platform)
    right = _fold(_normal(base, probes), probes.platform).rstrip(flavour.sep)
    return left == right or left.startswith(right + flavour.sep)


def _parents(path: str, flavour) -> list[str]:
    result, current = [], path
    while True:
        parent = flavour.dirname(current)
        if not parent or parent == current:
            return result
        result.append(parent)
        current = parent


def _inside_repo(path: str, probes) -> bool:
    """A parent holds `.git`; False unasked off the host disk (a UNC clone still warns `network`)."""
    if not _on_host_disk(path, probes):
        return False
    flavour = _flavour(probes.platform)
    return any(probes.exists(flavour.join(parent, '.git')) for parent in _parents(path, flavour))


def _is_unc(path: str, probes) -> bool:
    if probes.platform != 'win32':
        return False
    drive = ntpath.splitdrive(path)[0]
    return drive.startswith('\\\\') and (not drive.startswith('\\\\?\\') or drive.upper().startswith('\\\\?\\UNC\\'))


def _temporary(path: str, env: Mapping[str, str], probes) -> bool:
    roots = probes.temp_roots if probes.temp_roots is not None else default_temp_roots(probes.platform)
    bases = [env[name] for name in TEMP_ENV if env.get(name)] + list(roots)
    return any(_under(path, base, probes) for base in bases)


def _synced(path: str, env: Mapping[str, str], home: str, probes) -> bool:
    flavour = _flavour(probes.platform)
    if any(env.get(name) and _under(path, env[name], probes) for name in SYNC_ENV):
        return True
    if any(part.casefold() in SYNC_PARTS for part in path.replace('\\', '/').split('/')):
        return True
    return probes.platform == 'darwin' and any(
        _under(path, flavour.join(home, *row.split('/')), probes) for row in MAC_SYNCED)


def _network(path: str, env: Mapping[str, str], probes) -> bool:
    if _is_unc(path, probes):
        return True
    if probes.platform == 'linux' and env.get('WSL_DISTRO_NAME') and _under(path, '/mnt', probes) and path != '/mnt':
        return True
    return probes.network(Path(path)) is True


def codes(path: Path | str, env: Mapping[str, str], home: Path | str, claude_dir: Path | str, probes) -> list[str]:
    """The location codes raised for `path`, in the spec table's order; empty = fine."""
    flavour = _flavour(probes.platform)
    here, home_text = _normal(path, probes), _normal(home, probes)
    found = []
    if _inside_repo(here, probes):
        found.append('inside_repo')
    if _under(here, str(claude_dir), probes) or _under(here, flavour.join(home_text, '.gemini'), probes):
        found.append('config')
    if _temporary(here, env, probes):
        found.append('temporary')
    if any(_under(here, flavour.join(home_text, name), probes) for name in ('Downloads', 'Desktop')):
        found.append('cleaned')
    if _synced(here, env, home_text, probes):
        found.append('synced')
    if _network(here, env, probes):
        found.append('network')
    return found


def report(path: Path | str, env: Mapping[str, str], home: Path | str, claude_dir: Path | str, probes) -> list[dict]:
    return [{'code': code, 'level': LEVELS[code]} for code in codes(path, env, home, claude_dir, probes)]


def mount_type_of(path: str, mounts: list[tuple[str, str]]) -> str | None:
    """File system type of the longest mount point that holds `path`; None when none does."""
    best: tuple[int, str] | None = None
    for point, kind in mounts:
        prefix = point.rstrip('/')
        if path == point or path == prefix or path.startswith(prefix + '/'):
            if best is None or len(prefix) >= best[0]:
                best = (len(prefix), kind)
    return best[1] if best else None


def _read_text(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None


def _proc_mounts(text: str) -> list[tuple[str, str]]:
    result = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 3:
            point = re.sub(r'\\([0-7]{3})', lambda hit: chr(int(hit.group(1), 8)), fields[1])
            result.append((point, fields[2]))
    return result


def _mount_output(text: str) -> list[tuple[str, str]]:
    return [(hit.group(1), hit.group(2).lower())
            for hit in re.finditer(r'^.+? on (.+) \(([^,)\s]+)', text, re.MULTILINE)]


def _is_remote_drive(path: Path) -> bool | None:
    try:
        import ctypes
        anchor = ntpath.splitdrive(str(path))[0] + '\\'
        kind = ctypes.windll.kernel32.GetDriveTypeW(anchor)
    except (ImportError, AttributeError, OSError, ValueError):
        return None
    return None if kind in (0, 1) else kind == DRIVE_REMOTE


def network_mount(path: Path, platform: str = sys.platform) -> bool | None:
    """Default network probe: True on a network file system, False on a local one, None when it cannot tell."""
    if platform == 'win32':
        return _is_remote_drive(path)
    if platform == 'darwin':
        ran = run_bounded(['mount'], timeout=PROBE_SECONDS)
        mounts = _mount_output(ran.out) if ran is not None and ran.code == 0 else None
    else:
        text = _read_text('/proc/mounts')
        mounts = _proc_mounts(text) if text is not None else None
    if mounts is None:
        return None
    real = Path(os.path.realpath(path)) if platform == sys.platform else path
    kind = mount_type_of(real.as_posix(), mounts)
    return None if kind is None else kind in NETWORK_TYPES
