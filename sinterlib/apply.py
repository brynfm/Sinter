"""Writing a plan: backup first, files (SKILL.md last), removals, settings, CLAUDE.md, the record."""
import dataclasses
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from sinterlib import config
from sinterlib import plan as planning
from sinterlib import proven, store_hash
from sinterlib import settings as owned_settings
from sinterlib.adopt import ANTIGRAVITY_PATH_MARKS, _drop_skill, adopt, keep_local  # noqa: F401 (existing callers)
from sinterlib.config import (CLAUDE, CLAUDE_MD, LOCAL, NO_GIT, SANDBOX_RULE, Refusal, local_list, machine_source,
                              only_caches, posix, read_json, worktree_text)
from sinterlib.old_names import OLD_FIRST_BACKUP_MARK

VERSION_FILE = 'VERSION'
REPLACE_TRIES = 10
REPLACE_PAUSE_SECONDS = 0.05  # os.replace fails on Windows while another process has the old file open
TEMP_MAX_AGE_SECONDS = 24 * 3600
BACKUPS_KEPT = 20  # newest; the before-Sinter ones (FIRST_BACKUP_MARK) stay as well
FIRST_BACKUP_MARK = 'BEFORE-SINTER.txt'
FORMER_FIRST_BACKUP_MARK = OLD_FIRST_BACKUP_MARK  # reader: the mark an old install wrote
FIRST_BACKUP_TEXT = ('This machine before Sinter was first installed: its files and settings.json as they were. Kept for '
                     'good; sinter.py uninstall restores from here.\n')
FIRST_BACKUP_TEXTS = {config.CODEX: (  # F-11: Codex backs up no settings.json, and its uninstall removes this folder
    'This home before Sinter for Codex was first installed: the files the install replaced, as they were. '
    'sinter.py uninstall --harness codex puts your AGENTS.md text back from ~/.codex/sinter/own.md, then removes this '
    'folder with the rest of ~/.codex/sinter.\n'),
    config.PI: ("Pi's agent folder before Sinter for Pi was first installed: the files the install replaced, as they were. "
                'sinter.py uninstall --harness pi puts your AGENTS.md text back from sinter/own.md and leaves this folder: '
                'copy any other file back yourself.\n')}
MANIFEST = 'apply.json'  # j172 D5: what an apply writes, in its backup folder; rollback reads it
INSTALL_DONE_MARK = 'INSTALLED.txt'  # an install's folder once its record is written; none = it stopped (final I1)
ROLLBACK_DONE_MARK = 'ROLLED-BACK.txt'  # a rollback's folder once all of it is written (rollback.DONE_MARK)
UNINSTALL_MARK = 'UNINSTALLING.txt'  # an uninstall's folder, before its first live write: rollback never looks past it
MISSING_FILE = object()  # a folder where a file was written: never the state an install left
BACKUP_NAME = re.compile(r'(\d{4}-\d{2}-\d{2}_\d{6})(?:_(\d+))?')  # <date>_<time>, then _2, _3 in one second
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
def _replace(source: str, target: Path):
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_PAUSE_SECONDS)


def _sweep_temp(path: Path):
    """A write stopped part way leaves <name>.<random>.tmp; one a day old is no running install's. Only ours:
    other programs' .tmp files in the config dir are theirs."""
    for temp in path.parent.glob(f'{path.name}.*.tmp'):
        try:
            if time.time() - temp.stat().st_mtime > TEMP_MAX_AGE_SECONDS:
                temp.unlink()
        except OSError:
            pass


def _mode(path: Path, data: bytes = b'') -> int:
    """The target's own mode, or a new file's usual one: mkstemp makes 0600, which os.replace would keep. A script
    (`#!` first) also gets execute bits where it has read bits: a skill runs its own scripts (j361)."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    return mode | (mode & 0o444) >> 2 if data.startswith(b'#!') else mode


def write_bytes(path: Path, data: bytes):
    """Atomic: a temporary file beside the target, moved into place, so no reader sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _sweep_temp(path)
    mode = _mode(path, data)
    descriptor, temp = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(data)
        os.chmod(temp, mode)
        _replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def sinter_version(sinter: Path) -> str:
    """The record's name for the installed Sinter: the commit when `sinter` is a clone's top folder; else VERSION's first
    line (`pack` adds it to a zip: `<sha> <YYYY-MM-DD>`); else `no git` (GitHub's Download ZIP). A zip unpacked inside
    another repo is not that repo's commit: git answers with a prefix there (proven.own_commits, the one repo guard)."""
    found = proven.own_commits(sinter, 'HEAD')
    if found:
        return found[0]
    try:
        lines = (sinter / VERSION_FILE).read_text(encoding='utf-8-sig').splitlines()
    except (OSError, ValueError):
        lines = []
    return lines[0].strip() if lines and lines[0].strip() else NO_GIT


