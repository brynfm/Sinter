"""Sinter's own root, `~/.sinter`, and the launcher, `~/.agents/sinter/run.py`: files several tools share, in a record of
their own. RECORD lists the tools that use them and the bytes Sinter wrote; MARK makes the folder a root and names no
tool. Both are read and written here only, and no tool's own record lists any of these files.
An install's files stay items of its one plan (plan); an uninstall takes out what no other tool needs (plan_release).
A tool counts while its install record is there."""
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import config, roots
from sinterlib import plan as planning
from sinterlib.config import CODEX, Refusal, Want, posix
from sinterlib.harness import TOOL_NAMES
from sinterlib.old_names import NEW_STATE
from sinterlib.roots import OWN, has_record

SCHEMA = 1
RECORD, LAUNCHER = '.agents/sinter/root.json', '.agents/sinter/run.py'
MARK = f'{OWN}/{NEW_STATE}/installed.json'
SKILLS_DIR = f'{OWN}/skills/'
LAUNCHER_SOURCE = 'harness/launcher/run.py'
SESSIONS = 'sessions'  # always there: its scripts serve the rules (`busy`) whatever the list names
DAMAGED = ('{path} is not a record Sinter can read ({why}). It lists the tools using Sinter\'s scripts in ~/.sinter: put '
           'back a good copy, or move it aside and install Sinter for Codex once more. Nothing was changed.')

MISSING = "The record of Sinter's shared scripts is missing: {path}."
OTHER_DAMAGED = ('{path}, the install record of Sinter for {tool}, is not one Sinter can read ({why}). {tool} uses the '
                 'shared scripts too. Put back a good copy, or move it aside and install Sinter for {tool} again. '
                 'Nothing was changed.')


@dataclass(frozen=True)
class OwnRecord:
    tools: dict = field(default_factory=dict)  # tool -> {'skills': [folder in the root, ...], 'root': where it works}
    files: dict = field(default_factory=dict)  # id -> sha256 of the bytes Sinter wrote
    pending: dict = field(default_factory=dict)  # the same, of a write that has begun and not ended


def owns(item_id: str) -> bool:
    return item_id in (RECORD, LAUNCHER) or item_id.startswith(f'{OWN}/')


def _folder(item_id: str) -> str | None:
    """`.sinter/skills/<name>/<file...>` -> <name>; any other id -> None."""
    parts = item_id.split('/')
    return parts[2] if item_id.startswith(SKILLS_DIR) and len(parts) >= 4 else None


def _needed(tools: Mapping, item_id: str) -> bool:
    if item_id == LAUNCHER:
        return bool(tools)
    return any(_folder(item_id) in entry['skills'] for entry in tools.values())


# --- the record ------------------------------------------------------------------------------------------------------

def _is_plain(value) -> bool:
    return isinstance(value, str) and '\\' not in value and all(part not in ('', '.', '..') for part in value.split('/'))


def _is_tool(entry) -> bool:
    return isinstance(entry, dict) and isinstance(entry.get('root'), str) and isinstance(entry.get('skills'), list) \
        and all(_is_plain(name) and '/' not in name for name in entry['skills'])


def _is_files(value) -> bool:
    return isinstance(value, dict) and all(
        _is_plain(item_id) and (item_id == LAUNCHER or _folder(item_id)) and isinstance(sha, str)
        for item_id, sha in value.items())


def load(home: Path) -> OwnRecord:
    """None yet -> what an install from before it recorded. Damaged -> Refusal: guessing would orphan files or delete
    another tool's."""
    path = Path(home) / RECORD
    if not path.exists():
        return _old_install(Path(home))
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise Refusal(DAMAGED.format(path=posix(path), why=str(error))) from None
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise Refusal(DAMAGED.format(path=posix(path), why=f'schema is not {SCHEMA}'))
    record = OwnRecord(data.get('tools'), data.get('files'), data.get('pending', {}))
    if not isinstance(record.tools, dict) or not all(map(_is_tool, record.tools.values())):
        raise Refusal(DAMAGED.format(path=posix(path), why='"tools" is not a list of skills and a root per tool'))
    if not _is_files(record.files) or not _is_files(record.pending):
        raise Refusal(DAMAGED.format(path=posix(path), why='"files" is not a sha per file'))
    return record


