"""Design systems core: manifest rules, verify, where a system lives (shipped or registered), the machine list.

Stdlib only: runs from an installed skill folder with no sinterlib, no git, no network.
"""
import hashlib
import json
import os
import re
import stat
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

# D1's tokens, in the order of the generated `:root` rule (mods/design-system/sinter/build/tokens.css).
REQUIRED_TOKENS: tuple[str, ...] = (
    '--surface-ground', '--surface-raised', '--surface-sunken', '--surface-hover', '--surface-selected',
    '--line', '--line-strong', '--text-strong', '--text', '--text-muted', '--text-faint',
    '--accent', '--accent-tint', '--warning', '--warning-tint', '--danger', '--danger-tint',
    '--success', '--success-tint', '--font-body', '--font-mono', '--weight-bold',
    '--space-1', '--space-2', '--space-3', '--space-4', '--space-5', '--space-6',
    '--font-size-1', '--font-size-2', '--font-size-3', '--font-size-4', '--font-size-5',
    '--weight-regular', '--line-height', '--radius-1', '--radius-2',
)
PLATFORMS = ('web', 'python')
SLUG = re.compile(r'[a-z][a-z0-9-]*')
SEMVER = re.compile(r'(\d+)\.(\d+)\.(\d+)')
MANIFEST = 'design-system.json'
REQUIRED_KEYS = ('name', 'version', 'description', 'shipped', 'platforms', 'files', 'released', 'guidance')


class Refused(Exception):
    """A refusal: the message names the file or name at fault; the CLI prints it and exits 2."""


def content_hash(data: bytes) -> str:
    """sha256 with CRLF read as LF (core.autocrlf on Windows); kept in step with mods/build/make_themes.py."""
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def version_key(version: str) -> tuple[int, int, int]:
    match = SEMVER.fullmatch(version)
    if not match:
        raise Refused(f'version {version!r} is not MAJOR.MINOR.PATCH')
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def python_name(token: str) -> str:
    """CSS custom property -> the Python constant name: '--font-size-1' -> 'FONT_SIZE_1'."""
    return token.removeprefix('--').replace('-', '_').upper()


SHIPPED_DESIGN_SYSTEM = 'sinter'  # the shipped system's name (its folder under systems/)
OLD_DESIGN_SYSTEM = 'cide'  # reader: the shipped system's earlier name, still accepted (find_source, new --from)
STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def config_dir(env: Mapping[str, str]) -> Path:
    value = env.get('CLAUDE_CONFIG_DIR')
    return Path(value) if value else Path.home() / '.claude'


def machine_list_path(env: Mapping[str, str]) -> Path:
    return state_dir(config_dir(env)) / 'design-systems.json'


def read_machine_list(env: Mapping[str, str]) -> dict[str, str]:
    """Registered systems, {name: folder}. Absent = none; a bad file is refused, never rewritten."""
    path = machine_list_path(env)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise Refused(f'{path.as_posix()} is unreadable ({error}): fix or delete it by hand') from None
    if not isinstance(data, dict) or not all(isinstance(key, str) and isinstance(value, str)
                                             for key, value in data.items()):
        raise Refused(f'{path.as_posix()} is not an object of name -> folder: fix or delete it by hand')
    return data


def write_machine_list(env: Mapping[str, str], entries: dict[str, str]) -> None:
    path = machine_list_path(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, json.dumps(dict(sorted(entries.items())), indent=2) + '\n')


def shipped_root(env: Mapping[str, str]) -> Path:
    value = env.get('SINTER_DESIGN_SYSTEMS_SHIPPED')
    return Path(value) if value else Path(__file__).resolve().parent / 'systems'


def shipped_names(env: Mapping[str, str]) -> list[str]:
    """Subfolders of the shipped root whose manifest says shipped: true."""
    root = shipped_root(env)
    if not root.is_dir():
        return []
    names = []
    for folder in sorted(root.iterdir()):
        try:
            data = json.loads((folder / MANIFEST).read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        if isinstance(data, dict) and data.get('shipped') is True:
            names.append(folder.name)
    return names


def _relative_problem(field: str, value: object) -> str | None:
    """A path a manifest names must stay inside the system's folder: relative, posix, no `..`."""
    if not isinstance(value, str) or not value:
        return f'{field}: {value!r} is not a path'
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or '\\' in value or ':' in value:
        return f'{field}: {value!r} is not a relative path inside the folder'
    return None


def _hash_map_problems(field: str, value: object) -> list[str]:
    if not isinstance(value, dict):
        return [f'{field} is not an object of path -> sha256']
    problems = [_relative_problem(field, key) for key in value]
    problems += [f'{field}: {key} has no sha256' for key, digest in value.items()
                 if not (isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest))]
    return [problem for problem in problems if problem]