def installed_version(ctx) -> str:
    """The version this install writes: one for the whole run, whatever lands meanwhile."""
    return ctx.version or sinter_version(ctx.sinter)


def for_check(ctx):
    """The context the self-check compares with: the version written, unless HEAD moved since by more than docs/ (then
    HEAD's: a plugin written before a shipped commit is not up to date)."""
    now = sinter_version(ctx.sinter)
    if not ctx.version or now == ctx.version or proven.docs_only(ctx.sinter, ctx.version, now):
        return ctx
    return dataclasses.replace(ctx, version=now)


def for_status(ctx, record):
    """The context an install is compared with later: its recorded commit while HEAD differs from that only in docs/."""
    installed = record.commit
    if not installed or not proven.docs_only(ctx.sinter, installed, 'HEAD'):
        return ctx
    return dataclasses.replace(ctx, version=installed)


def has_first_mark(folder: Path) -> bool:
    """The folder holds a first-apply mark: the current one or the one an old install wrote."""
    return any((folder / mark).is_file() for mark in (FIRST_BACKUP_MARK, FORMER_FIRST_BACKUP_MARK))


def marked_backups(data: Path) -> list:
    """Backup folders holding a first-apply mark, oldest first: each the machine as it was before an install began."""
    root = data / 'sinter' / 'backup'
    return sorted(path for path in root.iterdir() if has_first_mark(path)) if root.is_dir() else []


def _backup_order(path: Path) -> tuple:
    """By time, then suffix: `_10` after `_9` (a name sort puts it before `_2`)."""
    match = BACKUP_NAME.fullmatch(path.name)
    return (match[1], int(match[2] or 1)) if match else (path.name, 0)


def backup_folders(data: Path, state: str | None = None) -> list:
    """Every backup folder (apply, uninstall, before-Sinter), oldest first; `state`: another state folder (migrate)."""
    root = data / 'sinter' / 'backup' if state is None else data / state / 'backup'
    return sorted((path for path in root.iterdir() if path.is_dir()), key=_backup_order) if root.is_dir() else []


def read_manifest(folder: Path):
    """A folder's apply.json as a dict; None when absent or damaged (a write stopped part way: not ready, safe)."""
    try:
        return _manifest((folder / MANIFEST).read_bytes())
    except OSError:
        return None


def _manifest(data: bytes | None):
    try:
        found = json.loads(data.decode('utf-8')) if data is not None else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def rollback_ready(ctx, made) -> bool:
    """`sinter.py rollback` would accept AND undo this apply (D5, review I2): `made` (this apply's folder; None = it made
    none) is the newest backup folder and holds apply.json with a record before it (not a first install, an uninstall
    or an older Sinter's apply); Claude harness only (M16). Lines name rollback only then."""
    folders = backup_folders(ctx.data)
    if ctx.harness != CLAUDE or made is None or not folders or folders[-1] != made:
        return False
    manifest = read_manifest(made)
    return manifest is not None and manifest.get('record_before') is not None


def undo_command(ctx, made) -> str:
    """What lines name to undo this apply ('' = none): a migration's own install only `migrate --rollback` (M6)."""
    if not rollback_ready(ctx, made):
        return ''
    from sinterlib import migrate_end  # here: the session-start notice imports this module, never migrate's
    found = migrate_end.migration_install(ctx.claude, ctx.data, read_manifest(made), ctx.harness)
    return f'sinter.py migrate --rollback {found[0].name}' if found else 'sinter.py rollback'


