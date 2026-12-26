"""sinter.py rollback (j172 D5): undo the newest backup folder's change from its own manifest (apply.json). The
rollback's own folder holds the reverse manifest, so a second rollback redoes the install; one stopped part way (no
DONE_MARK) is finished by the next run. Plan first; --apply writes, then checks each item against its target (I5)."""
import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from sinterlib import apply as applying
from sinterlib import migrate_end
from sinterlib import plan as planning
from sinterlib import proven
from sinterlib import settings as owned_settings
from sinterlib import store_restore
from sinterlib import store_scan
from sinterlib.config import Refusal, posix
from sinterlib.old_names import OLD_MACHINE_ID, OLD_RECORD_ID

MISSING = owned_settings.MISSING
FILE, SETTING, MACHINE_LIST = 'file', 'setting', 'machine_list'
DONE_MARK = applying.ROLLBACK_DONE_MARK  # a rollback's own folder, once all of it is written
NOTHING = 'The last change here was {what}: nothing to roll back (sinter.py uninstall removes Sinter).'
NOT_INSTALLED = 'Sinter is not installed here: no install record at {path}.'
OUTSIDE = 'Extensions and the side bar are outside the install record: rollback leaves them as they are.'
AGAIN = 'Run sinter.py rollback --apply again to finish.'
RECORD_ID = 'sinter/installed.json'
MACHINE_ID = 'sinter/machine.json'
FORMER_IDS = {OLD_RECORD_ID: RECORD_ID, OLD_MACHINE_ID: MACHINE_ID}  # reader: ids an old install's manifest holds
NOT_A_FILE = '<not a file>'  # T2 M2: a folder where an item's file goes; never a sha, so never source or goal


@dataclass
class Step:
    item: dict
    source: object  # state the change left: sha or None (absent), a setting's value or MISSING
    goal: object    # state this rollback leaves
    live: object = None
    goal_bytes: bytes = None


def _same(one, other) -> bool:
    if one is MISSING or other is MISSING:
        return one is other
    return json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)  # 1 != True, unlike ==


def _relative(item_id: str) -> str:
    """A manifest path stays inside its folder: a damaged or foreign apply.json never reaches outside."""
    parts = PurePosixPath(item_id).parts
    if not parts or PurePosixPath(item_id).is_absolute() or '..' in parts or ':' in parts[0]:
        raise Refusal(f'The manifest names a path outside the config folder: {item_id}. Nothing was written.')
    return item_id


def _entry(item: dict):
    return owned_settings.Entry(item['id'].removeprefix('settings:'), tuple(item['path']), item.get('new'),
                                bool(item.get('hook')))  # JSON list -> tuple (M7)


def _path(claude: Path, data: Path, item: dict) -> Path:
    """Where the item lives now: an old manifest's id maps to its current one. Its backup copy stays under the id
    the manifest holds (frozen)."""
    return (data if item['kind'] == MACHINE_LIST else claude) / _relative(FORMER_IDS.get(item['id'], item['id']))


def _live(claude: Path, data: Path, item: dict, settings: dict):
    if item['kind'] == SETTING:
        return owned_settings.read(settings, _entry(item))
    path = _path(claude, data, item)
    if path.is_file():
        return planning.sha(path.read_bytes())
    return NOT_A_FILE if path.exists() else None


def _states(item: dict) -> tuple:
    """(old, new) of a manifest item."""
    if item.get('kind') == SETTING and isinstance(item.get('path'), list):
        return item.get('old', MISSING), item.get('new', MISSING)
    if item.get('kind') in (FILE, MACHINE_LIST):
        return item.get('old_sha'), item.get('new_sha')
    raise Refusal(f'The manifest holds an item rollback cannot read: {item}. Nothing was written.')


def _made(folder: Path) -> float:
    manifest = folder / applying.MANIFEST
    return (manifest if manifest.is_file() else folder).stat().st_mtime


def _short(commit) -> str:
    if not commit:
        return 'unknown'
    first = str(commit).split()[0]
    return first[:7] if all(char in '0123456789abcdef' for char in first) and len(first) >= 40 else str(commit)


