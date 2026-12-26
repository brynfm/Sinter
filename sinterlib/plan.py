"""What an install would do: each wanted file and owned settings entry against the machine and the record."""
import difflib
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from sinterlib import extensions, old_install
from sinterlib import settings as owned_settings
from sinterlib.config import (ANTIGRAVITY, CLAUDE, CLAUDE_MD, CODEX, LOCAL, PI, Refusal, context_list_label, desired,
                            desired_settings, expand, files_only, harness_flag, list_line, local_list, posix, read_json,
                            refuse_into_plugin, refuse_links, sessions_notes, traits)
from sinterlib.old_names import OLD_BEFORE_FIELD, OLD_STATE

ADD, REPLACE, SAME, REMOVE, RETIRE, EDITED = 'add', 'replace', 'same', 'remove', 'remove (retired)', 'edited'
CHANGES = (ADD, REPLACE, REMOVE, RETIRE, EDITED)
DIFF_LINES = 40  # a longer CLAUDE.md diff is cut, with a count
WINDOWS_PATH = re.compile(r'[A-Za-z]:[\\/]')


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Record:
    machine: str = ''
    sinter: str = ''
    commit: str = ''
    files: dict = field(default_factory=dict)       # installed path -> sha256
    settings: dict = field(default_factory=dict)    # entry id -> {'path': [...], 'hook': bool, 'value': ...}
    keep_local: list = field(default_factory=list)  # installed paths (or folders) this machine keeps as its own
    root: str = ''  # install --root: {root} until a new --root (j786)
    harness: str = ''  # antigravity; '' = claude (j56)
    before_sinter: str = ''  # the first apply's backup folder name; uninstall restores from it (review M2)
    projects_folder: str = ''  # the projects folder the last apply used; the notice hook and doctor read it (j104 M1)
    declined_pieces: list = field(default_factory=list)  # core pieces the machine list leaves out (core_pieces, R14)
    contribute: str = ''  # install --contribute: 'yes' | 'no'; '' = unanswered (sinterlib.contribute, j376)
    store_helper: dict = field(default_factory=dict)  # key storeHelper: release hashes (store_hash, R19, F6)
    level: str = ''  # the usage level this install applied (sinterlib.levels); '' = none named, or from before levels


def record_path(claude: Path) -> Path:
    return claude / 'sinter' / 'installed.json'


FORMER_RECORD_FIELDS = {OLD_BEFORE_FIELD: 'before_sinter'}  # reader: a record field an old install wrote -> its current one
RECORD_KEYS = {'storeHelper': 'store_helper'}  # installed.json key -> Record field, where the two differ


def load_record(claude: Path) -> Record:
    """The install record under `claude`; else an unmigrated old install's (old_record); else an empty one."""
    path = record_path(claude)
    if not path.exists():
        return old_record(claude) or Record()
    return record_from(read_json(path, 'The install record'))


def old_record(data_parent: Path) -> Record | None:
    """An unmigrated old install's record, key and field translated in memory (spec R4); None = none here. The rule:
    old_install.old_record_file, the one migrate's plan uses (rev 4.2 I-1)."""
    path = old_install.old_record_file(data_parent)
    if path is None:
        return None
    return record_from(old_install.translated_record(read_json(path, 'The old install record')))


def record_from(data: dict) -> Record:
    for former, current in FORMER_RECORD_FIELDS.items():
        if former in data and current not in data:
            data[current] = data[former]
    data = {RECORD_KEYS.get(key, key): value for key, value in data.items()}
    return Record(**{key: data[key] for key in Record.__dataclass_fields__ if key in data})


