"""Writing a plan: backup first, files (SKILL.md last), removals, settings, CLAUDE.md, the record. And adopt."""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath

from sinterlib import config, list_overlay
from sinterlib import contribute as contributing
from sinterlib import plan as planning
from sinterlib import proven
from sinterlib import settings as owned_settings
from sinterlib.config import (CLAUDE, CLAUDE_MD, CLAUDE_ONLY, LOCAL, NAME, NO_GIT, PROFILE_HEADING, PROFILE_RULE,
                            Refusal, SANDBOX_RULE, check_own_rules, context_list_label, desired, desired_settings,
                            harness_flag, ignored, list_holding, local_list, machine_source, only_caches, own_rules,
                            posix, read_json, render_profile, split_parts, unexpand, worktree_text)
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
MANIFEST = 'apply.json'  # j172 D5: what an apply writes, in its backup folder; rollback reads it
INSTALL_DONE_MARK = 'INSTALLED.txt'  # an install's folder once its record is written; none = it stopped (final I1)
ROLLBACK_DONE_MARK = 'ROLLED-BACK.txt'  # a rollback's folder once all of it is written (rollback.DONE_MARK)
UNINSTALL_MARK = 'UNINSTALLING.txt'  # an uninstall's folder, before its first live write: rollback never looks past it
MISSING_FILE = object()  # a folder where a file was written: never the state an install left
BACKUP_NAME = re.compile(r'(\d{4}-\d{2}-\d{2}_\d{6})(?:_(\d+))?')  # <date>_<time>, then _2, _3 in one second
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# Text an Antigravity install wrote: adopt under antigravity refuses a file holding one (plus the plugin's own path).
ANTIGRAVITY_PATH_MARKS = ('~/.gemini', '.gemini/config/plugins/sinter', '.gemini/sinter/')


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
        data = json.loads((folder / MANIFEST).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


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
    mark); else None. An install over it would call the half-reverted files edited and offer adopt (old bytes in)."""
    folders = backup_folders(data, state)
    manifest = read_manifest(folders[-1]) if folders else None
    if manifest is None or not isinstance(manifest.get('rollback'), dict):
        return None
    return None if (folders[-1] / ROLLBACK_DONE_MARK).is_file() else folders[-1]


def _stopped_install(ctx, record_file: Path):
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


def _carried(ctx, stopped, settings: dict) -> list:
    """Final I1: the stopped install's items this machine still holds as it wrote them (live == `new`), its order.
    Their `old` goes into this apply's manifest, so one rollback puts back the machine before the FIRST attempt; that
    manifest carried its own predecessor's, so a chain of stops carries through."""
    if stopped is None:
        return []
    states = [(item, item.get('new', owned_settings.MISSING) if item['kind'] == 'setting' else item.get('new_sha'))
              for item in stopped[1]['items']]
    return [item for item, new in states if _same_state(_live_state(ctx, item, settings), new)]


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


def _backup(ctx, items, now, first=False) -> Path:
    """`first`: no install record yet, so the folder is the machine before Sinter: every live file the plan names and
    settings.json, whatever changes, marked; kept forever (A-F1), and uninstall restores from it."""
    folder = new_backup_folder(ctx.data, now)  # made even when nothing is replaced
    try:
        for item in items:
            if item.entry is None and item.old is not None:
                target = folder / item.id
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(item.old)
        settings_file = ctx.claude / 'settings.json'
        if (first or any(item.entry is not None for item in items)) and settings_file.is_file():
            shutil.copyfile(settings_file, folder / 'settings.json')
        if first:
            (folder / FIRST_BACKUP_MARK).write_text(FIRST_BACKUP_TEXT, encoding='utf-8')
        prune_backups(ctx.data)
    except BaseException:  # final M3: a half folder (no apply.json) would block every later rollback
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def prune_folders(claude: Path, removed: list, whole: bool = False) -> list:
    """After removals (E-F4): each folder a removed file leaves holding only caches goes, walking up. Install: inside
    skills/<name> only, that folder the highest. `whole` (uninstall): on up to the config dir, never it. Returns the
    folders that could not go (a locked file: review M6); the walk above each stops there."""
    top = claude.resolve()
    failed = []
    for item_id in sorted(set(removed), key=lambda each: -len(Path(each).parts)):
        parts = Path(item_id).parts
        skill = top / parts[0] / parts[1] if len(parts) >= 3 and parts[0] == 'skills' else None
        folder = (claude / item_id).parent.resolve()
        while folder != top and top in folder.parents:
            if not whole and (skill is None or not (folder == skill or skill in folder.parents)):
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


