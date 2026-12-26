"""sinter.py uninstall: each file and settings entry the install record names comes out, unless changed since (kept,
named); what the before-Sinter backup holds for it goes back. Nothing the record does not name is touched (A-F1)."""
import re
import sys
import types
from dataclasses import dataclass
from pathlib import Path

from sinterlib import account_window, cache_place
from sinterlib import apply as applying
from sinterlib import plan as planning
from sinterlib import settings as owned_settings
from sinterlib.config import Refusal, posix
from sinterlib.old_names import MIGRATED_MARK, NEW_STATE, OLD_STATE, OLD_TASK_PREFIX

REMOVE, RESTORE, KEPT = 'remove', 'restore', 'kept'
RESTORED_MARK = 'RESTORED.txt'  # uninstall used this before-Sinter copy; a later install's own copy is the next one
WINDOWS = sys.platform == 'win32'  # the logon task (sessions.py restore --task on) is Windows only
TASK_PREFIX = 'Sinter restore '  # sessions_restore._restore_task's name: 'Sinter restore <project>[ (<account>)]'
EMPTY_RECORD = ('The install record is empty: nothing to uninstall safely. sinter.py install rebuilds the record; '
                'sinter.py status shows what is here.')
PI_STOPPED = 'Uninstall stopped there: nothing else removed, the install record kept.'  # j380 I1: Pi side failed


@dataclass(frozen=True)
class Step:
    id: str          # installed path, or 'settings:<entry id>'
    action: str
    old: object      # live bytes or value
    new: object = None  # what goes back (RESTORE), else None
    why: str = ''
    entry: object = None


def before_sinter(data: Path, record):
    """(folder, note): the first apply's backup the record names (review M2); else the oldest marked one no uninstall
    has used. An install from before the mark has neither: its oldest backup is the first apply's only while fewer
    than BACKUPS_KEPT folders exist (no prune ran); else nothing is restored (review I1: a Sinter-era copy would put
    Sinter's hooks back)."""
    root = data / 'sinter' / 'backup'
    named = root / record.before_sinter if record.before_sinter else None
    if named is not None and applying.has_first_mark(named):
        return named, ''
    marked = [path for path in applying.marked_backups(data) if not (path / RESTORED_MARK).exists()]
    if marked:
        return marked[0], ''
    folders = sorted(path for path in root.iterdir() if path.is_dir()) if root.is_dir() else []
    if not folders:
        return None, 'No backup from before Sinter here: nothing is restored, only removed.'
    if len(folders) < applying.BACKUPS_KEPT:
        return folders[0], (f'No backup is marked as from before Sinter (installed by an older Sinter): restoring from '
                            f'the oldest, {folders[0].name}, the first install\'s, as none was ever pruned here.')
    return None, (f'No backup is marked as from before Sinter (installed by an older Sinter), and older backups were '
                  f'pruned: nothing is restored, only removed. The oldest left, {posix(folders[0])}, may still hold '
                  f'files of yours from before Sinter: look in it by hand.')


def steps(claude: Path, data: Path, record) -> tuple[list, Path | None, str]:
    folder, note = before_sinter(data, record)
    out = []
    ctx = types.SimpleNamespace(claude=claude)
    for item_id in sorted(record.files):
        planning.inside(ctx, item_id, 'The install record')
        path = claude / item_id
        if not path.is_file():
            continue
        live = path.read_bytes()
        saved = folder / item_id if folder is not None else None
        if planning.sha(live) != record.files[item_id]:
            out.append(Step(item_id, KEPT, live, why=_kept_why(data, saved)))
        elif saved is not None and saved.is_file():
            out.append(Step(item_id, RESTORE, live, saved.read_bytes(), f'from {folder.name}'))
        else:
            out.append(Step(item_id, REMOVE, live))
    live_settings = owned_settings.load(claude / 'settings.json')
    saved_file = folder / 'settings.json' if folder is not None else None
    saved_settings = owned_settings.load(saved_file) if saved_file is not None and saved_file.is_file() else {}
    for entry_id in sorted(record.settings):
        kept = record.settings[entry_id]
        entry = owned_settings.Entry(entry_id, tuple(kept['path']), kept['value'], kept['hook'])
        live = owned_settings.read(live_settings, entry)
        if live is owned_settings.MISSING:
            continue
        before = owned_settings.read(saved_settings, entry)
        if not planning.same_setting(live, kept['value']):
            out.append(Step('settings:' + entry_id, KEPT, live, entry=entry,
                            why=_kept_why(data, saved_file if before is not owned_settings.MISSING else None)))
        elif before is not owned_settings.MISSING:
            out.append(Step('settings:' + entry_id, RESTORE, live, before, f'from {folder.name}', entry))
        else:
            out.append(Step('settings:' + entry_id, REMOVE, live, entry=entry))
    return out, folder, note


def _kept_why(data: Path, saved: Path | None) -> str:
    """Review M4: where the person's own copy from before Sinter is, when the backup holds one."""
    if saved is None or not saved.is_file():
        return 'changed since install: yours now'
    return f'changed since install: yours now; before Sinter: {posix(saved.relative_to(data))}'


def _task_name(claude: Path, prefix: str | None = None) -> str:
    """The logon task's name; a second account's config dir `.claude-<name>` adds ` (<name>)` (D9)."""
    account = re.fullmatch(r'\.claude-(' + account_window.NAME.pattern + ')', claude.name)
    return (TASK_PREFIX if prefix is None else prefix) + '<project>' + (f' ({account.group(1)})' if account else '')


