"""How this machine differs from Sinter: lists, one brief line, the text."""
import re

from sinterlib import apply as applying
from sinterlib import plan as planning
from sinterlib.antigravity import short_commit
from sinterlib.config import (ANTIGRAVITY, CLAUDE, HOOK_SCRIPT_SUFFIXES, LOCAL, NO_GIT, RENAMED, UNMANAGED_SKILLS,
                            Refusal,
                            context_list_label, harness_flag, ignored, list_line, only_caches, posix)
from sinterlib.machine_tokens import tokens_note

GIT_COMMIT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')  # sha-1 or sha-256 object name

EDITED_HERE = 'edited here, not in Sinter'
NEWER = 'newer in Sinter, not installed'
BOTH = 'changed on both sides'
MISSING_HERE = 'recorded but missing here'
UNKNOWN = 'here but unknown to Sinter'
PYTHON = 'Python'
LISTS = (EDITED_HERE, NEWER, BOTH, MISSING_HERE, UNKNOWN, PYTHON)
CAUSES = (EDITED_HERE, NEWER, BOTH, MISSING_HERE, PYTHON)  # fail an install's self-check (D1); UNKNOWN is a note
CHECK_PASS, CHECK_FAIL = 'Check: pass', 'Check: FAIL'
EXTENSIONS_FAILED = 'Extensions: a step above failed (its line says which).'  # review M3: a cause of Check: FAIL
VALIDATE_EXIT = re.compile(r'agy plugin validate --strict: exit (-?\d+)')
HINTS = {EDITED_HERE: 'keep it: sinter.py adopt <id>; drop it: sinter.py install --apply --discard <id>',
         NEWER: 'sinter.py install, then --apply',
         BOTH: 'adopt overwrites Sinter\'s newer version (git shows it); --discard drops this machine\'s',
         MISSING_HERE: 'sinter.py install, then --apply',
         UNKNOWN: 'sinter.py adopt <path>, or sinter.py keep-local <path>'}


def hints(ctx) -> dict:
    """A local list adopts a setting into itself and no file (T1a-L2): its hints name the route that works. Under
    Antigravity each command carries --harness antigravity, and no setting is adopted (NOT_FOR_ANTIGRAVITY)."""
    flag = harness_flag(ctx)
    if flag:
        return _antigravity_hints(ctx, flag)
    if ctx.machine_name != LOCAL:
        return HINTS
    label = context_list_label(ctx)
    return {**HINTS,
            EDITED_HERE: f'keep it: a setting, sinter.py adopt <id> (into {label}); a skill\'s file, '
                         f'{planning.drop_skill(ctx)} in {label}; drop it: sinter.py install --apply --discard <id>',
            BOTH: f"a setting: adopt <id> keeps this machine's (into {label}); --discard <id> takes Sinter's",
            UNKNOWN: 'sinter.py keep-local <path> (a local list adopts no files)'}


def _antigravity_hints(ctx, flag: str) -> dict:
    adopt, discard = f'sinter.py adopt <id>{flag}', f'sinter.py install --apply --discard <id>{flag}'
    keep = f'sinter.py keep-local <path>{flag}'
    if ctx.machine_name != LOCAL:
        return {EDITED_HERE: f'keep it: {adopt}; drop it: {discard}',
                NEWER: f'sinter.py install{flag}, then --apply',
                BOTH: f"{adopt} overwrites Sinter's newer version (git shows it); {discard} drops this machine's",
                MISSING_HERE: f'sinter.py install{flag}, then --apply',
                UNKNOWN: f'sinter.py adopt <path>{flag}, or {keep}'}
    label = context_list_label(ctx)
    return {EDITED_HERE: f'keep it: {planning.drop_skill(ctx)} in {label}; drop it: {discard}',
            NEWER: f'sinter.py install{flag}, then --apply',
            BOTH: f"{discard} takes Sinter's",
            MISSING_HERE: f'sinter.py install{flag}, then --apply',
            UNKNOWN: f'{keep} (a local list adopts no files)'}


def _kept(record, rel: str) -> bool:
    return any(rel == kept or rel.startswith(kept.rstrip('/') + '/') for kept in record.keep_local)


def unknown(ctx, record, items) -> list:
    known = {item.id for item in items} | set(record.files)
    shipped = {item_id.split('/')[1] for item_id in known if item_id.startswith('skills/')}
    found = []
    skills = ctx.claude / 'skills'
    for folder in sorted(skills.iterdir()) if skills.is_dir() else []:
        rel = f'skills/{folder.name}'
        if folder.name in UNMANAGED_SKILLS or _kept(record, rel) or only_caches(folder):
            continue  # only caches: what a removed skill's imports left (E-F4), nothing of the person's
        if folder.name not in shipped:
            found.append(rel)
            continue
        for path in sorted(folder.rglob('*')):
            inner = posix(path.relative_to(ctx.claude))
            if path.is_file() and not ignored(path.relative_to(folder)) and inner not in known \
                    and not _kept(record, inner):
                found.append(inner)
    if ctx.harness == ANTIGRAVITY:  # a plugin's hooks/ and agents/ are Antigravity's: Sinter's are Claude-only (adopt)
        return found
    hooks = ctx.claude / 'hooks'
    for path in sorted(hooks.iterdir()) if hooks.is_dir() else []:
        rel = f'hooks/{path.name}'
        if path.is_file() and path.suffix in HOOK_SCRIPT_SUFFIXES and rel not in known and not _kept(record, rel):
            found.append(rel)
    agents = ctx.claude / 'agents'
    for path in sorted(agents.iterdir()) if agents.is_dir() else []:
        rel = f'agents/{path.name}'
        if path.is_file() and path.suffix == '.md' and rel not in known and not _kept(record, rel):
            found.append(rel)
    return found


