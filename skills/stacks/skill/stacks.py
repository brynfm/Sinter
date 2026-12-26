"""Stacks index and entries: shipped stacks and pieces merged with one organisation folder (spec
docs/2026-12-11-j460-org-stacks-design.md).

Commands: `index` (merged index, exit 0 whatever the organisation folder holds), `show NAME` (one entry; exit 2 for an
unknown or bad name), `check [FOLDER]` (every problem and warning in an organisation folder; exit 1 for a problem, never for a
warning), `register FOLDER` and `forget` (the machine list). Stdlib only, Python 3.10; runs alone from the installed skill folder. Nothing from the
organisation folder is imported or run; the one file it may ever write is <config>/sinter/stacks.json.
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
ORG_KEYS = ('name', 'hide')  # any other key in ORG_FILE is ignored (index warns, check reports it)
MAX_ENTRY_BYTES = 256 * 1024
NAME = re.compile(r'[a-z0-9-]+')
CONTROL = re.compile(r'[\x00-\x1f\x7f]')  # stripped from organisation text a terminal shows
INDEX_LINE = re.compile(r'- \[([a-z0-9-]+)\]\((stacks|pieces)/([a-z0-9-]+)\.md\) (stack|piece), ([a-z]+): (.*)')
MISSING_NOTE = 'organisation folder not on this machine'
EXAMPLE_PREFIX = 'example-'  # the admin template's entries: check flags one left in a real folder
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


def machine_list_path(env: Mapping[str, str]) -> Path:
    return state_dir(config_root(env)) / LIST_NAME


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
    path = config_root(env) / STATE_NAME / LIST_NAME  # named in the warning when resolving the state folder fails
    try:
        path = machine_list_path(env)  # state_dir stats: 3.10-3.12 raise on EACCES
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


def _error_name(error: Exception) -> str:
    code = getattr(error, 'errno', None)
    return errno.errorcode.get(code, type(error).__name__) if code else type(error).__name__


def unusable(folder: Path, env: Mapping[str, str]) -> str | None:
    """Why a configured folder cannot be read now: refused, or unreachable (an OSError such as a stale network
    mount). None = usable; a missing folder is usable (header note, not a warning)."""
    try:
        reason = refused(folder, env)
        folder.is_dir()  # reachability probe: EIO, ESTALE, EACCES raise here on 3.10-3.13
    except (OSError, RuntimeError) as error:  # Python 3.10 resolve() raises RuntimeError on a symlink loop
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
    """The configured organisation source, UNCHECKED: a refused or unreachable folder is still returned. Callers
    choose: `find_source(env, check=True)` (index, show, check without a folder) applies the refusal and fallback."""
    return find_source(env)[0]


def refused(folder: Path, env: Mapping[str, str]) -> str | None:
    """Why an organisation folder may not be used (resolved inside <config>, a Sinter checkout or the tree this script
    was installed in), else None."""
    resolved = folder.resolve()
    config = config_root(env).resolve()
    if resolved == config or config in resolved.parents:
        return f'inside the folder Sinter works from, {config.as_posix()}'
    if inside_sinter_checkout(resolved):
        return 'inside a Sinter checkout'
    tree = installed_tree()
    if tree is not None and (resolved == tree or tree in resolved.parents):
        return f'inside the installed Sinter folder {tree.as_posix()}'
    return None


def installed_tree() -> Path | None:
    """The tree an install put this script in (<tree>/skills/stacks/stacks.py): <config> for Claude, the plugin
    folder for Antigravity, whose install manages every file there. None for a dev checkout (its own rule)."""
    return HERE.parents[1].resolve() if HERE.parent.name == 'skills' else None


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
    return ' '.join(CONTROL.sub('', ' '.join(text.split())).split())[:cap].rstrip()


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
    warnings = [f'{path.as_posix()} key {key!r} is not one of {", ".join(ORG_KEYS)}: ignored'
                for key in sorted(set(data) - set(ORG_KEYS))]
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


def read_entry(path: Path, root: Path) -> tuple[str | None, str | None]:
    """(text, None) or (None, why it cannot be read): resolves outside the folder, too large, unreadable."""
    try:
        if not path.resolve().is_relative_to(root):
            return None, 'resolves outside the organisation folder'
        return read_text(path), None
    except TooLarge:
        return None, f'is over {MAX_ENTRY_BYTES // 1024} KB'
    except (OSError, UnicodeDecodeError, RuntimeError) as error:
        return None, f'unreadable ({_error_name(error)})'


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
            text, why = read_entry(path, root)
            if text is None:
                warnings.append(f'{shown} {why}: skipped')
                continue
            try:
                fields, body = stacks_rules.split_front(text)
            except ValueError as error:
                warnings.append(f'{shown} frontmatter does not parse ({error}): skipped')
                continue
            stem, name = path.stem, fields.get('name', '')
            description = clean(fields.get('description', ''), cap)
            if not NAME.fullmatch(name) or name != stem:
                warnings.append(f'{shown} name {name!r} is not the file name: skipped')
            elif fields.get('kind') != kind:
                warnings.append(f'{shown} kind {fields.get("kind")!r} does not match its folder: skipped')
            elif fields.get('realm') not in stacks_rules.REALMS:
                warnings.append(f'{shown} realm {fields.get("realm")!r} is not a known realm: skipped')
            elif not description:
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
                entries.append(Entry(name, kind, fields['realm'], status, description, path, True))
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
    except (OSError, RuntimeError) as error:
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


class CheckRefused(Exception):
    """`check` has no folder to look at: none set, refused, or not a folder here."""


def _checked_folder(folder: Path | None, env: Mapping[str, str]) -> tuple[Path, list[str]]:
    """The folder to check and problems found choosing it. An explicit folder skips the refused-folder rule (an admin
    checks a template anywhere); none = the active source, refusal applies."""
    found: list[str] = []
    if folder is None:
        source, found = find_source(env, check=True)
        if source is None:
            raise CheckRefused('; '.join(found) or f'no organisation folder is set ({ORG_ENV}, or stacks.py register)')
        folder = source.folder
    try:
        usable = folder.is_dir()
    except (OSError, RuntimeError) as error:
        raise CheckRefused(f'{folder.as_posix()} unreachable ({_error_name(error)})') from error
    if not usable:
        raise CheckRefused(f'{folder.as_posix()} is not a folder on this machine')
    return folder, found


@dataclass
class Findings:
    """What `check` found: problems fail it (exit 1); warnings are advice an admin may accept."""
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _description_findings(shown: str, description: str, cap: int, found: Findings) -> None:
    """What index does to a description: drops one only control characters made, cuts one past `cap`."""
    if description and not clean(description, cap):
        found.problems.append(f'{shown}: description: empty after removing control characters')
    elif len(clean(description, len(description))) > cap:
        found.warnings.append(f'{shown}: description longer than {cap} characters: the index cuts it')


def _stray_findings(folder: Path, found: Findings) -> None:
    """Files index never lists. Under stacks/ and pieces/: a subfolder or a non-.md file = problem. Beside them: a
    folder = warning (an organisation repository may keep others, CI scripts say). Dot names skipped (.git, .github)."""
    kind_folders = set(stacks_rules.KINDS.values())
    try:
        for path in sorted(folder.iterdir()):
            if path.name.startswith('.'):
                continue
            if path.name in kind_folders and path.is_dir():
                found.problems.extend(
                    f'{path.name}/{inner.name}: {"a folder" if inner.is_dir() else "not a .md file"}, index never '
                    'lists it' for inner in sorted(path.iterdir())
                    if not inner.name.startswith('.') and (inner.is_dir() or inner.suffix != '.md'))
            elif path.is_dir():
                found.warnings.append(f'{path.name}/: not stacks/ or pieces/, index never lists its files')
    except OSError as error:
        found.problems.append(f'{folder.as_posix()}: unreadable ({_error_name(error)})')


def _entry_findings(folder: Path, shipped: dict[tuple[str, str], Entry], cap: int,
                    findings: Findings) -> list[tuple[str, str, str]]:
    """Problems and warnings of every organisation entry file into `findings`; (shown, kind folder, body) of those
    that parsed."""
    problems, parsed, names, root = findings.problems, [], {}, folder.resolve()
    for kind_folder in stacks_rules.KINDS.values():
        try:
            paths = sorted((folder / kind_folder).glob('*.md'))
        except OSError as error:
            problems.append(f'{kind_folder}/: unreadable ({_error_name(error)})')
            continue
        for path in paths:
            shown, stem = f'{kind_folder}/{path.name}', path.stem
            text, why = read_entry(path, root)
            if text is None:
                problems.append(f'{shown}: {why}')
                continue
            try:
                fields, body = stacks_rules.split_front(text)
            except ValueError as error:
                problems.append(f'{shown}: frontmatter does not parse ({error})')
                continue
            parsed.append((shown, kind_folder, body))
            found = [] if NAME.fullmatch(stem) else ['file name is not a-z, 0-9, -']
            found += stacks_rules.structural_problems(fields, body, stem, kind_folder)
            _description_findings(shown, fields.get('description', ''), cap, findings)
            if stem.startswith(EXAMPLE_PREFIX):
                found.append(f'name starts with {EXAMPLE_PREFIX}: an entry left over from the template')
            if any(stem == name for _, name in shipped):
                found.append(f'name {stem!r} is a shipped entry (hide the shipped one, rename this one)')
            if stem in names:
                found.append(f'name {stem!r} is already {names[stem]}')
            names.setdefault(stem, shown)
            problems.extend(f'{shown}: {problem}' for problem in found)
    return parsed


def _link_problems(parsed: list[tuple[str, str, str]], org_names: set[tuple[str, str]],
                   shipped: dict[tuple[str, str], Entry], hidden: set[str]) -> list[str]:
    problems = []
    for shown, _, body in parsed:
        for target in sorted(set(stacks_rules.linked_names(body))):
            if target not in org_names and target not in shipped:
                problems.append(f'{shown}: links ../{target[0]}/{target[1]}.md: no such entry '
                                '(organisation or shipped)')
            elif target in shipped and target[1] in hidden:
                problems.append(f'{shown}: links {target[1]!r}, which {ORG_FILE} hides')
    return problems


def _shipped_link_warnings(shipped: dict[tuple[str, str], Entry], hidden: set[str]) -> list[str]:
    """A visible shipped stack that links an entry the organisation hid: a warning, never a failure (the admin hides
    the stack too, or accepts it: sessions say the piece is hidden)."""
    warnings = []
    for entry in shipped.values():
        if entry.kind != 'stack' or entry.name in hidden:
            continue
        try:
            body = stacks_rules.split_front(read_text(entry.path))[1]
        except (OSError, UnicodeDecodeError, TooLarge, ValueError):
            continue  # shipped files are Sinter's own; the repo's tests cover them
        warnings.extend(f'shipped stack {entry.name!r} links {name!r}, which {ORG_FILE} hides: hide the stack too, '
                        'or accept it' for _, name in sorted(set(stacks_rules.linked_names(body))) if name in hidden)
    return warnings


def check(folder: Path | None, env: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """(problems, warnings) in an organisation folder, one line each naming the file or entry; no problems = sound
    (warnings are advice an admin may accept). Reads only. folder None = the active source; CheckRefused when there
    is nothing to check."""
    folder, problems = _checked_folder(folder, env)
    shipped_list, _ = shipped_entries()
    shipped = {(stacks_rules.KINDS[entry.kind], entry.name): entry for entry in shipped_list}
    cap = max((len(entry.description) for entry in shipped_list), default=0)
    _, hide, org_problems = read_org_file(folder, cap)
    shipped_names = {name for _, name in shipped}
    hidden = set(hide) & shipped_names
    problems += org_problems
    problems += [f'{ORG_FILE}: hides {name!r}, no shipped entry has that name' for name in hide
                 if name not in shipped_names]
    findings = Findings(problems)
    parsed = _entry_findings(folder, shipped, cap, findings)
    _stray_findings(folder, findings)
    org_names = {(kind_folder, Path(shown).stem) for shown, kind_folder, _ in parsed}
    findings.problems += _link_problems(parsed, org_names, shipped, hidden)
    return findings.problems, findings.warnings + _shipped_link_warnings(shipped, hidden)


PLAIN_TERMINAL = ('{path} cannot be written from here (read-only or not permitted, as in a sandboxed shell): run '
                  'this command in a plain terminal')


def write_atomic(path: Path, text: str) -> None:
    """Whole file text, temp file beside it + os.replace; the folder is created. OSError raises."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'{path.name}.tmp{os.getpid()}')
    try:
        temp.write_text(text, encoding='utf-8')
        os.replace(temp, path)
    finally:
        try:
            temp.unlink()
        except OSError:
            pass