def _old_install(home: Path) -> OwnRecord:
    """Codex's install recorded its root's files itself, or, stopped at its first try, only in its backups. Once RECORD
    is there, those ids count for nobody."""
    from sinterlib import codex, codex_checks  # here: codex loads this module
    data = _data_folder(home, CODEX)

    def scripts(files: Mapping) -> dict:
        return {item_id: sha for item_id, sha in files.items() if item_id.startswith(f'{OWN}/') and item_id != MARK}

    files = scripts(planning.load_record(data).files)
    stopped = {item_id: sha for item_id, sha in scripts(codex_checks.stopped_files(data)).items()
               if codex.inside_prefixes(home, item_id)}
    skills = sorted({name for name in map(_folder, files) if name})
    return OwnRecord({CODEX: {'skills': skills, 'root': posix(home / OWN)}} if files else {}, files, stopped)


def missing_line(home: Path) -> str | None:
    """RECORD is gone though an install wrote it: what it listed would read as the user's. An install stopped before RECORD
    has written neither file, an uninstall removes both before it, and one from before RECORD lists its own ids."""
    path = home / RECORD
    if path.exists() or not any((home / item_id).is_file() for item_id in (LAUNCHER, MARK)):
        return None
    old = _old_install(home)
    is_stopped_old = old.pending and not (home / LAUNCHER).is_file()  # whoever writes LAUNCHER wrote RECORD before it
    return None if old.files or is_stopped_old else MISSING.format(path=posix(path))


def _json(data: dict) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


def record_json(record: OwnRecord) -> bytes:
    return _json({'schema': SCHEMA, 'tools': dict(sorted(record.tools.items())),
                  'files': dict(sorted(record.files.items())),
                  **({'pending': dict(sorted(record.pending.items()))} if record.pending else {})})


def _data_folder(home: Path, tool: str) -> Path:
    return config.harness_dirs({'USERPROFILE': str(home)}, tool)[1]


def _others(home: Path, record: OwnRecord, tool: str) -> dict:
    return {name: entry for name, entry in record.tools.items()
            if name != tool and planning.record_path(_data_folder(home, name)).is_file()}


def _known(home: Path, record: OwnRecord) -> dict:
    """{id: sha} each file is judged by: a stopped write's where its bytes are there, else the recorded one."""
    from sinterlib.codex_checks import live_sha  # here: it loads codex, which loads this module
    return {**record.files, **{item_id: sha for item_id, sha in record.pending.items()
                               if live_sha(home, item_id) == sha}}


def tool_files(home: Path, tool: str) -> dict:
    """The recorded files `tool` uses (its check reads them)."""
    record = load(home)
    uses = {tool: record.tools[tool]} if tool in record.tools else {}
    return {item_id: sha for item_id, sha in record.files.items() if _needed(uses, item_id)}


def works_there(home: Path, tool: str) -> bool:
    """Whether `tool` was last installed to work from `~/.sinter`."""
    entry = load(home).tools.get(tool)
    return entry is not None and roots._same(Path(entry['root']), Path(home) / OWN)


def _mark(sinter: str, machine: str, level: str) -> bytes:
    return _json({'schema': SCHEMA, 'sinter': sinter, 'machine': machine, **({'level': level} if level else {})})