def stopped_rollback(data: Path, state: str | None = None):
    """Final M1: the newest backup folder (backup_folders) when it is a rollback stopped part way (its manifest, no done
    mark); else None. An install over it would call the half-reverted files edited and offer adopt (old bytes in). A
    manifest that is there but cannot be read refuses: it may be such a rollback's."""
    folders = backup_folders(data, state)
    manifest = _manifest(config.read_if_there(folders[-1] / MANIFEST)) if folders else None
    if manifest is None or not isinstance(manifest.get('rollback'), dict):
        return None
    return None if (folders[-1] / ROLLBACK_DONE_MARK).is_file() else folders[-1]


def stopped_install(ctx, record_file: Path):
    """Final I1: (folder, manifest) of the install this apply finishes: the newest backup folder holds an install's
    manifest (no `rollback` key, a record before it) without INSTALL_DONE_MARK, and its `record_before` is the record
    on disk byte for byte (nothing finished since). None otherwise, or when an item cannot be read (no carry)."""
    folders = backup_folders(ctx.data)
    if not folders or not record_file.is_file() or (folders[-1] / INSTALL_DONE_MARK).is_file():
        return None
    manifest = read_manifest(folders[-1])
    if (manifest is None or 'rollback' in manifest or not isinstance(manifest.get('record_before'), str)
            or not isinstance(manifest.get('items'), list) or not all(map(_carriable, manifest['items']))):
        return None
    try:
        if record_file.read_bytes() != manifest['record_before'].encode('utf-8'):
            return None
    except OSError:
        return None
    return folders[-1], manifest


def _carriable(item) -> bool:
    """A manifest item the carry can read: a setting with a key path, or a file / list copy whose id stays inside."""
    if not isinstance(item, dict) or not isinstance(item.get('id'), str):
        return False
    if item.get('kind') == 'setting':
        return isinstance(item.get('path'), list)
    parts = PurePosixPath(item['id']).parts
    return (item.get('kind') in ('file', 'machine_list') and bool(parts) and '\\' not in item['id']
            and not PurePosixPath(item['id']).is_absolute() and '..' not in parts and ':' not in parts[0])


def _live_state(ctx, item: dict, settings: dict):
    """An item's state on this machine now, in its manifest's terms: a sha or None, a setting's value or MISSING."""
    if item['kind'] == 'setting':
        entry = owned_settings.Entry(item['id'].removeprefix('settings:'), tuple(item['path']), item.get('new'),
                                     bool(item.get('hook')))
        return owned_settings.read(settings, entry)
    path = (ctx.data if item['kind'] == 'machine_list' else ctx.claude) / item['id']
    return planning.sha(path.read_bytes()) if path.is_file() else None if not path.exists() else MISSING_FILE



def _same_state(one, other) -> bool:
    if any(each is owned_settings.MISSING or each is MISSING_FILE for each in (one, other)):
        return one is other
    return json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


LEFT = 'left_to_items'  # manifest key: a whole list leaving, `new` = the single items of it written back


def _has_left(item: dict, settings: dict) -> bool:
    """Whether a list marked LEFT is gone from settings.json: none of its own values there, whatever the person added."""
    live = owned_settings.read(settings, owned_settings.Entry('', tuple(item['path']), None))
    return not isinstance(live, list) or not any(each in live for each in item.get('old', []) if each not in item['new'])


def take_over_lists(ctx, record) -> None:
    """Before the plan: `record` with what a stopped install wrote into the lists a person fills too. It wrote
    settings.json but no record, so its items would read as the person's, or as edited."""
    stopped = None if ctx.harness != CLAUDE or config.files_only(ctx) else \
        stopped_install(ctx, planning.record_path(ctx.data))
    if stopped is None:
        return
    settings = owned_settings.load(ctx.claude / 'settings.json')
    changes = [(item, item['id'].removeprefix('settings:')) for item in stopped[1]['items'] if item['kind'] == 'setting']
    waiting = {entry_id for item, entry_id in changes if item.get(LEFT) and not _has_left(item, settings)}
    for item, entry_id in changes:
        whole = owned_settings.whole_list(item['path'])
        if item.get(LEFT):
            if entry_id not in waiting:
                record.settings.pop(entry_id, None)
        elif 'new' in item and whole not in waiting and (whole or owned_settings.is_shared_list(item['path'])) \
                and _same_state(_live_state(ctx, item, settings), item['new']):
            if not whole:  # the list whole took over from its single items
                record.settings = {each: kept for each, kept in record.settings.items()
                                   if owned_settings.whole_list(kept['path']) != entry_id}
            record.settings[entry_id] = {'path': item['path'], 'hook': False, 'value': item['new']}


