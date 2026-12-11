"""Stacks index and entries: shipped stacks and pieces merged with one organisation folder (spec
docs/2026-12-11-j460-org-stacks-design.md).

Commands: `index` (merged index, exit 0 whatever the organisation folder holds), `show NAME` (one entry; exit 2 for an
unknown or bad name). Stdlib only, Python 3.10; runs alone from the installed skill folder. Reads only: nothing from
the organisation folder is imported or run; the one file it may ever write is <config>/sinter/stacks.json.
"""
import errno
import json
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True  # an installed skill folder stays as installed
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stacks_rules  # noqa: E402

ORG_ENV = 'SINTER_ORG_STACKS'
ENV_SOURCE = f'env {ORG_ENV}'
LIST_SOURCE = 'machine list'
LIST_NAME = 'stacks.json'  # in the state folder: {"org": "<folder>"}
ORG_FILE = 'org.json'  # in the organisation folder: {"name": "<label>", "hide": ["<shipped name>", ...]}
MAX_ENTRY_BYTES = 256 * 1024
NAME = re.compile(r'[a-z0-9-]+')
CONTROL = re.compile(r'[\x00-\x1f\x7f]')  # stripped from organisation text a terminal shows
INDEX_LINE = re.compile(r'- \[([a-z0-9-]+)\]\((stacks|pieces)/([a-z0-9-]+)\.md\) (stack|piece), ([a-z]+): (.*)')
MISSING_NOTE = 'organisation folder not on this machine'
COLLAPSED = '{count} organisation entries fail check: run stacks.py check'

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


@dataclass
class Source:
    kind: str  # ENV_SOURCE or LIST_SOURCE
    folder: Path
    ignored: str | None = None  # the machine list's folder when the env var beat it


@dataclass
class Entry:
    name: str
    kind: str  # stack | piece
    realm: str
    status: str
    description: str
    path: Path
    org: bool


class TooLarge(Exception):
    """An entry over MAX_ENTRY_BYTES."""


def config_dir(env: Mapping[str, str]) -> Path:
    value = env.get('CLAUDE_CONFIG_DIR')
    return Path(value) if value else Path.home() / '.claude'


def machine_list_path(env: Mapping[str, str]) -> Path:
    return state_dir(config_dir(env)) / LIST_NAME


def inside_sinter_checkout(path: Path) -> bool:
    """True when path or an ancestor holds sinter.py and a sinterlib folder (a Sinter checkout)."""
    path = path.resolve()
    return any((candidate / 'sinter.py').is_file() and (candidate / 'sinterlib').is_dir()
               for candidate in (path, *path.parents))


def expand(value: str) -> Path | None:
    """An absolute or `~/`-prefixed folder path; None for anything else (relative, empty)."""
    value = value.strip()
    if value == '~' or value.startswith(('~/', '~' + chr(92))):
        return Path.home() / value[2:]
    path = Path(value) if value else None
    return path if path is not None and path.is_absolute() else None


def _listed_folder(env: Mapping[str, str]) -> tuple[Path | None, str | None, list[str]]:
    """The machine list's folder, its text as written, warnings. Absent list = none."""
    path = machine_list_path(env)
    try:
        if not path.is_file():
            return None, None, []
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return None, None, [f'{path.as_posix()} unreadable ({error}): machine list ignored']
    value = data.get('org') if isinstance(data, dict) else None
    if not isinstance(value, str):
        return None, None, [f'{path.as_posix()} is not {{"org": "<folder>"}}: machine list ignored']
    folder = expand(value)
    if folder is None:
        return None, value, [f'{path.as_posix()} names {value!r}: not an absolute or ~/ path, ignored']
    return folder, value, []


def _error_name(error: OSError) -> str:
    return errno.errorcode.get(error.errno, type(error).__name__) if error.errno else type(error).__name__