def _recorded_mark(home: Path, tool: str) -> bytes:
    """MARK from `tool`'s install record; Refusal where that cannot say it."""
    path = planning.record_path(_data_folder(home, tool))
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        why = '' if isinstance(data, dict) else 'it is no JSON object'
    except (OSError, ValueError) as error:
        data, why = {}, str(error)
    sinter, machine, level = (data.get(key) for key in ('sinter', 'machine', 'level')) if not why else ('', '', '')
    if not why and not all(isinstance(value, str) and value for value in (sinter, machine)):
        why = '"sinter" or "machine" is no text'
    if why:
        raise Refusal(OTHER_DAMAGED.format(path=posix(path), tool=TOOL_NAMES.get(tool, tool), why=why))
    return _mark(sinter, machine, level if isinstance(level, str) else '')


# --- an install ------------------------------------------------------------------------------------------------------

def _folders(ctx, skills: list[str]) -> list[str]:
    return list(dict.fromkeys([*skills, SESSIONS])) if ctx.kind == 'own' else []


def files(ctx, skills: list[str]) -> dict[str, Want]:
    """The launcher; where Claude Code has no Sinter also `skills` and the sessions skill, whole and byte for byte as
    Claude's install lays them."""
    try:
        out = {LAUNCHER: Want((ctx.sinter / LAUNCHER_SOURCE).read_bytes(), LAUNCHER_SOURCE)}
    except OSError:
        raise Refusal(f'{LAUNCHER_SOURCE} is missing in {posix(ctx.sinter)}. Nothing was written.') from None
    names = _folders(ctx, skills)
    wanted = config.skills_wanted(replace(ctx, machine={**ctx.machine, 'skills': names, 'third_party': []}))
    return {**out, **{f'{OWN}/{item_id}': want for item_id, want in wanted.items()}}


@dataclass(frozen=True)
class OwnPlan:
    """One tool's install, as far as these files go."""
    ctx: object
    tool: str
    main: str | None  # the main tool once this install is done
    folders: list
    record: OwnRecord  # as it is, its `files` as _known has them
    others: dict  # the other tools that count

    @property
    def home(self) -> Path:
        return Path(self.ctx.values['home'])

    @property
    def judged(self) -> dict:
        """{id: sha} the plan judges by. A file only another tool needs is left out, so never touched."""
        return {item_id: sha for item_id, sha in self.record.files.items()
                if item_id == LAUNCHER or _folder(item_id) in self.folders or not _needed(self.others, item_id)}

    def _after(self, items: list) -> OwnRecord:
        written = {item.id: planning.sha(item.new) for item in items
                   if owns(item.id) and item.id not in (RECORD, MARK) and item.new is not None}
        theirs = {item_id: sha for item_id, sha in self.record.files.items() if item_id not in self.judged} \
            if (self.home / OWN).exists() else {}  # gone: an arrival moved the folder aside whole
        entry = {'skills': sorted(self.folders), 'root': self.ctx.values['claude_config']}
        return OwnRecord({**self.others, self.tool: entry}, {**theirs, **written})

    def _mark_item(self) -> planning.Item | None:
        """MARK is never judged by its bytes: any tool's install writes it."""
        if self.ctx.kind != 'own':
            return None  # one that is there goes aside with its folder (store_move's arrival)
        level = self.ctx.machine.get('profile', {}).get('tier', '')
        mark = _recorded_mark(self.home, self.main) if self.main in self.others \
            else _mark(posix(self.ctx.sinter), self.ctx.machine_name, level)
        return _written(MARK, _bytes(self.home / MARK), mark)

    def with_records(self, items: list) -> list:
        """The plan's items with RECORD's and MARK's after this module's last wanted one."""
        at = 1 + max(index for index, item in enumerate(items) if owns(item.id) and item.new is not None)
        record = _written(RECORD, _bytes(self.home / RECORD), record_json(self._after(items)))
        return [*items[:at], record, *filter(None, [self._mark_item()]), *items[at:]]

    def first_part(self, items: list) -> applying.FirstPart:
        """Written before every other file: RECORD with `pending`, the files, RECORD, MARK, RECORD without `pending`. So
        a stop at any point leaves files the next install of any tool knows. The tool's `root` changes last of all: until
        then store_handover has this install run again."""
        changed = {item.id: item for item in items if owns(item.id) and item.action in planning.CHANGES}
        pending = {item_id: planning.sha(item.new) for item_id, item in changed.items()
                   if item_id not in (RECORD, MARK) and item.new is not None}

        # Sinter's bytes that no record lists yet (RECORD was lost): else a stop here leaves them to nobody
        found = {item.id: planning.sha(item.new) for item in items if owns(item.id) and item.action == planning.SAME
                 and item.id not in (RECORD, MARK)}

        def begin() -> None:
            if pending:
                self._write(RECORD, record_json(replace(self.record, files={**self.record.files, **found},
                                                        pending=pending)))

        after = self._after(items)
        before = self.record.tools.get(self.tool, after.tools[self.tool])['root']
        saved = replace(after, tools={**after.tools, self.tool: {**after.tools[self.tool], 'root': before}})

        def save() -> None:
            if pending or RECORD in changed:
                self._write(RECORD, record_json(replace(saved, pending=pending)))
            if MARK in changed:
                self._write(MARK, changed[MARK].new)
            if pending:
                self._write(RECORD, record_json(saved))

        def finish() -> None:
            if saved != after:
                self._write(RECORD, record_json(after))

        return applying.FirstPart(owns, save, RECORD, begin, finish, (RECORD, MARK))

    def _write(self, item_id: str, data: bytes) -> None:
        applying.write_bytes(self.home / item_id, data)