class Stopped(Refusal):
    """An OSError stopped an apply part way (D1): the lines so far and its Check: FAIL line; exit 1."""


def _sha_or_none(data):
    return None if data is None else planning.sha(data)


def _file_change(item_id: str, old, new) -> dict:
    """A manifest file item: the live bytes before (kept in the folder) and the bytes written, by sha256."""
    action = 'add' if old is None else 'remove' if new is None else 'replace'
    return {'id': item_id, 'kind': 'file', 'action': action, 'old_sha': _sha_or_none(old), 'new_sha': _sha_or_none(new)}


def _setting_change(item, live: dict) -> dict:
    """A manifest settings item: the live entry value before and the value written; a key absent = no entry (C1)."""
    out = {'id': item.id, 'kind': 'setting', 'path': list(item.entry.path), 'hook': item.entry.hook}
    before = owned_settings.read(live, item.entry)
    if before is not owned_settings.MISSING:
        out['old'] = before
    if item.new is not None:
        out['new'] = item.new
    return out


def run(ctx, record, items: list, discard: list, now, sandbox: bool = False) -> tuple:
    """(lines, the backup folder this apply made or None). `sandbox`: install --sandbox (a local list takes the rule
    here, review I1)."""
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
    stopped = None if first else _stopped_install(ctx, record_file)  # final I1: this apply finishes that one
    # Before any write: a settings.json that cannot be read refuses with nothing written; the manifest's `old` values.
    with_settings = entries or (stopped is not None and any(item['kind'] == 'setting' for item in stopped[1]['items']))
    live = owned_settings.load(ctx.claude / 'settings.json') if with_settings else {}
    carried = _carried(ctx, stopped, live)
    version = sinter_version(ctx.sinter)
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
                   [_setting_change(item, live) for item in entries] +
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
        for item in adds:
            at = item.id
            write_bytes(ctx.claude / item.id, item.new)
        for item in removals:
            at = item.id
            (ctx.claude / item.id).unlink(missing_ok=True)
        at = 'removed folders'
        out += [f'Not removed (in use?): {posix(folder)}; delete it by hand.'
                for folder in prune_folders(ctx.claude, [item.id for item in removals])]
        if entries:
            at = 'settings.json'
            # Read again (review M1): another session's change while the files were written stays; the early read
            # refused before any write and gave the manifest's `old`.
            current = owned_settings.load(ctx.claude / 'settings.json')
            for item in entries:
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
        record.files = {item.id: planning.sha(item.new) for item in items
                        if item.entry is None and item.new is not None}
        record.settings = {item.entry.id: {'path': list(item.entry.path), 'hook': item.entry.hook, 'value': item.new}
                           for item in items if item.entry is not None and item.new is not None}
        at = posix(record_file.relative_to(ctx.data))
        write_bytes(record_file, planning.record_json(record))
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
                   'session) once, after the plugins of INSTALL.md step 5; /reload-plugins can miss a newly installed mod (CIDE #14).')
    return out, folder


def _save_json(path: Path, data):
    write_bytes(path, (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))


def record_sandbox_rule(ctx, record) -> None:
    """`install --sandbox --apply`, after the apply: the machine's list names rules/sandbox.md from now on (CIDE #21).
    A local machine's is its own copy (machine_source), never a repo list named local. A local list laid over a kind
    takes it as `rules_add` (j114), so a rule added to the kind later still arrives; a `rules` key the local list
    already has is appended to as before (it names every rule itself)."""
    path, name = machine_source(record, ctx.sinter, ctx.data)
    if name == LOCAL:  # this machine's own copy: run() wrote it, in the manifest (review I1)
        return
    listed = read_json(path, f'The machine list "{name}"')
    rules = list(listed.get('rules', []))
    if ctx.overlay_path is None:
        if SANDBOX_RULE not in rules:
            _save_json(path, {**listed, 'rules': [*rules, SANDBOX_RULE]})
        return
    path, own = ctx.overlay_path, read_json(ctx.overlay_path, 'The local list')
    if 'rules' in own:
        if SANDBOX_RULE not in own['rules']:
            _save_json(path, {**own, 'rules': [*own['rules'], SANDBOX_RULE]})
    elif SANDBOX_RULE not in rules and SANDBOX_RULE not in own.get('rules_add', []):
        _save_json(path, {**own, 'rules_add': [*own.get('rules_add', []), SANDBOX_RULE]})