def _stopped_unwritten(folder: Path, record_file: Path) -> bool:
    """Final M3: a change stopped between making its folder and writing its manifest, so it wrote nothing live: no
    apply.json, no done or uninstall mark, and the record not written since the folder was made (an older Sinter's
    install writes it after; equal times refuse)."""
    marks = (applying.MANIFEST, applying.INSTALL_DONE_MARK, DONE_MARK, applying.UNINSTALL_MARK)
    if any((folder / mark).exists() for mark in marks):
        return False
    try:
        return record_file.stat().st_mtime < _made(folder)
    except OSError:
        return False


def _target(data: Path) -> tuple:
    """(newest backup folder with a manifest, its manifest, the newer folders looked past), or the refusal saying why
    there is nothing to roll back."""
    record_file = planning.record_path(data)
    folders = applying.backup_folders(data)
    if not folders:
        if not record_file.exists():
            raise Refusal(NOT_INSTALLED.format(path=posix(record_file)))
        raise Refusal(f'No backup here ({posix(data / "sinter" / "backup")}): nothing to roll back.')
    # M7, T2 M1: a clock set back misorders local names. No record: an uninstall refuses below (its RESTORED.txt
    # touches an older folder that may hold no apply.json).
    later = max(folders[:-1], key=_made, default=None) if record_file.exists() else None
    if later is not None and _made(folders[-1]) < _made(later):
        raise Refusal(f'The backups were made in another order than their names say ({later.name} after '
                      f'{folders[-1].name}; the clock went back?): rollback cannot tell which change was last. '
                      f'Nothing was written.')
    skipped = []
    while folders and record_file.exists() and _stopped_unwritten(folders[-1], record_file):
        skipped.append(folders.pop())
    if not folders:
        raise Refusal(f'No backup here but of changes stopped before they wrote anything '
                      f'({", ".join(posix(each) for each in skipped)}): nothing to roll back.')
    folder = folders[-1]
    if not (folder / applying.MANIFEST).exists():  # uninstall deletes the record; an older Sinter's apply wrote none
        if not record_file.exists():
            raise Refusal(NOTHING.format(what='an uninstall'))
        if (folder / applying.UNINSTALL_MARK).exists():
            raise Refusal(f'The last change here was an uninstall stopped part way ({posix(folder)}): run sinter.py '
                          f'uninstall --apply again to finish it. Nothing was written.')
        if not any((folder / mark).exists() for mark in (applying.INSTALL_DONE_MARK, DONE_MARK)):
                raise Refusal(f'The newest backup ({posix(folder)}) holds no {applying.MANIFEST} and the install record '
                          f'was written after it: an install by older Sinter, so rollback cannot tell what it changed. '
                          f'Nothing was written.')
    manifest = applying.read_manifest(folder)
    if manifest is None or not isinstance(manifest.get('items'), list) or 'record_before' not in manifest:
        raise Refusal(f'The newest backup\'s manifest cannot be read: {posix(folder / applying.MANIFEST)}. Nothing '
                      f'was written.')
    if manifest['record_before'] is None:
        if not record_file.exists() and not (folder / applying.INSTALL_DONE_MARK).exists():  # final M6
            raise Refusal('A first install stopped part way: run the same install again.')
        raise Refusal(NOTHING.format(what='a first install'))
    if not record_file.exists():
        raise Refusal(NOT_INSTALLED.format(path=posix(record_file)))
    return folder, manifest, skipped


def _story(folder: Path, manifest: dict) -> tuple:
    """(install folder name, undone after this change, the install's from, its to)."""
    chain = manifest.get('rollback')
    if not isinstance(chain, dict):
        return folder.name, False, manifest.get('from_commit'), manifest.get('to_commit')
    if chain.get('undone'):
        return chain.get('install'), True, manifest.get('to_commit'), manifest.get('from_commit')
    return chain.get('install'), False, manifest.get('from_commit'), manifest.get('to_commit')