def record_json(record: Record) -> bytes:
    data = asdict(record)
    if not data['root']:
        del data['root']  # no --root: the record an install always wrote, byte for byte
    if not data['harness']:
        del data['harness']  # claude: the record as before j56
    if not data['before_sinter']:
        del data['before_sinter']  # installed before the mark: the record as it was
    if not data['projects_folder']:
        del data['projects_folder']
    if not data['declined_pieces']:
        del data['declined_pieces']  # every core piece installed: the record as before R14
    if not data['contribute']:
        del data['contribute']  # unanswered: the record as before j376
    if not data['level']:
        del data['level']  # no level: the record as before levels
    helpers = data.pop('store_helper')
    if helpers:  # empty = no apply since T19 wrote it: the record as it was
        data['storeHelper'] = helpers
    return (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


@dataclass(frozen=True)
class Item:
    id: str              # installed path, or 'settings:<entry id>'
    action: str
    old: object = None   # live bytes or value; None when absent
    new: object = None   # Sinter's bytes or value; None for a removal
    why: str = ''
    entry: object = None  # the settings Entry, for settings items


def _live(ctx, item_id: str):
    path = ctx.claude / item_id
    return path.read_bytes() if path.is_file() else None


CODEX_OUTSIDE = ("{what} names a path outside Sinter's Codex folders (.codex/, .agents/skills/, .agents/sinter/rules/, .sinter/): {item_id}. "
                 'Nothing was written.')


def inside(ctx, item_id: str, what: str):
    """Refuse an installed-path id that resolves outside {claude}: Sinter writes and removes only there. Codex: only
    inside its prefix fence (codex.inside_prefixes, I4); Pi: inside its agent-folder fence (pi_harness.inside).
    uninstall passes a bare namespace (claude only): Claude."""
    if getattr(ctx, 'harness', CLAUDE) == PI:
        from sinterlib import pi_harness  # here: pi_harness imports plan through pi_session and antigravity
        pi_harness.refuse_outside(ctx, item_id, what)
        return
    if getattr(ctx, 'harness', CLAUDE) == CODEX:
        from sinterlib import codex  # here: codex imports plan through antigravity
        if not codex.inside_prefixes(ctx.claude, item_id):
            raise Refusal(CODEX_OUTSIDE.format(what=what, item_id=item_id))
        return
    try:
        (ctx.claude / item_id).resolve().relative_to(ctx.claude.resolve())
    except ValueError:
        raise Refusal(f'{what} names a path outside {posix(ctx.claude)}: {item_id}. Nothing was written.') from None


def _inside(ctx, path: str) -> str:
    try:
        item_id = Path(path).resolve().relative_to(ctx.claude.resolve()).as_posix()
    except ValueError:
        raise Refusal(f'sinter:retire names a file outside {posix(ctx.claude)}: {path}.') from None
    if ctx.harness == CODEX:  # never reached (build returns before RETIRE): the fence holds anyway
        inside(ctx, item_id, 'sinter:retire')
    return item_id


def same_setting(live, new) -> bool:
    """Equal, or one Windows path written with the other slash: Claude Code writes `C:\\x` where Sinter writes `C:/x`
    (`claude plugin marketplace add`)."""
    if live == new:
        return True
    return isinstance(live, str) and isinstance(new, str) and bool(WINDOWS_PATH.match(new)) \
        and live.replace('\\', '/') == new.replace('\\', '/')


def _judge(item_id, live, new, recorded, same, digest):
    """One wanted thing against the machine (`live`) and the record. `digest` maps a value to its recorded form;
    `same` compares two recorded forms."""
    if live is None:
        return Item(item_id, ADD, None, new, 'missing here' if recorded is not None else '')
    if same(live, new):
        return Item(item_id, SAME, live, new)
    if recorded is not None and same(digest(live), recorded):
        return Item(item_id, REPLACE, live, new)
    why = 'no record' if recorded is None else \
        ('changed on both sides' if not same(digest(new), recorded) else 'edited here')
    return Item(item_id, EDITED, live, new, why)


FULL_RECORD_PREFIXES = ('hooks/', 'sinter/notice/')  # files a full install records and a files-only one never wants
FORMER_RECORD_PREFIXES = (f'{OLD_STATE}/notice/',)  # reader: the same, as an old install recorded them


def full_record_prefixes() -> tuple:
    return (*FULL_RECORD_PREFIXES, *FORMER_RECORD_PREFIXES)


def build(ctx, record: Record, live_settings: dict | None = None) -> list:
    """`live_settings`: settings.json as migrate will leave it (migrate_view, M2a); None = read it here."""
    if files_only(ctx) and (record.settings or any(item_id.startswith(full_record_prefixes())
                                                   for item_id in record.files)):
        # j131 review: removing the hooks while settings.json (no longer owned) still runs them breaks every session
        raise Refusal('This machine has a full Sinter install; a files-only list would leave settings.json hooks '
                      'pointing at removed files. Run sinter.py uninstall first, or keep the full list.')
    items = []
    wants = desired(ctx)
    if ctx.harness in (CODEX, PI):  # I4: every id fenced, record ids included, before anything is judged
        for item_id in record.files:
            inside(ctx, item_id, 'The install record')
        for item_id in wants:
            if item_id not in record.files:
                inside(ctx, item_id, 'The install')
    if ctx.harness == CLAUDE:
        refuse_into_plugin(ctx, wants)
    else:
        refuse_links(ctx, [*wants, *record.files])
    for item_id, want in wants.items():
        items.append(_judge(item_id, _live(ctx, item_id), want.data, record.files.get(item_id),
                            lambda a, b: a == b, sha))
    for item_id in record.files:  # Codex: again, a folder may have become a link while the wants were judged
        inside(ctx, item_id, 'The install record')
    for item_id in sorted(set(record.files) - set(wants)):
        live = _live(ctx, item_id)
        if live is not None:
            items.append(Item(item_id, REMOVE, live) if sha(live) == record.files[item_id]
                         else Item(item_id, EDITED, live, None, 'edited here'))
    if ctx.harness in (CODEX, PI):  # P8, I2: a foreign AGENTS.md moves to own.md; its item replaces (backup keeps it)
        items = _own_moved(ctx, record, items)
    # No retired Claude files, no settings.json in a plugin or under Codex; files-only (j131): settings.json and the
    # retired hooks stay as they are.
    if not traits(ctx.harness).retires_claude_files or not traits(ctx.harness).owns_settings or files_only(ctx):
        return items
    for raw in ctx.retire['files']:
        item_id = _inside(ctx, expand(raw, ctx.values))
        live = _live(ctx, item_id)
        if live is not None and item_id not in wants:
            items.append(Item(item_id, RETIRE, live))

    live_settings = owned_settings.load(ctx.claude / 'settings.json') if live_settings is None else live_settings
    entries = owned_settings.owned(desired_settings(ctx))
    # One item of a list (settings.ITEM_LISTS) and that list whole can take over from each other as the lists change.
    single = {entry_id: whole for entry_id, kept in record.settings.items()
              if (whole := owned_settings.whole_list(kept['path']))}
    for entry in sorted(entries.values(), key=lambda each: owned_settings.whole_list(each.path) is not None):
        live = owned_settings.read(live_settings, entry)
        kept = record.settings.get(entry.id)
        if kept is None and isinstance(live, list) and live and all(
                single.get(f'{entry.id}[{each}]') == entry.id for each in live):
            kept = {'value': live}  # nothing but Sinter's own items in it
        if owned_settings.whole_list(entry.path) in set(record.settings) - set(entries):
            live = owned_settings.MISSING  # goes with the whole list below: written again after it
        item = _judge('settings:' + entry.id, None if live is owned_settings.MISSING else live, entry.value,
                      kept['value'] if kept else None, same_setting, lambda value: value)
        items.append(Item(item.id, item.action, item.old, item.new, item.why, entry))
    for entry_id in sorted(set(record.settings) - set(entries)):
        kept = record.settings[entry_id]
        entry = owned_settings.Entry(entry_id, tuple(kept['path']), kept['value'], kept['hook'])
        live = owned_settings.MISSING if single.get(entry_id) in entries else owned_settings.read(live_settings, entry)
        if live is not owned_settings.MISSING:
            unchanged = same_setting(live, kept['value'])
            items.append(Item('settings:' + entry_id, REMOVE if unchanged else EDITED, live, None,
                              '' if unchanged else 'edited here', entry))
    for entry in owned_settings.retired(live_settings, expand(ctx.retire['hooks'], ctx.values)):
        if entry.id not in entries:
            items.append(Item('settings:' + entry.id, RETIRE, entry.value, None, '', entry))
    for dotted in ctx.retire['settings']:  # a key (or object) Sinter no longer sets: gone when present
        entry = owned_settings.Entry(dotted, tuple(dotted.split('.')), None)
        live = owned_settings.read(live_settings, entry)
        if live is not owned_settings.MISSING and dotted not in entries and not _leaves_planned(items, entry.path, live):
            items.append(Item('settings:' + dotted, RETIRE, live, None, '', entry))
    return [_guard_denials(item) for item in items]


def _own_moved(ctx, record: Record, items: list) -> list:
    """The one change the own.md move makes (I2): AGENTS.md (Codex's `.codex/AGENTS.md`, Pi's agent-folder one)
    EDITED for want of a record, holding the bytes the move takes, becomes REPLACE; every other item stays as judged."""
    from sinterlib import codex, codex_checks, pi_harness  # here: codex imports plan through antigravity
    if ctx.harness == PI:
        move, agents = pi_harness.own_move(ctx, record), pi_harness.AGENTS
    else:
        move, agents = codex_checks.own_move(ctx, record), codex.AGENTS
    if move is None:
        return items
    return [Item(item.id, REPLACE, item.old, item.new, f'your text moves to {posix(move.own)}')
            if item.id == agents and item.action == EDITED and item.why == 'no record' and item.old == move.data
            else item for item in items]


def _guard_denials(item: Item) -> Item:
    """Do not remove an existing denial just because it matches a previous install record."""
    if item.entry is None or item.action not in (REPLACE, REMOVE, RETIRE):
        return item
    path = item.entry.path
    if path == ('permissions', 'deny'):
        old, new = item.old, item.new
    elif path == ('permissions',) and isinstance(item.old, dict) and 'deny' in item.old:
        old = item.old['deny']
        new = item.new.get('deny') if isinstance(item.new, dict) else None
    else:
        return item
    if isinstance(old, list) and (not old or (isinstance(new, list) and all(line in new for line in old))):
        return item
    return Item(item.id, EDITED, item.old, item.new, 'would remove a permission denial', item.entry)


def _leaves_planned(items: list, path: tuple, live) -> bool:
    """True when every leaf of the live object at `path` sits at or under a planned settings entry (j96 M1): the
    retire line is then redundant. A live key nothing plans (a toggle added by hand) would be left as a stub."""
    planned = [item.entry.path for item in items if item.entry is not None and not item.entry.hook]
    leaves = []

    def walk(node, here: tuple):
        if isinstance(node, dict) and node:
            for key, value in node.items():
                walk(value, here + (key,))
        else:
            leaves.append(here)

    walk(live, path)
    return all(any(len(each) > len(path) and leaf[:len(each)] == each for each in planned) for leaf in leaves)


def _shown(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _claude_md_diff(old: bytes, new: bytes) -> list:
    lines = []
    if b'\r\n' in old and old.replace(b'\r\n', b'\n') == new:
        return ['line endings only (CRLF -> LF)']
    if b'\r\n' in old:
        lines.append('line endings CRLF -> LF, and:')
    diff = [line for line in difflib.unified_diff(old.replace(b'\r\n', b'\n').decode('utf-8', 'replace').splitlines(),
                                                  new.decode('utf-8', 'replace').splitlines(), lineterm='', n=0)
            if not line.startswith(('---', '+++', '@@'))]
    lines += [f'    {line}' for line in diff[:DIFF_LINES]]
    if len(diff) > DIFF_LINES:
        lines.append(f'    ... {len(diff) - DIFF_LINES} more changed lines')
    return lines


def local_list_item(ctx):
    """install --machine-file: the copy to <claude>/sinter/machine.json as a plan line (review M4), add or replace (what
    adopt or --sandbox wrote there is lost, so the apply backs it up); None when the copy holds those bytes or no file is
    given. Never an Item of the plan's list: the record would own it and a later install would remove it."""
    target = local_list(ctx.data)
    if ctx.machine_name != LOCAL or ctx.machine_path is None or ctx.machine_path.resolve() == target.resolve():
        return None
    new = ctx.machine_path.read_bytes()
    old = target.read_bytes() if target.is_file() else None
    if new == old:
        return None
    return Item(posix(target), ADD if old is None else REPLACE, old, new, f'from {posix(ctx.machine_path)}')


def edited_route(ctx) -> str:
    """How to settle an edited item, as the plan and the apply's refusal name it. A local list adopts a setting into
    itself and refuses a file adopt (T1a-L2): its file route is --discard, or the skill dropped from its list. Under
    Antigravity each command is whole, with --harness antigravity, and no setting is adopted."""
    flag = harness_flag(ctx)
    if flag:
        discard = f"install --apply --discard <id>{flag} takes Sinter's version"
        if ctx.harness == PI and ctx.machine_name != LOCAL:  # no adopt there
            return f"{discard} and keeps yours in the backup; or move yours elsewhere, then install."
        if ctx.machine_name != LOCAL:
            return f"{discard}; adopt <id>{flag} keeps this machine's."
        return f'''{discard}; to keep this machine's, {drop_skill(ctx)} in {context_list_label(ctx)}.'''
    if ctx.machine_name != LOCAL:
        return "--discard <id> takes Sinter's version; adopt <id> keeps this machine's."
    label = context_list_label(ctx)
    return (f"--discard <id> takes Sinter's version; to keep this machine's: a setting, adopt <id> (into {label}); a "
            f'skill\'s file, {drop_skill(ctx)} in {label}.')


def drop_skill(ctx, name: str = 'the skill') -> str:
    """How a local list drops a skill: from its "skills"; a based one without its own, into "skills_remove" (j493)."""
    own = read_json(ctx.overlay_path, 'The local list') if ctx.overlay_path is not None else {'skills': []}
    return f'drop {name} from "skills"' if 'skills' in own else f'add {name} to "skills_remove"'


def own_route(ctx, items: list) -> str:
    """E-F2: a CLAUDE.md here with no record is the person's own: the way to keep its text, else ''. Codex: an edited
    recorded AGENTS.md (a foreign one moves by itself, P8)."""
    if ctx.harness == CODEX:
        from sinterlib import codex  # here: codex imports plan through antigravity
        if not any(item.id == codex.AGENTS and item.action == EDITED for item in items):
            return ''
        return (f'To keep your own AGENTS.md text: put your text in ~/{codex.OWN_FILE}, then pass --discard '
                f'{codex.AGENTS}.')
    if ctx.harness == PI:
        from sinterlib import pi_harness  # here: pi_harness imports plan through pi_session and antigravity
        if not any(item.id == pi_harness.AGENTS and item.action == EDITED for item in items):
            return ''
        return (f'To keep your own AGENTS.md text: put your text in {posix(ctx.claude)}/{pi_harness.OWN_ID}, then pass '
                f'--discard {pi_harness.AGENTS}.')
    if ctx.harness == ANTIGRAVITY or not any(item.id == CLAUDE_MD and item.action == EDITED and item.why == 'no record'
                                             for item in items):
        return ''
    return (f'To keep your own CLAUDE.md text: move it to {posix(ctx.data)}/sinter/own.md (install adds it to the end '
            'of CLAUDE.md), then --discard CLAUDE.md.')


def heading(ctx) -> str:
    """The plan's first line: the machine (a local list: its file and base), Sinter -> the config dir, {root} and what
    named it."""
    listed = f' ({list_line(ctx)})' if ctx.machine_name == LOCAL or ctx.overlay_path is not None else ''
    root = f'; projects folder {ctx.values["root"]} (from {ctx.root_source})' \
        if ctx.root_source and ctx.harness not in (CODEX, PI) else ''  # F-11: Claude's projects folder only
    return f'Machine "{ctx.machine_name}"{listed}: Sinter {posix(ctx.sinter)} -> {posix(ctx.claude)}{root}'


NOTHING = 'Nothing to write.'


def _own_folder(item: Item) -> str:
    """The skill folder in Sinter's own root an item sits in, else ''."""
    from sinterlib import own_root  # here: it loads this module
    parts = item.id.split('/')
    return '/'.join(parts[:3]) if item.id.startswith(own_root.SKILLS_DIR) and len(parts) > 3 else ''


def _new_own_folders(items: list) -> dict[str, int]:
    """{skill folder all new in Sinter's own root: its file count}: one plan line each, never one per file."""
    actions = {}
    for item in items:
        if folder := _own_folder(item):
            actions.setdefault(folder, []).append(item.action)
    return {folder: len(found) for folder, found in actions.items() if set(found) == {ADD}}


def format_plan(ctx, items: list, vscode=None, command=None) -> list:
    """`vscode`: the extension step's plan (sinterlib.extensions), None when the machine has none. `command`: the install
    flags that name this plan's list and root (default --machine <name>)."""
    command = f'--machine {ctx.machine_name}' if command is None else command
    out = [heading(ctx)]
    out += [f'  note: {each} needs the sessions skill (it runs the skill\'s scripts; add "sessions" to "skills")'
            for each in sessions_notes(ctx)]
    listed = local_list_item(ctx)
    if listed is not None:
        out.append(f'  {listed.action:<8} {listed.id} ({listed.why})')
    same_files = sum(1 for item in items if item.action == SAME and item.entry is None)
    same_settings = sum(1 for item in items if item.action == SAME and item.entry is not None)
    new_folders = _new_own_folders(items) if ctx.harness == CODEX else {}
    out += [f'  {ADD:<8} {folder}/ ({count} files)' for folder, count in new_folders.items()]
    for item in items:
        if item.action == SAME or _own_folder(item) in new_folders:
            continue
        line = f'  {item.action:<8} {item.id}' + (f' ({item.why})' if item.why else '')
        if item.entry is not None and item.action in (REPLACE, EDITED):
            line += f': {_shown(item.old)} here; Sinter has {_shown(item.new)}'
        elif item.entry is not None and item.action == ADD:
            line += f': {_shown(item.new)}'
        if item.id == CLAUDE_MD and item.action in (REPLACE, EDITED) and item.old is not None:
            diff = _claude_md_diff(item.old, item.new)
            head = diff.pop(0) if diff and not diff[0].startswith(' ') else ''
            out.append(line + (f': {head}' if head else ':'))
            out += diff
            continue
        out.append(line)
    out.append(f'  same     {same_files} files, {same_settings} settings entries')
    out += extensions.format_lines(ctx, vscode)
    edited = [item.id for item in items if item.action == EDITED]
    if not any(item.action in CHANGES for item in items) and not extensions.pending(vscode) and listed is None:
        if not ctx.planned_level:
            out.append(NOTHING)
            return out
        out.append('Nothing to write besides the level.')
    harness = '' if ctx.harness == CLAUDE else f' --harness {ctx.harness}'
    if edited:
        out.append(f'Edited on this machine: for each, {edited_route(ctx)} ' +
                   ' '.join(f'--discard {each}' for each in edited))
        out += [line for line in (own_route(ctx, items),) if line]
        if ctx.planned_level:  # profile takes no --discard
            out.append(f'Settle these first, at the level set now: sinter.py install{harness} --apply with the '
                       '--discard flags, or adopt. Then:')
    verb = f'install {command}'
    if ctx.planned_level:  # install would still read the level the list has
        verb = f'profile --tier {ctx.planned_level}{harness}'
    out.append(f'Write it: sinter.py {verb.rstrip()} --apply (a backup of everything '
               f'replaced or removed goes to {posix(ctx.data)}/sinter/backup/ first).')
    return out