def _bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _written(item_id: str, live: bytes | None, new: bytes) -> planning.Item:
    action = planning.ADD if live is None else planning.SAME if live == new else planning.REPLACE
    return planning.Item(item_id, action, live, new)


def plan(ctx, tool: str, skills: list[str], main: str | None) -> OwnPlan:
    home = Path(ctx.values['home'])
    record = load(home)
    return OwnPlan(ctx, tool, main, _folders(ctx, skills), replace(record, files=_known(home, record)),
                   _others(home, record, tool))


# --- an uninstall ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Release:
    """What goes with one tool. Worked out anew before each step, so a stopped uninstall goes on when it is run again."""
    home: Path
    files: dict  # {id: sha} no other tool needs
    rest: OwnRecord  # the record without the tool
    mark: bytes | None  # what MARK says once the tool is gone; None: no other tool works from the root

    def root_paths(self) -> list[Path]:
        """What goes from `~/.sinter`; with no tool left there MARK first (then it is no root), Sinter's logs and the
        main tool's file too."""
        root, found = self.home / OWN, []
        if self.mark is None:
            if any(map(_folder, self.files)) or not has_record(root):
                mark = self.home / MARK
                found += [*([mark] if mark.is_file() else []), *_state_files(root)]
        return found + _with_compiled(self.home, self.files)

    def recorded(self) -> dict:
        """{id: sha} of every file this takes out or writes; MARK's and RECORD's as they are: never judged."""
        whole = [path.relative_to(self.home).as_posix() for path in (self.home / RECORD, *self.root_paths())]
        shas = {item_id: planning.sha(data) for item_id in (RECORD, MARK)
                if item_id in whole and (data := _bytes(self.home / item_id)) is not None}
        return {**self.files, **shas}

    def clear_root(self) -> None:
        """Removes root_paths, then every empty folder, `~/.sinter` last. Nothing else goes."""
        for path in self.root_paths():
            path.unlink(missing_ok=True)
        root = self.home / OWN
        if not root.is_dir() or config.is_link(root):
            return
        folders = [path for path in walk(root) if path.is_dir() and not config.is_link(path)]
        for folder in [*reversed(folders), root]:
            if not any(folder.iterdir()):
                folder.rmdir()

    def leave(self) -> None:
        """The launcher and RECORD, last; another tool left: RECORD without this one, then MARK."""
        path = self.home / RECORD
        if self.rest.tools:
            applying.write_bytes(path, record_json(self.rest))
            if self.mark is not None:
                applying.write_bytes(self.home / MARK, self.mark)
            return
        if LAUNCHER in self.files:
            (self.home / LAUNCHER).unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        if path.parent.is_dir() and not any(path.parent.iterdir()):
            path.parent.rmdir()