def _write_failure(error: OSError, path: Path) -> tuple[int, str]:
    if isinstance(error, PermissionError) or error.errno in (errno.EROFS, errno.EACCES, errno.EPERM):
        return 2, f'{PLAIN_TERMINAL.format(path=path.as_posix())} ({_error_name(error)})'
    return 2, f'{path.as_posix()} could not be written ({_error_name(error)}); nothing changed'


def register(folder: str, env: Mapping[str, str]) -> tuple[int, str]:
    """(exit, message). Validates the folder (absolute or ~/, exists, not refused), then writes the machine list."""
    configured = env.get('CLAUDE_CONFIG_DIR')
    if configured and not re.match(r'[/\\]|[A-Za-z]:[/\\]', configured):
        # j462: Claude Code uses it as written (no ~ expansion); a list under a relative folder is found from one cwd
        return 2, (f'CLAUDE_CONFIG_DIR is {configured!r}, not an absolute path: Claude Code uses it as written, '
                   'relative to the folder it starts in. Set it to an absolute folder, then register again')
    path = expand(folder)
    if path is None:
        return 2, f'{folder!r} is not an absolute or ~/ path'
    reason = unusable(path, env)
    if reason:
        return 2, f'{path.as_posix()} refused: {reason}'
    if not path.is_dir():
        return 2, f'{path.as_posix()} is not a folder on this machine'
    target = config_root(env) / STATE_NAME / LIST_NAME  # named in the failure when resolving the state folder fails
    try:
        target = machine_list_path(env)
        write_atomic(target, json.dumps({'org': folder}, indent=2) + '\n')
    except OSError as error:
        return _write_failure(error, target)
    return 0, f'registered {folder} in {target.as_posix()}{_env_note(env)}'