def _plan(claude: Path, data: Path, folder: Path, manifest: dict) -> dict:
    """What this run does: reverse the newest change, or finish a rollback stopped part way (its own manifest
    forward). Each step's live state read now."""
    install, undone, start, end = _story(folder, manifest)
    chain = manifest.get('rollback') if isinstance(manifest.get('rollback'), dict) else None
    finish = chain is not None and not (folder / DONE_MARK).is_file()
    if finish:
        steps = [Step(item, *_states(item)) for item in manifest['items']]
        goal_folder, record_goal, result = folder.parent / str(chain.get('of')), manifest.get('record_after'), undone
        redo_of = chain.get('of')
    else:
        steps = [Step(item, *reversed(_states(item))) for item in reversed(manifest['items'])]
        goal_folder, record_goal, result = folder, manifest['record_before'], not undone
        redo_of = folder.name
    if not isinstance(record_goal, str):
        raise Refusal(f'The newest backup\'s manifest names no record to put back: '
                      f'{posix(folder / applying.MANIFEST)}. Nothing was written.')
    title = (f'Undo the install of {install} ({_short(start)} -> {_short(end)})' if result else
             f'Redo the install of {install} (this undoes the rollback of {redo_of})')
    settings = owned_settings.load(claude / 'settings.json') if any(step.item['kind'] == SETTING for step in steps) \
        else {}
    for step in steps:
        step.live = _live(claude, data, step.item, settings)
    return {'steps': steps, 'finish': finish, 'goal_folder': goal_folder, 'record_goal': record_goal,
            'title': title, 'undone': result, 'install': install, 'start': start, 'end': end}


def _advice(sinter: Path, start, end, canary: bool = False) -> str:
    """M8: the next install puts the undone commit back; how to stay back. The install gate (proven.gate) never
    applies on a canary or without origin/good: no origin/good checkout and no --unproven there (final M8)."""
    good = None if canary else proven.origin_good(sinter)
    token = str(end).split()[0] if end else ''
    back = f'The next install puts {_short(end)} back.'
    if good and not (token and good.startswith(token)):
        return f'{back} To stay back: git checkout origin/good'
    first = str(start).split()[0] if start else ''
    if len(first) < 7 or any(char not in '0123456789abcdef' for char in first):
        return back  # T2 M8: no commit before it (older record, a zip's `no git`): no checkout to name
    gated = (good and proven._is_ancestor(sinter, first, good) is not True and  # no origin/good: never gated
             not proven.docs_after(sinter, good, first))
    return f'{back} To stay back: git checkout {_short(start)}' + (
        ', then install with --unproven only on the user\'s yes' if gated else '')


def _dropped_marks(record_file: Path, record_goal: str) -> list:
    """T2 M4: keep-local marks the live record holds and the record put back lacks (keep-local and adopt write no
    backup, so nothing else names them)."""
    try:
        live = json.loads(record_file.read_text(encoding='utf-8')).get('keep_local') or []
        goal = json.loads(record_goal).get('keep_local') or []
    except (OSError, ValueError, AttributeError):
        return []
    return [str(each) for each in live if each not in goal]


def _later_commit(record_file: Path, manifest: dict):
    """Final M2: the live record's commit when an install that wrote no file (so made no folder) wrote the record after
    the newest change; None when the record holds that change's `to_commit`, or is its `record_before` (an install
    stopped before its record)."""
    try:
        live = record_file.read_bytes()
        commit = json.loads(live.decode('utf-8')).get('commit')
    except (OSError, ValueError, AttributeError):
        return None
    if (not commit or 'to_commit' not in manifest or commit == manifest['to_commit']
            or live == str(manifest.get('record_before')).encode('utf-8')):
        return None
    return commit


def _verb(step: Step) -> str:
    return 'remove' if step.goal is None or step.goal is MISSING else 'put back'


def _changed(step: Step) -> dict:
    """The reverse manifest's item: live state before this rollback -> its goal."""
    item = step.item
    if item['kind'] == SETTING:
        out = {'id': item['id'], 'kind': SETTING, 'path': list(item['path']), 'hook': bool(item.get('hook'))}
        if step.live is not MISSING:
            out['old'] = step.live
        if step.goal is not MISSING:
            out['new'] = step.goal
        return out
    if item['kind'] == MACHINE_LIST:
        return {'id': item['id'], 'kind': MACHINE_LIST, 'old_sha': step.live, 'new_sha': step.goal}
    action = 'add' if step.live is None else 'remove' if step.goal is None else 'replace'
    return {'id': item['id'], 'kind': FILE, 'action': action, 'old_sha': step.live, 'new_sha': step.goal}