def _theirs(items: list, record, before: Path) -> set:
    """Entry ids of single items in a shared list that were there before Sinter wanted them: the person's, never
    recorded, so never removed. `before`: settings.json before a first apply, whose stopped try may have written them;
    read only when there is such an item, since a files-only install never needs it readable."""
    found = [item.entry for item in items if item.entry is not None and item.action == planning.SAME
             and item.entry.id not in record.settings and owned_settings.whole_list(item.entry.path) is not None]
    saved = owned_settings.load(before) if found and before.is_file() else {}
    return {entry.id for entry in found if owned_settings.read(saved, entry) is not owned_settings.MISSING}


def _carried(ctx, stopped, settings: dict) -> list:
    """Final I1: the stopped install's items this machine still holds as it wrote them (live == `new`), its order.
    Their `old` goes into this apply's manifest, so one rollback puts back the machine before the FIRST attempt; that
    manifest carried its own predecessor's, so a chain of stops carries through."""
    if stopped is None:
        return []
    states = [(item, item.get('new', owned_settings.MISSING) if item['kind'] == 'setting' else item.get('new_sha'))
              for item in stopped[1]['items']]
    return [item for item, new in states
            if (_has_left(item, settings) if item.get(LEFT) else _same_state(_live_state(ctx, item, settings), new))]


def _merge_carried(carried: list, own: list) -> list:
    """Carried items first, then this apply's; an id in both: one item, the carried `old` (the earliest state)."""
    earlier = {item['id']: item for item in carried}
    merged = []
    for item in own:
        first = earlier.get(item['id'])
        if first is not None:
            item = {key: value for key, value in item.items() if key not in ('old', 'old_sha')}
            if item['kind'] == 'setting':
                item.update({'old': first['old']} if 'old' in first else {})
            else:
                item['old_sha'] = first.get('old_sha')
                if item['kind'] == 'file':
                    item['action'] = ('add' if item['old_sha'] is None else 'remove' if item['new_sha'] is None
                                      else 'replace')
                item = {key: item[key] for key in ('id', 'kind', 'action', 'old_sha', 'new_sha') if key in item}
        merged.append(item)
    own_ids = {item['id'] for item in own}
    return [item for item in carried if item['id'] not in own_ids] + merged


def _carry_old_bytes(stopped_folder: Path, folder: Path, carried: list) -> None:
    """The stopped install's copies of the carried items' old bytes, over this folder's (theirs are earlier); its
    settings.json likewise when a setting is carried (none there: that install made the file)."""
    for item in carried:
        if item['kind'] != 'setting' and item.get('old_sha') is not None:
            source = stopped_folder / item['id']
            if source.is_file():
                target = folder / item['id']
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
    if any(item['kind'] == 'setting' for item in carried):
        if (stopped_folder / 'settings.json').is_file():
            shutil.copyfile(stopped_folder / 'settings.json', folder / 'settings.json')
        else:
            (folder / 'settings.json').unlink(missing_ok=True)


def _before_sinter(ctx, made: Path) -> str:
    """A first apply's before-Sinter folder (review M5): the oldest of the marked first-apply folders (apply.json, record
    before null) just before `made`, each left by an interrupted first apply, so the true originals; any other folder
    (an uninstall's) ends the walk. None: `made`."""
    oldest = made
    for folder in reversed([each for each in backup_folders(ctx.data) if each != made]):
        manifest = read_manifest(folder)
        if (not has_first_mark(folder) or manifest is None or 'record_before' not in manifest
                or manifest['record_before'] is not None):
            break
        oldest = folder
    return oldest.name