def _slug(heading: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', heading.lstrip('#').strip().lower()).strip('-') or 'part'


def _adopt_claude_md(ctx, live: bytes) -> list:
    """The machine's rules become the live file's parts, in its order: a changed part rewritten, a new heading a new
    part, a deleted one dropped from this machine's list (its file stays: another machine may use it)."""
    text = live.replace(b'\r\n', b'\n').decode('utf-8')
    # j376: install's answer adds the contributing rule, never a list: out of the saved order, its section never adopted
    contributing_on = contributing.CONTRIBUTE_RULE in ctx.machine.get('rules', [])
    rules = [name for name in ctx.machine.get('rules', []) if name != contributing.CONTRIBUTE_RULE]
    contributing_seen = False
    folder = ctx.sinter / 'rules'
    own = own_rules(ctx)  # E-F2: a section under one of own.md's headings goes back there, never to rules/
    own_text = own.read_bytes().replace(b'\r\n', b'\n').decode('utf-8') if own is not None else ''
    if own is not None:
        check_own_rules(own, own_text)
    own_headings = {heading for heading, _ in split_parts(own_text) if heading}
    own_chunks = []
    by_heading = {}
    # Every part's first heading; this machine's parts last, so they win a heading two parts share.
    others = sorted(path.stem for path in folder.glob('*.md') if path.stem not in rules) if folder.is_dir() else []
    for name in others + rules:
        path = folder / f'{name}.md'
        parts = split_parts(path.read_text(encoding='utf-8')) if path.is_file() else []
        if parts:
            by_heading[parts[0][0]] = name
        shared = sorted({heading for heading, _ in parts if heading in own_headings}) if name in rules else []
        if shared:  # review M1: that section would leave the rule for own.md, and the rule this machine's list
            raise Refusal(f'{posix(own)} and rule {name} share the heading "{shared[0]}": rename it in own.md, '
                          f'then adopt again. Nothing was written.')
    out, order = [], []
    for heading, chunk in split_parts(text):
        if heading in own_headings:
            own_chunks.append(chunk)
            continue
        if heading == PROFILE_HEADING and PROFILE_RULE not in order:  # A-F9: rendered from the list, never a rules/ file
            order.append(PROFILE_RULE)
            if chunk.encode('utf-8') != render_profile(ctx):  # review M5: a local list on top holds the profile
                holder = posix(ctx.overlay_path) if ctx.overlay_path is not None else context_list_label(ctx)
                out.append(f'Not adopted: the {PROFILE_HEADING} section is rendered from "profile" in '
                           f'{holder}: change it there; install puts the rendered text back.')
            continue
        if heading == contributing.HEADING:  # unchanged on a yes machine: silent; else one line, nothing written
            rule = folder / f'{contributing.CONTRIBUTE_RULE}.md'
            if not (contributing_on and chunk == rule.read_text(encoding='utf-8')) and not contributing_seen:
                out.append(contributing.NOT_ADOPTED)
            contributing_seen = True
            continue
        name = by_heading.get(heading)
        if name is None or name in order:
            name = _slug(heading)
            while name in order or (folder / f'{name}.md').is_file():  # never another part's file
                name += '-2'
            out.append(f'New part: rules/{name}.md')
        order.append(name)
        path = folder / f'{name}.md'
        if not path.is_file() or path.read_text(encoding='utf-8') != chunk:
            write_bytes(path, chunk.encode('utf-8'))
            out.append(f'Updated: rules/{name}.md')
    if own is not None and ''.join(own_chunks) != own_text:
        write_bytes(own, ''.join(own_chunks).encode('utf-8'))
        out.append(f'Updated: {posix(own)}')
    if contributing_on and not contributing_seen:  # deleted on a yes machine
        out.append(contributing.NOT_ADOPTED)
    dropped = [name for name in rules if name not in order]
    if dropped:
        out.append(f'Dropped from this machine\'s rules (the files stay in Sinter): {", ".join(dropped)}')
    if order != rules:
        target, listed, _ = list_holding(ctx, _holds_list('rules'))
        # order is the full list: an overlay's rules_add/rules_remove are redundant now (j114)
        _save_json(target, {**{key: value for key, value in listed.items() if key not in ('rules_add', 'rules_remove')},
                            'rules': order})
    return out


def _holds_list(key: str):
    """list_holding's predicate (j114): a local list holds `key` when it names it or edits it (`_add`, `_remove`)."""
    return lambda own: any(name in own for name in (key, f'{key}_add', f'{key}_remove'))


def _with_skill(listed: dict, name: str, in_overlay: bool) -> dict:
    """`listed` (the file's own data, never the merged view) with skill `name` in it. A local list laid over a kind
    that has no `skills` of its own gets it in `skills_add` (and out of `skills_remove`): its kind's later skills
    still arrive."""
    if in_overlay and 'skills' not in listed:
        added = listed.get('skills_add', [])
        out = {key: value for key, value in listed.items() if key != 'skills_remove'}
        out['skills_add'] = added if name in added else [*added, name]
        remaining = [each for each in listed.get('skills_remove', []) if each != name]
        return {**out, 'skills_remove': remaining} if remaining else out
    return {**listed, 'skills': [*listed.get('skills', []), name]}


def _skill_folder(wants: dict, name: str):
    """Sinter folder (relative) of a skill this machine installs, from its SKILL.md (an include's source lies elsewhere
    in Sinter, j357); None if none."""
    want = wants.get(f'skills/{name}/SKILL.md')
    return want.source[:-len('SKILL.md')].rstrip('/') if want is not None else None


def _local_file_refusal(ctx, record, item_id: str, wants: dict) -> str:
    """adopt of a file on a local list (review I1): Sinter's skills, hooks and agents are every list's, as rules/ is, and
    a zip update replaces them; the line names the way that works. Sinter's own file (installed or recorded, as keep_local
    judges it): --discard, or drop its skill from the list; the machine's own: keep-local."""
    managed = [each for each in set(wants) | set(record.files) if each == item_id or each.startswith(item_id + '/')]
    lead = "A local list adopts no files: Sinter's skills, hooks and agents are every list's."
    flag = harness_flag(ctx)
    if not managed:
        return f"{lead} keep-local {item_id}{flag} keeps it as this machine's own."
    discard = f'--discard {item_id}{flag}' if item_id in managed else f'--discard <id>{flag} (each file the plan lists)'
    return f"{lead} install --apply {discard} takes Sinter's version{_drop_skill(ctx, item_id)}."


def _drop_skill(ctx, item_id: str) -> str:
    """`, or <drop_skill> in <list>` when the item is in a skill the local list installs; else ''."""
    parts = item_id.split('/')
    return (f', or {planning.drop_skill(ctx, json.dumps(parts[1]))} in {context_list_label(ctx)}'
            if parts[0] == 'skills' and len(parts) >= 2 and parts[1] in ctx.machine.get('skills', []) else '')


def _refuse_generated(ctx, item_id: str, wants: dict, files: list) -> None:
    """Antigravity, every file of the item before any write: one Sinter rewrote or generated (its source missing, or
    unlike what was installed), or a new or edited one holding an Antigravity path, would carry ~/.gemini paths back
    into Sinter, whose source keeps Claude paths: refuse the whole item."""
    marks = (*ANTIGRAVITY_PATH_MARKS, posix(ctx.claude), str(ctx.claude))
    folder = f' Adopt the other files in {item_id} one by one.' if len(files) > 1 else ''
    for path in files:
        rel = posix(path.relative_to(ctx.claude))
        want = wants.get(rel)
        source = ctx.sinter / want.source if want is not None else None
        if source is not None and (not source.is_file() or want.data != source.read_bytes()):
            flag = harness_flag(ctx)
            raise Refusal(f'{rel} is rewritten for Antigravity: edit its source in Sinter ({want.source}), then '
                          f"install{flag}; install --apply --discard {rel}{flag} takes Sinter's.{folder}")
        data = path.read_bytes()
        if source is not None and data == want.data:
            continue  # as installed: nothing of this machine's to carry back
        held = source.read_bytes() if source is not None else b''  # a mark the source holds natively is not carried back
        found = next((mark for mark in marks
                      if mark.encode('utf-8') in data and mark.encode('utf-8') not in held), None)
        if found is not None:
            raise Refusal(f'{rel} holds an Antigravity path ({found}): Sinter keeps Claude paths in its source and '
                          'install rewrites them; edit the file in Sinter instead. Nothing was written.')


def adopt(ctx, record, item_id: str) -> list:
    if not item_id.startswith('settings:'):
        item_id = item_id.strip('/\\').replace('\\', '/')  # `skills\new` from a Windows habit
    if item_id.startswith('settings:hooks.'):
        raise Refusal('A hook entry is adopted by hand: edit settings/shared.json (or the machine list).')
    if item_id.startswith('settings:'):
        if ctx.harness != CLAUDE:
            raise Refusal(CLAUDE_ONLY.format(what='adopt of a setting'))
        entry_id = item_id[len('settings:'):]
        machine_entries = owned_settings.owned(ctx.machine.get('settings', {}))
        live_entry = owned_settings.owned(desired_settings(ctx)).get(entry_id) or (
            owned_settings.Entry(entry_id, tuple(record.settings[entry_id]['path']), None)
            if entry_id in record.settings else None)
        if live_entry is None:
            raise Refusal(f'Sinter owns no settings entry {entry_id}.')
        value = owned_settings.read(owned_settings.load(ctx.claude / 'settings.json'), live_entry)
        if value is owned_settings.MISSING:
            raise Refusal(f'{entry_id} is not in this machine\'s settings.')
        if entry_id in machine_entries or ctx.machine_name == LOCAL:  # local: its own list, never shared.json (I1)
            target, data, label = list_holding(
                ctx, lambda own: entry_id in owned_settings.owned(own.get('settings', {})))
            holder = data.setdefault('settings', {})
            if entry_id == 'permissions.deny' and target == ctx.overlay_path:
                list_overlay.refuse_kind_deny_dropped(ctx, data, value, label)
        else:
            target, label = ctx.sinter / 'settings' / 'shared.json', 'settings/shared.json'
            data = read_json(target, 'The shared settings')
            holder = data
        owned_settings.write(holder, live_entry, unexpand(value, ctx.values))
        _save_json(target, data)
        record.settings[entry_id] = {'path': list(live_entry.path), 'hook': False, 'value': value}
        write_bytes(planning.record_path(ctx.data), planning.record_json(record))
        return [f'Adopted {entry_id} into {label}.']

    planning.inside(ctx, item_id, 'adopt')
    live_path = ctx.claude / item_id
    if not live_path.exists():
        raise Refusal(f'Nothing here at {item_id}.')
    if item_id == CLAUDE_MD:
        if ctx.machine_name == LOCAL:  # rules/ is shared by every list; a local list only picks among them
            raise Refusal(f"A local list's rules are yours: drop or add them in {context_list_label(ctx)}. To take "
                          f"Sinter's CLAUDE.md: install --apply --discard CLAUDE.md{harness_flag(ctx)} (this one goes to "
                          "the backup folder first); carry any text you keep into "
                          f"{posix(ctx.data)}/sinter/own.md (install adds it to CLAUDE.md) or a project's CLAUDE.md.")
        out = _adopt_claude_md(ctx, live_path.read_bytes())
        # The live bytes as they are (CRLF too): the next install then reads `replace` and writes LF; recording the
        # LF form would read `edited` forever (plan review I2).
        record.files[CLAUDE_MD] = planning.sha(live_path.read_bytes())
        write_bytes(planning.record_path(ctx.data), planning.record_json(record))
        return out or ['CLAUDE.md already matches Sinter.']
    wants = desired(ctx)
    if ctx.machine_name == LOCAL:
        raise Refusal(_local_file_refusal(ctx, record, item_id, wants))
    adopted = []
    files = [live_path] if live_path.is_file() else \
        [path for path in sorted(live_path.rglob('*')) if path.is_file() and not ignored(path.relative_to(live_path))]
    parts = item_id.split('/')
    if ctx.harness != CLAUDE and parts[0] in ('hooks', 'agents'):  # Sinter's hooks/ and agents/ install into Claude
        raise Refusal(f'Sinter has no place for {item_id}: its hooks/ and agents/ are Claude-only folders, installed on '
                      f"every Claude machine. keep-local {item_id}{harness_flag(ctx)} keeps it as this machine's own. "
                      'Nothing was written.')
    made = [rel for rel in (posix(path.relative_to(ctx.claude)) for path in files) if _generated(ctx, wants, rel)]
    if made and live_path.is_file():  # j215 T7: ag-command.json holds this machine's paths; Sinter has no source for it
        again = f' install --apply --discard {made[0]}{harness_flag(ctx)} writes it again.' if made[0] in wants else ''
        raise Refusal(f'{made[0]} is generated by install, from no Sinter file: nothing to adopt.{again} Nothing was '
                      'written.')
    files = [path for path in files if posix(path.relative_to(ctx.claude)) not in made]  # review M7: a folder skips it
    if ctx.harness != CLAUDE:  # before any write: a folder never half-adopted
        _refuse_generated(ctx, item_id, wants, files)
    for path in files:
        rel = posix(path.relative_to(ctx.claude))
        if rel in wants and wants[rel].source != 'rules':
            source = ctx.sinter / wants[rel].source
        elif parts[0] == 'skills' and len(parts) >= 2 and NAME.fullmatch(parts[1]) and \
                _skill_folder(wants, parts[1]) is not None:
            # A new file in a skill Sinter already ships: into that skill's own folder, a pack's included.
            source = ctx.sinter / _skill_folder(wants, parts[1]) / Path(rel).relative_to(f'skills/{parts[1]}')
        elif parts[0] == 'skills' and len(parts) >= 2 and NAME.fullmatch(parts[1]):
            source = ctx.sinter / 'skills' / parts[1] / 'skill' / Path(rel).relative_to(f'skills/{parts[1]}')
            if parts[1] not in ctx.machine.get('skills', []):
                target, listed, _ = list_holding(ctx, _holds_list('skills'))
                in_overlay = ctx.overlay_path is not None and target == ctx.overlay_path
                _save_json(target, _with_skill(listed, parts[1], in_overlay))
                ctx.machine.setdefault('skills', []).append(parts[1])
        elif parts[0] in ('hooks', 'agents') and len(parts) == 2:
            source = ctx.sinter / parts[0] / parts[1]
        else:
            raise Refusal(f'Sinter has no place for {rel}.')
        data = path.read_bytes()
        write_bytes(source, data)
        record.files[rel] = planning.sha(data)
        adopted.append(rel)
    write_bytes(planning.record_path(ctx.data), planning.record_json(record))
    skipped = [f'Not adopted (generated by install, from no Sinter file): {", ".join(made)}.'] if made else []
    return ([f'Adopted into Sinter: {", ".join(adopted)}.'] if adopted else ['Nothing to adopt.']) + skipped


def _generated(ctx, wants: dict, rel: str) -> bool:
    """Made by install from no Sinter file: wanted as GENERATED, or (Claude) a prefix copy no install wants now (the
    plugin copy or Pi went), the record still holding it (review M7: else it reads as a new file of the sessions skill)."""
    return (rel in wants and wants[rel].source == config.GENERATED) or \
        (ctx.harness == CLAUDE and rel in (config.AG_PREFIX_COPY, config.PI_PREFIX_COPY))


def keep_local(ctx, record, path: str) -> list:
    path = path.strip('/').replace('\\', '/')
    managed = sorted(each for each in set(desired(ctx)) | set(record.files)
                     if each == path or each.startswith(path + '/'))
    if managed:  # keep-local only quietens what Sinter does not install; a managed file's edit stays a choice
        flag = harness_flag(ctx)
        discard = f'install --apply --discard <id>{flag}'
        route = (f"{discard} takes Sinter's{_drop_skill(ctx, path)}." if ctx.machine_name == LOCAL
                 else f"adopt <id>{flag} keeps this machine's version; {discard} takes Sinter's.")
        raise Refusal(f'{path} is installed by Sinter ({managed[0]}' + (f' and {len(managed) - 1} more' if
                      len(managed) > 1 else '') + f'): {route}')
    if path not in record.keep_local:
        record.keep_local.append(path)
        write_bytes(planning.record_path(ctx.data), planning.record_json(record))
    return [f'Kept as this machine\'s own: {path}.']