def _left(claude: Path, writes: list, item_id: str) -> tuple:
    """(bytes of `item_id` once this rollback is done or None, where they come from): goal bytes when it writes the
    item, else the installed file; b'' when that is there but cannot be read."""
    for step in writes:
        if step.item['id'] == item_id and step.item['kind'] == FILE:
            return step.goal_bytes, f'{item_id} as this rollback leaves it'
    label = f'the installed {posix(claude / item_id)}'
    try:
        return (claude / item_id).read_bytes(), label
    except FileNotFoundError:
        return None, ''
    except OSError:
        return b'', label


def _stores(claude: Path, data: Path, writes: list, undo: bool) -> dict:
    """j727 D1, D5: the stores newer than the code this run leaves, and the lines every plan and apply print."""
    code, label = _left(claude, writes, store_scan.STORE_ITEM)
    target = store_scan.schema_in(code)
    found = store_scan.survey(data, target) if target is not None else []
    unread = code is not None and target is None
    lines = ([f'Cannot read the store schema of {label}: session stores not checked.'] if unread
             else store_restore.plan_lines(found, target, label))
    if undo:
        fence, fence_label = _left(claude, writes, store_scan.FENCE_ITEM)
        lines += store_scan.fence_warning(fence) if fence != b'' else [
            f'Cannot read {fence_label}: whether it checks a newer store is unknown.']
    else:
        redo = store_restore.redo_lines(data)
        lines += ['Aside copies a rollback made of session stores: this redo puts the newer code back, and their '
                  'writes stay out:'] + redo if redo else []
    return {'target': target, 'found': found, 'lines': lines, 'unread': unread}


def _restored(part: dict, now, include_elsewhere: bool) -> list:
    """--restore-stores after the files: D2 per listed store; the last line CHECK_FAIL unless each was restored."""
    if part['unread']:
        return part['lines'] + ['Check: FAIL']
    if not part['found']:
        return part['lines']
    lines, every = store_restore.restore_all(part['found'], part['target'], now, include_elsewhere)
    return [f'Session stores against schema {part["target"]}:'] + lines + ([] if every else [
        'Not every store was restored; each is named above.', 'Check: FAIL'])