def unusable(folder: Path, env: Mapping[str, str]) -> str | None:
    """Why a configured folder cannot be read now: refused, or unreachable (an OSError such as a stale network
    mount). None = usable; a missing folder is usable (header note, not a warning)."""
    try:
        reason = refused(folder, env)
        folder.is_dir()  # reachability probe: EIO, ESTALE, EACCES raise here on 3.10-3.13
    except OSError as error:
        return f'unreachable ({_error_name(error)})'
    return reason


def find_source(env: Mapping[str, str], check: bool = False) -> tuple[Source | None, list[str]]:
    """The organisation source in force and warnings about the ones set but unusable. Env beats the machine list.
    An env value that is not a path, or (check=True) is refused or unreachable -> one warning, then the machine list
    applies when set: one rule for every unusable env value."""
    warnings = []
    listed, listed_text, list_warnings = _listed_folder(env)
    value = env.get(ORG_ENV, '')
    if value.strip():
        folder = expand(value)
        reason = unusable(folder, env) if folder is not None and check else None
        if folder is None:
            warnings.append(f'{ORG_ENV} {value!r} is not an absolute or ~/ path: ignored')
        elif reason:
            warnings.append(f'organisation folder {folder.as_posix()} ({ENV_SOURCE}) ignored: {reason}')
        else:
            ignored = listed.as_posix() if listed else listed_text
            return Source(ENV_SOURCE, folder, ignored), warnings
    warnings.extend(list_warnings)
    if listed is None:
        return None, warnings
    reason = unusable(listed, env) if check else None
    if reason:
        warnings.append(f'organisation folder {listed.as_posix()} ({LIST_SOURCE}) ignored: {reason}')
        return None, warnings
    return Source(LIST_SOURCE, listed), warnings


def org_source(env: Mapping[str, str]) -> Source | None:
    return find_source(env)[0]


def refused(folder: Path, env: Mapping[str, str]) -> str | None:
    """Why an organisation folder may not be used (resolved inside <config> or a Sinter checkout), else None."""
    resolved = folder.resolve()
    config = config_dir(env).resolve()
    if resolved == config or config in resolved.parents:
        return f'inside the Claude config folder {config.as_posix()}'
    if inside_sinter_checkout(resolved):
        return 'inside a Sinter checkout'
    return None


def read_text(path: Path) -> str:
    """An entry's text, BOM dropped, CRLF -> LF. TooLarge past MAX_ENTRY_BYTES; OSError, UnicodeDecodeError raise."""
    with open(path, 'rb') as handle:
        data = handle.read(MAX_ENTRY_BYTES + 1)
    if len(data) > MAX_ENTRY_BYTES:
        raise TooLarge(path)
    return data.decode('utf-8-sig').replace('\r\n', '\n')


def shipped_entries() -> tuple[list[Entry], list[str]]:
    """Shipped entries in INDEX.md order, and its realm order."""
    entries, realms, realm = [], [], ''
    for line in (HERE / 'INDEX.md').read_text(encoding='utf-8-sig').splitlines():
        if line.startswith('## '):
            realm = line[3:].strip()
            realms.append(realm)
            continue
        found = INDEX_LINE.fullmatch(line)
        if found:
            name, folder, _, kind, status, description = found.groups()
            entries.append(Entry(name, kind, realm, status, description, HERE / folder / f'{name}.md', False))
    return entries, realms


def clean(text: str, cap: int) -> str:
    """One line, no control characters, at most `cap` characters."""
    return CONTROL.sub('', ' '.join(text.split()))[:cap].rstrip()