def _env_note(env: Mapping[str, str]) -> str:
    """register and forget: whether SINTER_ORG_STACKS overrides the machine list now. Wins only when set AND usable
    (find_source's rule: an unusable value falls back to the list)."""
    if not env.get(ORG_ENV, '').strip():
        return ''
    source, _ = find_source(env, check=True)
    if source is not None and source.kind == ENV_SOURCE:
        return f'; note: {ORG_ENV} is set and wins over the machine list'
    return f'; note: {ORG_ENV} is set but unusable (not an absolute or ~/ path, refused or unreachable): ignored'


def forget(env: Mapping[str, str]) -> tuple[int, str]:
    """(exit, message). Removes the machine list; none there = exit 0, nothing registered."""
    target = config_root(env) / STATE_NAME / LIST_NAME  # named in the failure when resolving the state folder fails
    try:
        target = machine_list_path(env)
        if not target.is_file():
            return 0, f'nothing registered{_env_note(env)}'
        target.unlink()
    except OSError as error:
        return _write_failure(error, target)
    return 0, f'forgot the organisation folder in {target.as_posix()}{_env_note(env)}'


USAGE = 'usage: stacks.py index | show NAME | check [FOLDER] | register FOLDER | forget\n'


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
    if argv[:1] == ['check'] and len(argv) <= 2:
        try:
            problems, warnings = check((expand(argv[1]) or Path(argv[1])) if len(argv) == 2 else None, os.environ)
        except CheckRefused as error:
            sys.stderr.write(f'stacks.py: {error}\n')
            return 2
        sys.stderr.write(''.join(f'{problem}\n' for problem in problems))
        sys.stderr.write(''.join(f'warning: {warning}\n' for warning in warnings))
        if problems:
            return 1
        count = f' ({len(warnings)} warning{"" if len(warnings) == 1 else "s"})' if warnings else ''
        sys.stdout.write(f'check: no problems{count}\n')
        return 0
    if (len(argv) == 2 and argv[0] == 'register') or argv == ['forget']:
        code, message = register(argv[1], os.environ) if argv[0] == 'register' else forget(os.environ)
        (sys.stdout if code == 0 else sys.stderr).write(f'{message}\n')
        return code
    sys.stderr.write(USAGE)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