def main(claude: Path, data: Path, sinter: Path, apply: bool, discard: list, now, canary: bool = False, *,
         migration: Path, harness: str, restore_stores: bool = False, include_elsewhere: bool = False) -> list:
    """`migration` = migrate's own root (config.config_dir), whatever harness `claude` writes for (review T10b I-1).
    `restore_stores`: after the files, each store newer than the code left goes back to its backup (j727 D2)."""
    migrate_end.refuse_open_rollback(migration)  # M6, review T10a: before the record the resolver now reads
    folder, manifest, skipped = _target(data)
    migrate_end.refuse_migration_install(migration, data, manifest, harness)  # M6: the migration's own install
    planned = _plan(claude, data, folder, manifest)
    steps = planned['steps']
    unknown = [each for each in discard if each not in {step.item['id'] for step in steps}]
    if unknown:
        raise Refusal('Nothing in the rollback is called ' + ', '.join(unknown) + '. Nothing was written.')
    back = [step for step in steps if _same(step.live, step.goal)]
    edited = [step for step in steps if step not in back and not _same(step.live, step.source)]
    blocked = [step for step in edited if step.item['id'] not in discard]
    writes = [step for step in steps if step not in back]
    not_files = [step.item['id'] for step in steps if step.item['kind'] != SETTING and step.live == NOT_A_FILE]
    if apply and not_files:  # a file cannot replace it, and it is the user's: even --discard refuses
        raise Refusal('Not a file now, so nothing was written: ' + ', '.join(not_files) + '. Move each away (rollback '
                      'never deletes it), then run sinter.py rollback --apply again.')
    for step in writes:
        if step.item['kind'] != SETTING and step.goal is not None:
            kept = planned['goal_folder'] / _relative(step.item['id'])
            step.goal_bytes = kept.read_bytes() if kept.is_file() else None
            if step.goal_bytes is None or planning.sha(step.goal_bytes) != step.goal:
                raise Refusal(f'The backup holds no copy of {step.item["id"]} as it was: {posix(kept)}. Nothing was '
                              f'written.')
    part = _stores(claude, data, writes, planned['undone'])
    head = [planned['title']] + ([f'Finishing the rollback stopped part way: {posix(folder)}'] if planned['finish']
                                 else [])
    head += [f'Skipped {posix(each)}: a change stopped before it wrote anything (no {applying.MANIFEST}); delete it by '
             f'hand.' for each in skipped]
    record_file = planning.record_path(data)
    later = None if planned['finish'] else _later_commit(record_file, manifest)
    if later:
        head.append(f'The record was written again since that change, at {_short(later)}, by an install that wrote no '
                    f'file: the rollback puts back the record from before that change.')
    marks = _dropped_marks(record_file, planned['record_goal'])
    tail = ([f'The record put back drops keep-local marks made since that change: {", ".join(marks)}. Mark each '
             f'again after: sinter.py keep-local <path>.'] if marks else [])
    tail += ([_advice(sinter, planned['start'], later or planned['end'], canary)] if planned['undone'] else []) + \
        [OUTSIDE]
    if not apply:
        lines = head + [f'  {_verb(step):<9} {step.item["id"]}' for step in writes if step not in edited]
        lines += [f'  {"edited":<9} {step.item["id"]}' for step in edited]
        lines += [f'  {"put back":<9} {RECORD_ID}']
        if back:
            lines.append(f'Already as the rollback leaves them: {len(back)} (an install or rollback stopped part way).')
        if not_files:
            lines.append('Not a file now, so --apply refuses even with --discard: ' + ', '.join(not_files) + '. Move '
                         'each away first.')
        if edited:
            lines.append('Edited since that change, so --apply refuses: ' + ', '.join(step.item['id'] for step in edited)
                         + '. To roll back anyway: --discard <id> for each (the edit is kept in the rollback\'s backup).')
        if part['found'] and not restore_stores:
            return lines + tail + part['lines'] + ['Roll it back, files only: sinter.py rollback --apply',
                                                   'Roll it back and restore the stores: sinter.py rollback --apply '
                                                   '--restore-stores']
        return lines + tail + part['lines'] + ['Roll it back: sinter.py rollback --apply' + (
            ' --restore-stores' if restore_stores else '') + (' --include-elsewhere' if include_elsewhere else '')]
    if blocked:
        raise Refusal('Edited since that change, so nothing was written: ' +
                      ', '.join(step.item['id'] for step in blocked) + '. To roll back anyway: sinter.py rollback '
                      '--apply --discard <id> for each (the edit is kept in the rollback\'s backup).')
    done_in = folder if planned['finish'] else _new_folder(claude, data, folder, manifest, planned, writes, now)
    if planned['finish']:
        _keep_discarded(claude, data, folder, [step for step in writes if step in edited])
    out = head + [f'Backup: {posix(done_in)}']
    out += _write(claude, data, writes, planned['record_goal'], record_file, done_in, now, out,
                  planned['goal_folder'])
    causes = _verify(claude, data, steps, planned['record_goal'], record_file)
    removed = sum(1 for step in writes if _verb(step) == 'remove')
    out.append(f'Written: {len(writes) - removed} put back, {removed} removed, and the record.' if writes else
               'Written: the record; each item was already back.')
    out += tail + causes + ['Check: FAIL' if causes else 'Check: pass']
    if causes:
        return out  # the files are not as written: no store step until a rerun finishes them
    if restore_stores:
        return out + _restored(part, now, include_elsewhere)
    if part['found']:
        return out + part['lines'] + [f'Stores left newer than this code: restore them: {store_restore.COMMAND}']
    return out + part['lines']