def _with_sandbox_rule(ctx, listed):
    """`install --sandbox` on a local list (review I1): the rule goes into this machine's own copy inside the apply, so
    the manifest's list item holds it. The copy's bytes as run() writes them: the file given now, else the live copy."""
    if ctx.machine_name != LOCAL:
        return listed  # a repo list or machine.local.json: record_sandbox_rule, outside the manifest by design
    target = local_list(ctx.data)
    old = target.read_bytes() if target.is_file() else None
    base = listed.new if listed is not None else old
    if base is None:
        return listed
    try:
        data = json.loads(base.decode('utf-8-sig'))
    except ValueError as error:
        raise Refusal(f'The local list cannot be read: {posix(target)} ({error}). Nothing was written.') from None
    key = 'rules' if 'rules' in data or 'base' not in data else 'rules_add'  # j493: a based list adds to its kind's
    held = config.base_list(ctx.sinter, data['base'], posix(target))[1].get('rules', []) if key == 'rules_add' else []
    rules = list(data.get(key, []))
    if SANDBOX_RULE in rules or SANDBOX_RULE in held:  # review M1: the kind already lists it
        return listed
    new = (json.dumps({**data, key: [*rules, SANDBOX_RULE]}, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    why = (listed.why + ', ' if listed is not None else '') + 'rules/sandbox.md added (install --sandbox)'
    return planning.Item(posix(target), planning.ADD if old is None else planning.REPLACE, old, new, why)


def new_backup_folder(data: Path, now) -> Path:
    """Always a NEW folder (j172 M5): `<stamp>`, then `_2`, `_3` in one second. One per apply, uninstall or rollback,
    so a rollback reads one change's manifest; never a before-Sinter copy, nor a folder of Sinter's own files marked (an
    uninstall's, review M3)."""
    root = data / 'sinter' / 'backup'
    root.mkdir(parents=True, exist_ok=True)
    stamp, count = now.strftime('%Y-%m-%d_%H%M%S'), 1
    while True:
        folder = root / (stamp if count == 1 else f'{stamp}_{count}')
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            count += 1


def prune_backups(data: Path) -> None:
    """The newest BACKUPS_KEPT folders stay, and every before-Sinter one (none marked: the oldest)."""
    backups = backup_folders(data)
    marked = set(marked_backups(data)) or set(backups[:1])  # none marked: installed before the mark, oldest kept
    for old in backups[:-BACKUPS_KEPT]:
        if old not in marked:
            shutil.rmtree(old, ignore_errors=True)


def _backup(ctx, items, now, first=False, prune=True) -> Path:
    """`first`: no install record yet, so the folder is the machine before Sinter: every live file the plan names and
    settings.json, whatever changes, marked; kept forever (A-F1), and uninstall restores from it. `prune` off: every older folder
    stays."""
    folder = new_backup_folder(ctx.data, now)  # made even when nothing is replaced
    try:
        for item in items:
            if item.entry is None and item.old is not None:
                target = folder / item.id
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(item.old)
        # I3: only a harness whose backups hold one (never ~/settings.json); uninstall passes a bare namespace: Claude
        settings_file = ctx.claude / 'settings.json'
        if config.traits(getattr(ctx, 'harness', CLAUDE)).settings_backup \
                and (first or any(item.entry is not None for item in items)) and settings_file.is_file():
            shutil.copyfile(settings_file, folder / 'settings.json')
        if first:
            text = FIRST_BACKUP_TEXTS.get(getattr(ctx, 'harness', CLAUDE), FIRST_BACKUP_TEXT)
            (folder / FIRST_BACKUP_MARK).write_text(text, encoding='utf-8')
        if prune:
            prune_backups(ctx.data)
    except BaseException:  # final M3: a half folder (no apply.json) would block every later rollback
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def prune_folders(claude: Path, removed: list, whole: bool = False) -> list:
    """After removals (E-F4): each folder a removed file leaves holding only caches goes, walking up. Install: inside
    skills/<name> only, that folder the highest. `whole` (uninstall): on up to the config dir, never it. A Codex id
    (write root = home, M6): inside .agents/skills/<name> or .sinter/skills/<name> only, whole or not; never
    above.
    Returns the folders that could not go (a locked file: review M6); the walk above each stops there."""
    top = claude.resolve()
    failed = []
    for item_id in sorted(set(removed), key=lambda each: -len(Path(each).parts)):
        parts = Path(item_id).parts
        codex_id = parts[:1] in (('.agents',), ('.codex',), ('.sinter',))
        if codex_id:
            skill = top / parts[0] / parts[1] / parts[2] if len(parts) >= 4 and parts[1] == 'skills' else None
        else:
            skill = top / parts[0] / parts[1] if len(parts) >= 3 and parts[0] == 'skills' else None
        folder = (claude / item_id).parent.resolve()
        while folder != top and top in folder.parents:
            if (not whole or codex_id) and (skill is None or not (folder == skill or skill in folder.parents)):
                break
            if not only_caches(folder):
                break
            try:
                shutil.rmtree(folder)
            except OSError:
                failed.append(folder)
                break
            folder = folder.parent
    return failed


@dataclass(frozen=True)
class FirstPart:
    """Files another record owns (Codex: Sinter's own root, the shared skills): written and removed before the rest,
    then `save` writes that record (`label` names it in a stop line); this install's record never lists them.
    `begin` runs before the first of them, `finish` once this install's record is written; `saved`: the ids among them
    that `save` writes itself."""
    owns: Callable[[str], bool]
    save: Callable[[], None]
    label: str
    begin: Callable[[], None] = lambda: None
    finish: Callable[[], None] = lambda: None
    saved: tuple = ()


class Stopped(Refusal):
    """An OSError stopped an apply part way (D1): the lines so far and its Check: FAIL line; exit 1."""


def _sha_or_none(data):
    return None if data is None else planning.sha(data)


def _file_change(item_id: str, old, new) -> dict:
    """A manifest file item: the live bytes before (kept in the folder) and the bytes written, by sha256."""
    action = 'add' if old is None else 'remove' if new is None else 'replace'
    return {'id': item_id, 'kind': 'file', 'action': action, 'old_sha': _sha_or_none(old), 'new_sha': _sha_or_none(new)}


def _setting_change(item, live: dict, entries: list = ()) -> dict:
    """A manifest settings item: the live entry value before and the value written; a key absent = no entry (C1). A
    whole list leaving while others of `entries` write single items of it back: those items are what is written."""
    out = {'id': item.id, 'kind': 'setting', 'path': list(item.entry.path), 'hook': item.entry.hook}
    before = owned_settings.read(live, item.entry)
    if before is not owned_settings.MISSING:
        out['old'] = before
    left = [each.new for each in entries if each.new is not None
            and owned_settings.whole_list(each.entry.path) == item.entry.id]
    if item.new is not None:
        out['new'] = item.new
    elif left:
        out.update({'new': left, LEFT: True})
    return out


def check_blocked(ctx, items: list, discard: list) -> None:
    """Refusal before any write (I2: also before the Codex own.md move): a dev worktree, a --discard naming
    nothing in the plan, an EDITED item not discarded."""
    worktree = worktree_text(ctx.sinter, applying=True)
    if worktree:  # review M7: a dev worktree never re-points the live marketplace
        raise Refusal(worktree)
    ids = {item.id for item in items}
    unknown = [each for each in discard if each not in ids]
    if unknown:
        raise Refusal('Nothing in the plan is called ' + ', '.join(unknown) + '. Nothing was written.')
    blocked = [item for item in items if item.action == planning.EDITED and item.id not in discard]
    if blocked:
        raise Refusal('Edited on this machine, so nothing was written: ' +
                      '; '.join(f'{item.id} ({item.why})' for item in blocked) +
                      '. For each: ' + planning.edited_route(ctx) +
                      (' ' + planning.own_route(ctx, blocked) if planning.own_route(ctx, blocked) else ''))


def run(ctx, record, items: list, discard: list, now, sandbox: bool = False,
        first_parts: Sequence[FirstPart] = ()) -> tuple:
    """(lines, the backup folder this apply made or None). `sandbox`: install --sandbox (a local list takes the rule
    here, review I1). `first_parts`: files written, removed and recorded before the rest, in this order."""
    check_blocked(ctx, items, discard)
    changing = [item for item in items if item.action in planning.CHANGES]
    listed = planning.local_list_item(ctx)  # install --machine-file: the copy, shown in the plan (review M4)
    if sandbox:
        listed = _with_sandbox_rule(ctx, listed)
    written = changing + ([listed] if listed is not None else [])
    record_file = planning.record_path(ctx.data)
    first = not record_file.exists()
    files = [item for item in changing if item.entry is None and item.id != CLAUDE_MD]
    adds = [item for item in files if item.new is not None]  # SKILL.md last: the plan's order
    removals = [item for item in files if item.new is None]
    entries = [item for item in changing if item.entry is not None]
    claude_md = [item for item in changing if item.id == CLAUDE_MD]
    list_id = posix(local_list(ctx.data).relative_to(ctx.data))
    stopped = None if first else stopped_install(ctx, record_file)  # final I1: this apply finishes that one
    # Before any write: a settings.json that cannot be read refuses with nothing written; the manifest's `old` values.
    with_settings = entries or (stopped is not None and any(item['kind'] == 'setting' for item in stopped[1]['items']))
    live = owned_settings.load(ctx.claude / 'settings.json') if with_settings else {}
    carried = _carried(ctx, stopped, live)
    version = installed_version(ctx)
    record.store_helper = store_hash.release_helper_hashes(ctx.sinter)  # R19 release hash, shared ref (T19, F6)
    out, folder, live_next = [], None, False  # live_next: the manifest is written, so live writes may follow
    at = ''  # what was being written when an OSError stopped the apply (D1)
    try:  # final M3: the backup and its manifest too; stopped there, the half folder goes (nothing live written)
        if written or first or carried:
            at = 'backup'
            folder = _backup(ctx, items if first else changing, now, first)
            if first:  # uninstall restores from this one (review M2), or a retried first apply's first (review M5)
                record.before_sinter = _before_sinter(ctx, folder)
            if listed is not None and listed.old is not None:
                kept = folder / list_id
                kept.parent.mkdir(parents=True, exist_ok=True)
                kept.write_bytes(listed.old)
            if carried:
                _carry_old_bytes(stopped[0], folder, carried)
            own = ([_file_change(item.id, item.old, item.new) for item in adds + removals] +
                   [_setting_change(item, live, entries) for item in entries] +
                   [_file_change(item.id, item.old, item.new) for item in claude_md] +
                   ([{'id': list_id, 'kind': 'machine_list', 'old_sha': _sha_or_none(listed.old),
                      'new_sha': _sha_or_none(listed.new)}] if listed is not None else []))
            manifest = {'record_before': record_file.read_bytes().decode('utf-8') if not first else None,
                        'from_commit': record.commit or None, 'to_commit': version,
                        'items': _merge_carried(carried, own)}
            at = MANIFEST
            (folder / MANIFEST).write_bytes(
                (json.dumps(manifest, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
            out.append(f'Backup: {posix(folder)}')
            if carried:
                out.append(f'Finishing the install stopped part way ({posix(stopped[0])}): one rollback undoes both.')
        live_next = True

        def owner(item_id: str) -> FirstPart | None:
            return next((part for part in first_parts if part.owns(item_id)), None)

        for part in (*first_parts, None):
            if part:
                at = part.label
                part.begin()
            for item in adds:
                if owner(item.id) is part and not (part and item.id in part.saved):
                    at = item.id
                    write_bytes(ctx.claude / item.id, item.new)
            part_removals = [item for item in removals if owner(item.id) is part]
            for item in part_removals:
                at = item.id
                (ctx.claude / item.id).unlink(missing_ok=True)
            at = 'removed folders'
            out += [f'Not removed (in use?): {posix(folder)}; delete it by hand.'
                    for folder in prune_folders(ctx.claude, [item.id for item in part_removals])]
            if part:
                at = part.label
                part.save()
        if entries:
            at = 'settings.json'
            # Read again (review M1): another session's change while the files were written stays; the early read
            # refused before any write and gave the manifest's `old`.
            current = owned_settings.load(ctx.claude / 'settings.json')
            # single items of a list last: that list leaving whole takes them along
            for item in sorted(entries, key=lambda each: owned_settings.whole_list(each.entry.path) is not None):
                if item.new is None:
                    owned_settings.remove(current, item.entry)
                else:
                    owned_settings.write(current, item.entry, item.new)
            write_bytes(ctx.claude / 'settings.json', owned_settings.dump(current))
        for item in claude_md:
            at = CLAUDE_MD
            write_bytes(ctx.claude / CLAUDE_MD, item.new)
        if listed is not None:  # this machine's own copy of the list, which every later install reads
            at = list_id
            write_bytes(local_list(ctx.data), listed.new)
        record.machine, record.sinter, record.commit = ctx.machine_name, posix(ctx.sinter), version
        if ctx.root_from_flag:
            record.root = ctx.values['root']
        if ctx.contribute_from_flag:
            record.contribute = ctx.contribute
        record.projects_folder = ctx.values['root']
        record.harness = ctx.harness if ctx.harness != CLAUDE else ''
        record.level = ctx.machine.get('profile', {}).get('tier', '')
        record.files = {item.id: planning.sha(item.new) for item in items
                        if item.entry is None and item.new is not None and owner(item.id) is None}
        theirs = _theirs(items, record, (folder.parent / record.before_sinter if first else ctx.claude) / 'settings.json')
        record.settings = {item.entry.id: {'path': list(item.entry.path), 'hook': item.entry.hook, 'value': item.new}
                           for item in items if item.entry is not None and item.new is not None
                           and item.entry.id not in theirs}
        at = posix(record_file.relative_to(ctx.data))
        write_bytes(record_file, planning.record_json(record))
        for part in first_parts:
            at = part.label
            part.finish()
        if folder is not None:  # final I1: without it, the next install carries this one's items
            at = INSTALL_DONE_MARK
            (folder / INSTALL_DONE_MARK).write_text(f'This install finished: {now.isoformat()}.\n', encoding='utf-8')
    except (OSError, Refusal) as error:  # the part written stays: the manifest is in the folder for rollback (D5)
        reason = str(error).replace(' Nothing was written.', '').rstrip('.')  # part was written by now
        if not live_next:
            if folder is not None:
                shutil.rmtree(folder, ignore_errors=True)
            raise Stopped(f'Check: FAIL: stopped at {at}: {reason}. Nothing was written. Run the same install again.')
        undo = f', or {command}' if (command := undo_command(ctx, folder)) else ''
        raise Stopped('\n'.join(out + [f'Check: FAIL: stopped at {at}: {reason}. Run the same install again{undo}.']))
    counts = {action: sum(1 for item in written if item.action == action) for action in planning.CHANGES}
    out.append('Written: ' + ', '.join(f'{count} {action}' for action, count in counts.items() if count)
               if written else 'Nothing to write; the record is up to date.')
    if any(item.id.startswith('settings:extraKnownMarketplaces') or item.id.startswith('settings:enabledPlugins')
           for item in changing):
        out.append('A marketplace or plugin changed: in VS Code run "Developer: Reload Window" (or restart each open '
                   'session) once, after the plugins of INSTALL.md step 5. Claude Code 2.1.339 and later load a new '
                   'plugin in open sessions by themselves, so this only makes sure; /reload-plugins can miss a newly '
                   'installed mod (CIDE #14).')
    return out, folder


def _save_json(path: Path, data):
    write_bytes(path, (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))


def record_sandbox_rule(ctx, record) -> Path | None:
    """`install --sandbox --apply`, after the apply: the machine's list names rules/sandbox.md from now on (CIDE #21).
    A local machine's is its own copy (machine_source), never a repo list named local. A local list laid over a kind
    takes it as `rules_add` (j114), so a rule added to the kind later still arrives; a `rules` key the local list
    already has is appended to as before (it names every rule itself). Answers the list it wrote."""
    path, name = machine_source(record, ctx.sinter, ctx.data)
    if name == LOCAL:  # this machine's own copy: run() wrote it, in the manifest (review I1)
        return None
    listed = read_json(path, f'The machine list "{name}"')
    rules = list(listed.get('rules', []))
    if ctx.overlay_path is None:
        if SANDBOX_RULE not in rules:
            _save_json(path, {**listed, 'rules': [*rules, SANDBOX_RULE]})
            return path
        return None
    path, own = ctx.overlay_path, read_json(ctx.overlay_path, 'The local list')
    if 'rules' in own:
        if SANDBOX_RULE not in own['rules']:
            _save_json(path, {**own, 'rules': [*own['rules'], SANDBOX_RULE]})
            return path
    elif SANDBOX_RULE not in rules and SANDBOX_RULE not in own.get('rules_add', []):
        _save_json(path, {**own, 'rules_add': [*own.get('rules_add', []), SANDBOX_RULE]})
        return path
    return None