def _by_hand(claude: Path, record) -> list:
    """What uninstall leaves to the person: Claude Code's plugins and marketplaces, VS Code extensions, a logon task.
    The task's delete itself, never a sessions.py line: apply removes that script (review I3)."""
    lines = []
    if WINDOWS and 'skills/sessions/sessions.py' in record.files:
        prefixes = list(dict.fromkeys((TASK_PREFIX, OLD_TASK_PREFIX)))  # a task an earlier product name set up too
        finds = ' '.join(f'/C:"{prefix}"' for prefix in prefixes)
        deletes = ' or '.join(f'schtasks /Delete /TN "{_task_name(claude, prefix)}" /F' for prefix in prefixes)
        lines.append(f'  the logon task, if you set Windows to restore sessions at logon: schtasks /Query /FO LIST | '
                     f'findstr {finds} shows its name, then {deletes}')
    plugins = sorted({kept['path'][1] for kept in record.settings.values()
                      if len(kept['path']) > 1 and kept['path'][0] == 'enabledPlugins'})
    markets = sorted({kept['path'][1] for kept in record.settings.values()
                      if len(kept['path']) > 1 and kept['path'][0] == 'extraKnownMarketplaces'})
    lines += [f'  claude plugin uninstall {plugin}' for plugin in plugins]
    lines += [f'  claude plugin marketplace remove {market}' for market in markets]
    lines.append('  VS Code extensions Sinter installed: code --uninstall-extension <id> for each you no longer want')
    return ['Not done by uninstall; run by hand if you want them gone:'] + lines


def _kept(data: Path) -> tuple[str, str]:
    """(the folder uninstall keeps, what waits before deleting it). After migrate its marker is there; deleted before
    `migrate --clean` removed the old folder, the machine reads as an old install again (review T13a M6)."""
    folder = f'{posix(data)}/sinter/ (backups, your machine list copy, own.md)'
    if (data / NEW_STATE / MIGRATED_MARK).exists() and (data / OLD_STATE).exists():
        return folder, (f': delete it by hand only after `sinter.py migrate --clean` has removed {posix(data)}/'
                        f'{OLD_STATE}/ (until then its migrate mark keeps this machine from reading as an old install)')
    return folder, ''


def format_plan(claude: Path, data: Path, record, found: list, note: str) -> list:
    out = [f'Uninstall Sinter (machine "{record.machine}", from {record.sinter}) from {posix(claude)}:']
    if note:
        out.append(note)
    out += _lines(found)
    out.append(f'  remove   {posix(planning.record_path(data).relative_to(data))} (the install record)')
    kept, wait = _kept(data)
    out.append(f'Kept: {kept}{wait or ": delete it by hand when done"}.')
    out += _by_hand(claude, record)
    return out


def _lines(found: list) -> list:
    return [f'  {step.action:<8} {step.id}' + (f' ({step.why})' if step.why else '') for step in found]


def run(claude: Path, data: Path, record, now) -> list:
    found, folder, note = steps(claude, data, record)
    changing = [step for step in found if step.action != KEPT]
    items = [planning.Item(step.id, step.action, step.old, step.new, step.why, step.entry) for step in changing]
    backup = applying._backup(types.SimpleNamespace(claude=claude, data=data), items, now)
    (backup / applying.UNINSTALL_MARK).write_text(f'sinter.py uninstall started: {now.isoformat()}.\n', encoding='utf-8')
    out = [f'Backup: {posix(backup)}'] + ([note] if note else [])
    files = [step for step in changing if step.entry is None]
    for step in files:
        if step.action == RESTORE:
            applying.write_bytes(claude / step.id, step.new)
    removed = [step.id for step in files if step.action == REMOVE]
    for item_id in removed:
        (claude / item_id).unlink(missing_ok=True)
    stuck = applying.prune_folders(claude, removed, whole=True)
    entries = [step for step in changing if step.entry is not None]
    settings_file = claude / 'settings.json'
    marked = folder is not None and applying.has_first_mark(folder)
    if entries:
        live = owned_settings.load(settings_file)
        for step in entries:
            if step.action == RESTORE:
                owned_settings.write(live, step.entry, step.new)
            else:
                owned_settings.remove(live, step.entry)
        if live or not marked or (folder / 'settings.json').is_file():
            applying.write_bytes(settings_file, owned_settings.dump(live))
        else:  # the before-Sinter copy shows no settings.json: Sinter made it, and nothing else is in it
            settings_file.unlink()
    planning.record_path(data).unlink()
    if marked:
        (folder / RESTORED_MARK).write_text(f'sinter.py uninstall restored from here, {now.isoformat()}.\n',
                                            encoding='utf-8')
    out += _lines(found)
    out += [f'Not removed (in use?): {posix(folder)}; delete it by hand.' for folder in stuck]
    kept, wait = _kept(data)
    out.append(f'Uninstalled. Kept: {kept}{wait}.')
    out += _by_hand(claude, record)
    return out


def check(data: Path, record) -> None:
    """Refusal for a missing or empty record, before any write (j380 I1: sinter.py runs it before the Pi side)."""
    if not record.files and not record.settings:  # j172 D6: an empty record, machine name or not, would restore blind
        if not record.machine and not planning.record_path(data).exists():
            raise Refusal(f'Sinter is not installed here: no install record at {posix(planning.record_path(data))}.')
        raise Refusal(EMPTY_RECORD)


def main(claude: Path, data: Path, record, apply: bool, now) -> list:
    check(data, record)
    stays = [line] if (line := cache_place.stays_line(record)) else []
    if not apply:
        found, _, note = steps(claude, data, record)
        return format_plan(claude, data, record, found, note) + stays + [
            f'Remove it: sinter.py uninstall --apply (a backup of everything removed or restored goes to '
            f'{posix(data)}/sinter/backup/ first).']
    return run(claude, data, record, now) + stays
