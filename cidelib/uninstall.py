"""cide.py uninstall: each file and settings entry the install record names comes out, unless changed since (kept,
named); what the before-CIDE backup holds for it goes back. Nothing the record does not name is touched (A-F1)."""
import types
from dataclasses import dataclass
from pathlib import Path

from cidelib import apply as applying
from cidelib import plan as planning
from cidelib import settings as owned_settings
from cidelib.config import Refusal, posix

REMOVE, RESTORE, KEPT = 'remove', 'restore', 'kept'
RESTORED_MARK = 'RESTORED.txt'  # uninstall used this before-CIDE copy; a later install's own copy is the next one


@dataclass(frozen=True)
class Step:
    id: str          # installed path, or 'settings:<entry id>'
    action: str
    old: object      # live bytes or value
    new: object = None  # what goes back (RESTORE), else None
    why: str = ''
    entry: object = None


def before_cide(data: Path):
    """(folder, note): the oldest before-CIDE backup no uninstall has used; an install from before the mark has none,
    so its oldest backup, with a note (a machine past BACKUPS_KEPT applies lost its first)."""
    marked = [path for path in applying.marked_backups(data) if not (path / RESTORED_MARK).exists()]
    if marked:
        return marked[0], ''
    root = data / 'cide' / 'backup'
    folders = sorted(path for path in root.iterdir() if path.is_dir()) if root.is_dir() else []
    if not folders:
        return None, 'No backup from before CIDE here: nothing is restored, only removed.'
    return folders[0], (f'No backup is marked as from before CIDE (installed by an older CIDE): restoring from the '
                        f'oldest, {folders[0].name}; it is from before CIDE only if this machine had '
                        f'{applying.BACKUPS_KEPT} or fewer applies.')


def steps(claude: Path, data: Path, record) -> tuple[list, Path | None, str]:
    folder, note = before_cide(data)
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
            out.append(Step(item_id, KEPT, live, why='changed since install: yours now'))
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
            out.append(Step('settings:' + entry_id, KEPT, live, why='changed since install: yours now', entry=entry))
        elif before is not owned_settings.MISSING:
            out.append(Step('settings:' + entry_id, RESTORE, live, before, f'from {folder.name}', entry))
        else:
            out.append(Step('settings:' + entry_id, REMOVE, live, entry=entry))
    return out, folder, note


def _by_hand(claude: Path, record) -> list:
    """What uninstall leaves to the person: Claude Code's plugins and marketplaces, VS Code extensions, a logon task."""
    lines = []
    if 'skills/sessions/sessions.py' in record.files:
        lines.append(f'  first, if you set Windows to restore sessions at logon: python '
                     f'"{posix(claude)}/skills/sessions/sessions.py" restore --task off (prints a schtasks command)')
    plugins = sorted({kept['path'][1] for kept in record.settings.values()
                      if len(kept['path']) > 1 and kept['path'][0] == 'enabledPlugins'})
    markets = sorted({kept['path'][1] for kept in record.settings.values()
                      if len(kept['path']) > 1 and kept['path'][0] == 'extraKnownMarketplaces'})
    lines += [f'  claude plugin uninstall {plugin}' for plugin in plugins]
    lines += [f'  claude plugin marketplace remove {market}' for market in markets]
    lines.append('  VS Code extensions CIDE installed: code --uninstall-extension <id> for each you no longer want')
    return ['Not done by uninstall; run by hand if you want them gone:'] + lines


def format_plan(claude: Path, data: Path, record, found: list, note: str) -> list:
    out = [f'Uninstall CIDE (machine "{record.machine}", from {record.cide}) from {posix(claude)}:']
    if note:
        out.append(note)
    out += _lines(found)
    out.append(f'  remove   {posix(planning.record_path(data).relative_to(data))} (the install record)')
    out.append(f'Kept: {posix(data)}/cide/ (backups, your machine list copy, own.md): delete it by hand when done.')
    out += _by_hand(claude, record)
    return out


def _lines(found: list) -> list:
    return [f'  {step.action:<8} {step.id}' + (f' ({step.why})' if step.why else '') for step in found]


def run(claude: Path, data: Path, record, now) -> list:
    found, folder, note = steps(claude, data, record)
    changing = [step for step in found if step.action != KEPT]
    items = [planning.Item(step.id, step.action, step.old, step.new, step.why, step.entry) for step in changing]
    backup = applying._backup(types.SimpleNamespace(claude=claude, data=data), items, now)
    out = [f'Backup: {posix(backup)}'] + ([note] if note else [])
    files = [step for step in changing if step.entry is None]
    for step in files:
        if step.action == RESTORE:
            applying.write_bytes(claude / step.id, step.new)
    removed = [step.id for step in files if step.action == REMOVE]
    for item_id in removed:
        (claude / item_id).unlink(missing_ok=True)
    applying.prune_folders(claude, removed, whole=True)
    entries = [step for step in changing if step.entry is not None]
    settings_file = claude / 'settings.json'
    marked = folder is not None and (folder / applying.FIRST_BACKUP_MARK).is_file()
    if entries:
        live = owned_settings.load(settings_file)
        for step in entries:
            if step.action == RESTORE:
                owned_settings.write(live, step.entry, step.new)
            else:
                owned_settings.remove(live, step.entry)
        if live or not marked or (folder / 'settings.json').is_file():
            applying.write_bytes(settings_file, owned_settings.dump(live))
        else:  # the before-CIDE copy shows no settings.json: CIDE made it, and nothing else is in it
            settings_file.unlink()
    planning.record_path(data).unlink()
    if marked:
        (folder / RESTORED_MARK).write_text(f'cide.py uninstall restored from here, {now.isoformat()}.\n',
                                            encoding='utf-8')
    out += _lines(found)
    out.append(f'Uninstalled. Kept: {posix(data)}/cide/ (backups, your machine list copy, own.md).')
    out += _by_hand(claude, record)
    return out


def main(claude: Path, data: Path, record, apply: bool, now) -> list:
    if not record.machine and not record.files and not record.settings:
        raise Refusal(f'CIDE is not installed here: no install record at {posix(planning.record_path(data))}.')
    if not apply:
        found, _, note = steps(claude, data, record)
        return format_plan(claude, data, record, found, note) + [
            f'Remove it: cide.py uninstall --apply (a backup of everything removed or restored goes to '
            f'{posix(data)}/cide/backup/ first).']
    return run(claude, data, record, now)