def _mark_without(home: Path, others: Mapping) -> bytes | None:
    """MARK from the record of the main tool among `others`, else of the first one that works from the root."""
    from sinterlib import main_tool  # here: it loads the plan's modules
    there = [tool for tool, entry in others.items() if entry['skills']]
    if not there:
        return None
    main = main_tool.read(home / OWN)
    return _recorded_mark(home, main if main in there else there[0])


def plan_release(home: Path, tool: str) -> Release:
    """Refusal for a damaged record, this one or the one MARK is to come from: before anything is removed."""
    record = load(home)
    known, others = _known(home, record), _others(home, record, tool)
    rest = {item_id: sha for item_id, sha in known.items() if _needed(others, item_id)}
    # a stopped write's file edited since is in no `known`: its id refuses the uninstall
    going = {item_id: sha for item_id, sha in {**record.pending, **known}.items() if not _needed(others, item_id)}
    return Release(Path(home), going, OwnRecord(others, rest), _mark_without(home, others))


# --- what is in the root ---------------------------------------------------------------------------------------------

def walk(folder: Path):
    """Every entry under `folder`, links named and never entered (config.is_link: junctions too)."""
    for path in sorted(folder.iterdir()):
        yield path
        if path.is_dir() and not config.is_link(path):
            yield from walk(path)


def own_logs(state: Path) -> list[Path]:
    """Sinter's own log, cache and locks in the state folder: nobody's data."""
    from sinterlib.publish_checks import _skill_module  # here: these load the scripts that write them
    from sinterlib.update_check import APPLY_LOCK, CHECK_LOCK
    from sinterlib.update_notice import CACHE
    calls = _skill_module('sessions_calls').CALLS_FILE
    found = [state / name for name in (calls, f'{calls}.1', CACHE, CHECK_LOCK, APPLY_LOCK)]
    return [path for path in found if path.is_file() and not config.is_link(path)]


def _state_files(root: Path) -> list[Path]:
    """Sinter's own beside MARK: its logs, what a stopped move left, the main tool's file whatever word it holds."""
    from sinterlib import main_tool, store_move  # here: both load modules that load this one
    return [*own_logs(root / NEW_STATE), *store_move.left_temp_files(root / NEW_STATE),
            *(path for path in (root / store_move.JOURNAL, main_tool.file(root))
              if path.is_file() and not config.is_link(path))]


def _with_compiled(home: Path, item_ids) -> list[Path]:
    """The scripts of `item_ids` and what Python compiled beside them."""
    found = []
    for item_id in item_ids:
        if not item_id.startswith(SKILLS_DIR):
            continue
        path = home / item_id
        found.append(path)
        caches = path.parent / '__pycache__'
        # The name first: a skill of 350 scripts asked the disk 120,000 times.
        if path.suffix == '.py' and caches.is_dir() and not config.is_link(caches):
            found += [caches / name for name in sorted(os.listdir(caches))
                      if name.startswith(f'{path.stem}.') and '.pyc' in name
                      and (caches / name).is_file() and not config.is_link(caches / name)]
    return found


def kept(home: Path) -> list[str]:
    """What is the user's in the own root, home-relative: each entry of its state folder, else each file."""
    root = home / OWN
    if not root.is_dir() or config.is_link(root):
        return []
    sinters = {home / MARK, *_state_files(root), *_with_compiled(home, _known(home, load(home)))}
    left = [path.relative_to(home) for path in walk(root) if path not in sinters
            and (config.is_link(path) or not path.is_dir())]
    return list(dict.fromkeys('/'.join(path.parts[:3] if path.parts[1] == NEW_STATE else path.parts) for path in left))