def read_org_file(folder: Path, cap: int) -> tuple[str, list[str], list[str]]:
    """Label (cleaned, capped at `cap`), hide list, warnings. Absent org.json = folder name, no hides; invalid =
    warning, the same."""
    label, path = clean(folder.name, cap), folder / ORG_FILE
    try:
        data = json.loads(read_text(path))
    except FileNotFoundError:
        return label, [], []
    except (OSError, UnicodeDecodeError, ValueError, TooLarge) as error:
        return label, [], [f'{path.as_posix()} unreadable ({type(error).__name__}): no hides, entries still listed']
    if not isinstance(data, dict):
        return label, [], [f'{path.as_posix()} is not an object: no hides, entries still listed']
    warnings = []
    name = data.get('name')
    if isinstance(name, str) and clean(name, cap):
        label = clean(name, cap)
    elif name is not None:
        warnings.append(f'{path.as_posix()} name is not text: label is the folder name')
    hide = data.get('hide', [])
    if not isinstance(hide, list) or not all(isinstance(item, str) for item in hide):
        warnings.append(f'{path.as_posix()} hide is not a list of names: no hides')
        hide = []
    return label, hide, warnings


def org_entries(folder: Path, taken: set[str], cap: int) -> tuple[list[Entry], list[str]]:
    """Listable organisation entries (stacks then pieces, by name) and warnings. A name in `taken` (shipped) clashes;
    entries resolving outside the folder are skipped; failures of the full rules collapse into one warning."""
    entries, warnings, failing, seen = [], [], 0, set()
    root = folder.resolve()
    for kind, kind_folder in stacks_rules.KINDS.items():
        try:
            paths = sorted((folder / kind_folder).glob('*.md'))
        except OSError as error:
            warnings.append(f'{kind_folder}/ unreadable ({type(error).__name__}): skipped')
            continue
        for path in paths:
            shown = f'{kind_folder}/{path.name}'
            try:
                if not path.resolve().is_relative_to(root):
                    warnings.append(f'{shown} resolves outside the organisation folder: skipped')
                    continue
                text = read_text(path)
            except TooLarge:
                warnings.append(f'{shown} is over {MAX_ENTRY_BYTES // 1024} KB: skipped')
                continue
            except (OSError, UnicodeDecodeError) as error:
                warnings.append(f'{shown} unreadable ({type(error).__name__}): skipped')
                continue
            try:
                fields, body = stacks_rules.split_front(text)
            except ValueError as error:
                warnings.append(f'{shown} frontmatter does not parse ({error}): skipped')
                continue
            stem, name = path.stem, fields.get('name', '')
            if not NAME.fullmatch(name) or name != stem:
                warnings.append(f'{shown} name {name!r} is not the file name: skipped')
            elif fields.get('kind') != kind:
                warnings.append(f'{shown} kind {fields.get("kind")!r} does not match its folder: skipped')
            elif fields.get('realm') not in stacks_rules.REALMS:
                warnings.append(f'{shown} realm {fields.get("realm")!r} is not a known realm: skipped')
            elif not fields.get('description'):
                warnings.append(f'{shown} has no description: skipped')
            elif name in taken:
                warnings.append(f'{shown} name {name!r} is a shipped entry: skipped (hide the shipped one, '
                                'rename this one)')
            elif name in seen:
                warnings.append(f'{shown} name {name!r} is already an organisation entry: skipped')
            else:
                seen.add(name)
                if stacks_rules.structural_problems(fields, body, stem, kind_folder):
                    failing += 1
                status = clean(fields.get('status', ''), cap) or 'no status'
                entries.append(Entry(name, kind, fields['realm'], status, clean(fields['description'], cap), path,
                                     True))
    if failing:
        warnings.append(COLLAPSED.format(count=failing))
    return entries, warnings