def manifest_problems(data: dict) -> list[str]:
    """Every rule a manifest breaks, each naming its field; [] = valid."""
    problems = [f'{key} is missing' for key in REQUIRED_KEYS if key not in data]
    if problems:
        return problems
    if not (isinstance(data['name'], str) and SLUG.fullmatch(data['name'])):
        problems.append(f'name {data["name"]!r} is not a slug (a-z first, then a-z, 0-9, -)')
    for key in ('version', 'released'):
        if not (isinstance(data[key], str) and SEMVER.fullmatch(data[key])):
            problems.append(f'{key} {data[key]!r} is not MAJOR.MINOR.PATCH')
    if not isinstance(data['description'], str):
        problems.append('description is not text')
    if not isinstance(data['shipped'], bool):
        problems.append('shipped is not true or false')
    platforms = data['platforms']
    if not isinstance(platforms, dict) or not platforms:
        problems.append(f'platforms is not an object of {" / ".join(PLATFORMS)} -> file')
    else:
        problems += [f'platforms: {key!r} is not one of {", ".join(PLATFORMS)}' for key in platforms
                     if key not in PLATFORMS]
        problems += [problem for value in platforms.values() if (problem := _relative_problem('platforms', value))]
    problems += _hash_map_problems('files', data['files'])
    guidance = data['guidance']
    if not isinstance(guidance, list):
        problems.append('guidance is not a list of files')
    else:
        problems += [problem for value in guidance if (problem := _relative_problem('guidance', value))]
    if 'fonts' in data:
        fonts = data['fonts']
        if not isinstance(fonts, dict) or 'files' not in fonts or 'licence' not in fonts:
            problems.append('fonts is not {"files": {...}, "licence": ...}')
        else:
            problems += _hash_map_problems('fonts.files', fonts['files'])
            licences = fonts['licence']  # one path, or a non-empty list: a licence per font family
            if isinstance(licences, list) and not licences:
                problems.append('fonts.licence: an empty list')
            for licence in licences if isinstance(licences, list) else [licences]:
                if problem := _relative_problem('fonts.licence', licence):
                    problems.append(problem)
    return problems


def read_manifest(folder: Path) -> dict:
    path = folder / MANIFEST
    if not path.is_file():
        raise Refused(f'{path.as_posix()} is missing')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise Refused(f'{path.as_posix()} is not valid JSON ({error})') from None
    if not isinstance(data, dict):
        raise Refused(f'{path.as_posix()} is not a JSON object')
    problems = manifest_problems(data)
    if problems:
        raise Refused(f'{path.as_posix()}: ' + '; '.join(problems))
    return data


def token_problem(platform: str, relative: str, text: str) -> str | None:
    if platform == 'web':
        missing = [token for token in REQUIRED_TOKENS
                   if not re.search(r'(?<![\w-])' + re.escape(token) + r'\s*:', text)]
    else:
        missing = [python_name(token) for token in REQUIRED_TOKENS
                   if not re.search(r'^' + re.escape(python_name(token)) + ' = ', text, re.MULTILINE)]
    return f'{relative}: lacks required token(s) {", ".join(missing)}' if missing else None


def is_litter(name: str) -> bool:
    """A file the OS drops in a folder (dotfiles, Thumbs.db, desktop.ini): never a font, never hashed."""
    return name.startswith('.') or name.lower() in ('thumbs.db', 'desktop.ini')


def verify(folder: Path) -> list[str]:
    """Problems with a system's folder, each naming its file; [] = it matches its release."""
    try:
        manifest = read_manifest(folder)
    except Refused as error:
        return [str(error)]
    problems = []
    hashed = {**manifest['files'], **manifest.get('fonts', {}).get('files', {})}
    for relative, digest in hashed.items():
        path = folder / relative
        if not path.is_file():
            problems.append(f'{relative}: missing')
        elif content_hash(path.read_bytes()) != digest:
            problems.append(f'{relative}: changed since release {manifest["released"]} (hash differs)')
    problems += [f'{relative}: missing' for relative in manifest['guidance'] if not (folder / relative).is_file()]
    for platform, relative in manifest['platforms'].items():
        if relative not in manifest['files']:
            problems.append(f'{relative}: the {platform} file is not listed in files')
        path = folder / relative
        if path.is_file() and (problem := token_problem(platform, relative,
                                                        path.read_text(encoding='utf-8', errors='replace'))):
            problems.append(problem)
    return problems


def find_source(name: str, env: Mapping[str, str]) -> tuple[str, Path]:
    """('shipped', folder) or ('registered', folder); refuses an unknown name or a registered folder now gone.
    The shipped system's earlier name (OLD_DESIGN_SYSTEM) names it while no system holds that name itself."""
    names = shipped_names(env)
    if name == OLD_DESIGN_SYSTEM and name not in names and SHIPPED_DESIGN_SYSTEM in names:
        name = SHIPPED_DESIGN_SYSTEM
    if name in shipped_names(env):
        return 'shipped', shipped_root(env) / name
    entries = read_machine_list(env)
    if name in entries:
        folder = Path(entries[name])
        if not folder.is_dir():
            raise Refused(f'design system {name} is registered at {folder.as_posix()}, which is gone: '
                          f'forget {name}, then register it where it lives now')
        return 'registered', folder
    raise Refused(f'no design system named {name} on this machine: list shows them; register adds one')


def inside_sinter_checkout(path: Path) -> bool:
    """True when path or an ancestor holds sinter.py and a sinterlib folder (a Sinter checkout)."""
    path = path.resolve()
    return any((candidate / 'sinter.py').is_file() and (candidate / 'sinterlib').is_dir()
               for candidate in (path, *path.parents))


def _mode(path: Path) -> int:
    """The target's own mode, else a new file's usual one: mkstemp makes 0600, which os.replace would keep."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


def write_bytes(path: Path, data: bytes) -> None:
    """Temp file in the same folder, then os.replace: a reader never sees half a file; the mode is kept."""
    mode = _mode(path)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(data)
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        try:
            os.chmod(temp, stat.S_IREAD | stat.S_IWRITE)  # Windows will not delete a read-only temp
            Path(temp).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_text(path: Path, text: str) -> None:
    write_bytes(path, text.encode('utf-8'))