def _new_folder(claude, data, folder, manifest, planned, writes, now) -> Path:
    """The rollback's own backup: live bytes of each file it overwrites or removes, settings.json, and its reverse
    manifest LAST, so a second rollback redoes this one. Any failure here: the folder goes, nothing written."""
    made = applying.new_backup_folder(data, now)
    record_file = planning.record_path(data)
    try:
        for step in writes:
            if step.item['kind'] != SETTING and step.live is not None:
                kept = made / _relative(step.item['id'])
                kept.parent.mkdir(parents=True, exist_ok=True)
                kept.write_bytes(_path(claude, data, step.item).read_bytes())
        if any(step.item['kind'] == SETTING for step in writes) and (claude / 'settings.json').is_file():
            (made / 'settings.json').write_bytes((claude / 'settings.json').read_bytes())
        reverse = {'record_before': record_file.read_bytes().decode('utf-8'), 'record_after': planned['record_goal'],
                   'from_commit': manifest.get('to_commit'), 'to_commit': manifest.get('from_commit'),
                   'rollback': {'of': folder.name, 'install': planned['install'], 'undone': planned['undone']},
                   'items': [_changed(step) for step in writes]}
        (made / applying.MANIFEST).write_bytes(
            (json.dumps(reverse, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
    except (OSError, ValueError) as error:
        import shutil
        shutil.rmtree(made, ignore_errors=True)
        raise Refusal(f'The rollback\'s backup could not be written ({error}). Nothing was written.') from None
    applying.prune_backups(data)
    return made


def _keep_discarded(claude, data, folder, steps) -> None:
    """Finishing a stopped rollback over an edit (--discard): the edit kept in <folder>/discarded/."""
    for step in steps:
        source = claude / 'settings.json' if step.item['kind'] == SETTING else _path(claude, data, step.item)
        if source.is_file():
            kept = folder / 'discarded' / ('settings.json' if step.item['kind'] == SETTING else step.item['id'])
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_bytes(source.read_bytes())


def _write(claude, data, writes, record_goal, record_file, done_in, now, out, goal_folder) -> list:
    """In order; settings.json once, at its first entry; the record LAST, then the done mark."""
    lines, removed, at = [], [], ''
    try:
        settings_done = False
        for step in writes:
            at = step.item['id']
            if step.item['kind'] == SETTING:
                if settings_done:
                    continue
                at = 'settings.json'
                current = owned_settings.load(claude / 'settings.json')
                for each in writes:
                    if each.item['kind'] == SETTING:
                        if each.goal is MISSING:
                            owned_settings.remove(current, _entry(each.item))
                        else:
                            owned_settings.write(current, _entry(each.item), each.goal)
                if current or (goal_folder / 'settings.json').is_file():
                    applying.write_bytes(claude / 'settings.json', owned_settings.dump(current))
                else:  # the change's backup holds no settings.json: that change made it, and nothing else is in it
                    (claude / 'settings.json').unlink(missing_ok=True)
                settings_done = True
            elif step.goal is None:
                _path(claude, data, step.item).unlink(missing_ok=True)
                if step.item['kind'] == FILE:
                    removed.append(step.item['id'])
            else:
                applying.write_bytes(_path(claude, data, step.item), step.goal_bytes)
        at = 'removed folders'
        lines += [f'Not removed (in use?): {posix(stuck)}; delete it by hand.'
                  for stuck in applying.prune_folders(claude, removed)]
        at = RECORD_ID
        applying.write_bytes(record_file, record_goal.encode('utf-8'))
        at = DONE_MARK
        (done_in / DONE_MARK).write_text(f'This rollback finished: {now.isoformat()}.\n', encoding='utf-8')
    except (OSError, Refusal) as error:
        reason = str(error).replace(' Nothing was written.', '').rstrip('.')
        raise applying.Stopped('\n'.join(out + lines + [f'Check: FAIL: stopped at {at}: {reason}. {AGAIN}']))
    return lines


def _verify(claude, data, steps, record_goal, record_file) -> list:
    """I5: each item's live state == its goal, read anew; the record byte for byte."""
    try:
        settings = owned_settings.load(claude / 'settings.json')
        wrong = [step.item['id'] for step in steps
                 if not _same(_live(claude, data, step.item, settings), step.goal)]
        if not record_file.is_file() or record_file.read_bytes() != record_goal.encode('utf-8'):
            wrong.append(RECORD_ID)
    except (OSError, Refusal) as error:
        return [f'The check could not run: {error}']
    return [f'Not as the rollback wrote it: {each}' for each in wrong]