def differences(items) -> dict:
    """The planned items by list; UNKNOWN and PYTHON empty."""
    out = {name: [] for name in LISTS}
    for item in items:
        if item.action == planning.EDITED:
            out[BOTH if item.why == 'changed on both sides' else EDITED_HERE].append(item.id)
        elif item.action in (planning.REPLACE, planning.REMOVE, planning.RETIRE):
            out[NEWER].append(item.id)
        elif item.action == planning.ADD:
            out[MISSING_HERE if item.why == 'missing here' else NEWER].append(item.id)
    return out


def lists(ctx, record, items, python_ok) -> dict:
    out = differences(items)
    out[UNKNOWN] = unknown(ctx, record, items)
    if python_ok is False:
        out[PYTHON].append(f'"{ctx.values["python"]}" does not run Python here: set "python" in '
                           f'{context_list_label(ctx)}')
    return out


def _check(ctx, python_ok) -> tuple:
    """(cause lines, note lines) for the machine as written: the record read back from disk, plan and lists anew."""
    named = hints(ctx)
    path = planning.record_path(ctx.data)
    if not path.is_file():  # the apply held a record in memory; only the one on disk counts
        return [f'The install record is missing: {posix(path)}.  [{named[MISSING_HERE]}]'], [], True
    try:
        record = planning.load_record(ctx.data)
        found = lists(ctx, record, planning.build(ctx, record), python_ok)
    except (Refusal, OSError) as error:
        return [f'The check could not run: {error}'], [], True
    causes = [f'{name}: {each}' + (f'  [{named[name]}]' if name in named else '')
              for name in CAUSES for each in found[name]]
    notes = [f'Note: {len(found[UNKNOWN])} {UNKNOWN}: sinter.py status lists them.'] if found[UNKNOWN] else []
    return causes, notes, len(causes) > len(found[PYTHON])  # Python alone: rollback fixes nothing (review I2)


def self_check(ctx, python_ok) -> list:
    """After install --apply (D1): why the machine does not match what was written; empty = pass."""
    return _check(ctx, python_ok)[0]


def validate_causes(lines: list) -> list:
    """Review M2: a non-zero `agy plugin validate --strict` exit (antigravity.validate's first line) is a cause."""
    match = VALIDATE_EXIT.fullmatch(lines[0]) if lines else None
    return [f'Antigravity: agy plugin validate --strict exit {match[1]} (its lines above say why).'] \
        if match and match[1] != '0' else []


def check_lines(ctx, python_ok, made=None, more=()) -> list:
    """Notes, cause lines (the check's, then `more`: the apply's other steps, M2/M3), rollback only when it would undo
    this apply (`made`, its folder) and a cause of the check's is past Python (D5, review I2), then LAST `Check: pass`
    or `Check: FAIL`."""
    causes, notes, undoable = _check(ctx, python_ok)
    command = applying.undo_command(ctx, made) if causes and undoable else ''
    undo = [f'Undo this install: {command}' + (', then --apply.' if command.endswith(' rollback') else '.')
            ] if command else []
    causes += list(more)
    if not causes:
        return notes + [CHECK_PASS]
    return notes + causes + undo + [CHECK_FAIL]


def header(ctx, record) -> list:
    """Lines before the lists, only where they say something: a version read from VERSION (no git there), and a local
    list's file and base. A clone's machine on a repo list gets none."""
    out = [RENAMED.format(old=ctx.renamed_from, new=ctx.machine_name)] if ctx.renamed_from else []
    out += [tokens_note(ctx)] if tokens_note(ctx) else []
    if ctx.harness == ANTIGRAVITY:
        out.append(f'Harness: antigravity ({posix(ctx.claude)}), plugin sinter {short_commit(record.commit)}')
    if record.commit and record.commit != NO_GIT and not GIT_COMMIT.fullmatch(record.commit):
        out.append(f'Sinter version {record.commit} (from its VERSION file).')
    if ctx.machine_name == LOCAL or ctx.overlay_path is not None:
        out.append(f'Machine list: {list_line(ctx)}.')
    return out


def brief(found: dict, harness: str = CLAUDE) -> str:
    """One line, or ''; its command names the tool, since a bare one means the main tool."""
    counts = [f'{len(found[name])} {name}' for name in LISTS if name != PYTHON and found[name]]
    return f'Sinter: {"; ".join(counts)}. Run: sinter.py status --harness {harness}' if counts else ''


def format_status(found: dict, named: dict = HINTS) -> list:
    """`named`: the hints for this machine's list (hints(ctx))."""
    if not any(found.values()):
        return ['This machine matches Sinter.']
    out = []
    for name in LISTS:
        if found[name]:
            out.append(f'{name} ({len(found[name])}):' + (f'  [{named[name]}]' if name in named else ''))
            out += [f'  {each}' for each in found[name]]
    return out