@dataclass
class OrgState:
    """Shipped entries and realm order, and what the organisation source adds. source None = shipped only."""
    shipped: list[Entry]
    realms: list[str]
    source: Source | None = None
    label: str | None = None
    hidden: set[str] = field(default_factory=set)
    entries: list[Entry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    note: str | None = None

    @property
    def visible(self) -> list[Entry]:
        return [entry for entry in self.shipped if entry.name not in self.hidden] + self.entries


def org_state(env: Mapping[str, str]) -> OrgState:
    """Shipped entries merged with the usable organisation source. Any OSError reading the folder -> one warning,
    shipped only: an organisation problem never stops the index."""
    shipped, realms = shipped_entries()
    source, warnings = find_source(env, check=True)
    state = OrgState(shipped, realms, warnings=warnings)
    if source is None:
        return state
    try:
        if not source.folder.is_dir():
            state.source, state.note = source, MISSING_NOTE
            return state
        cap = max((len(entry.description) for entry in shipped), default=0)
        label, hide, org_warnings = read_org_file(source.folder, cap)
        names = {entry.name for entry in shipped}
        hide_warnings = [f'{ORG_FILE} hides {name!r}: no shipped entry has that name'
                         for name in hide if name not in names]
        entries, entry_warnings = org_entries(source.folder, names, cap)
    except OSError as error:
        warnings.append(f'organisation folder {source.folder.as_posix()} ({source.kind}) ignored: '
                        f'unreachable ({_error_name(error)})')
        return state
    state.source, state.label, state.hidden, state.entries = source, label, set(hide) & names, entries
    warnings.extend(org_warnings + hide_warnings + entry_warnings)
    return state


def load(env: Mapping[str, str]) -> tuple[list[Entry], set[str], list[str], Source | None, str | None]:
    """(visible entries: shipped in INDEX.md order then organisation, hidden shipped names, warnings, source, note)."""
    state = org_state(env)
    return state.visible, state.hidden, state.warnings, state.source, state.note


def entry_line(entry: Entry) -> str:
    folder = stacks_rules.KINDS[entry.kind]
    if entry.org:
        return f'- [{entry.name}](org:{folder}/{entry.name}.md) {entry.kind}, org, {entry.status}: {entry.description}'
    return f'- [{entry.name}]({folder}/{entry.name}.md) {entry.kind}, {entry.status}: {entry.description}'


def _header(source: Source | None, label: str | None, hidden: set[str], note: str | None) -> str:
    if source is None:
        return 'Stacks index: shipped'
    if note:
        header = f'Stacks index: shipped; {note} ({source.kind}, {source.folder.as_posix()})'
    else:
        header = (f'Stacks index: shipped + organisation "{label}" ({source.kind}, {source.folder.as_posix()}), '
                  f'{len(hidden)} shipped hidden')
    if source.ignored:
        header += f'; machine list {source.ignored} ignored'
    return header


def index_text(env: Mapping[str, str]) -> str:
    state = org_state(env)
    order = state.realms + sorted(stacks_rules.REALMS - set(state.realms))
    lines = [_header(state.source, state.label, state.hidden, state.note)]
    for realm in order:
        in_realm = [entry_line(entry) for entry in state.visible if entry.realm == realm]
        if in_realm:
            lines += ['', f'## {realm}', '', *in_realm]
    if state.warnings:
        lines += ['', *(f'warning: {warning}' for warning in state.warnings)]
    return '\n'.join(lines) + '\n'


def show(name: str, env: Mapping[str, str]) -> tuple[int, str, str]:
    """(exit, stdout, stderr) for one entry by name: organisation or shipped, a hidden shipped one with a note."""
    if not NAME.fullmatch(name):
        return 2, '', f'stacks.py: {name!r} is not an entry name (a-z, 0-9, -)\n'
    state = org_state(env)
    found = next((entry for entry in [*state.entries, *state.shipped] if entry.name == name), None)
    if found is None:
        return 2, '', f'stacks.py: no entry named {name!r}: run stacks.py index\n'
    try:
        text = read_text(found.path)
    except (OSError, UnicodeDecodeError, TooLarge) as error:
        return 2, '', f'stacks.py: {name} unreadable ({type(error).__name__})\n'
    note = f'hidden by {state.label}\n' if name in state.hidden else ''
    return 0, text, note


USAGE = 'usage: stacks.py index | show NAME\n'


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    if argv == ['index']:
        sys.stdout.write(index_text(os.environ))
        return 0
    if len(argv) == 2 and argv[0] == 'show':
        code, out, err = show(argv[1], os.environ)
        sys.stdout.write(out)
        sys.stderr.write(err)
        return code
    sys.stderr.write(USAGE)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
