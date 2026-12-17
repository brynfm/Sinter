"""Migrate's apply side (spec M3 save, M4 steps, M7 record): `migrate --apply` refuses as the plan does, saves its
copies, then runs STEPS in order, each marked done in record.json after its acts. No resume: a stop or a crash leaves a
half run -> `migrate --rollback <stamp>`, then start over. The plan side (refusals, saved set, rehearsal guards) lives in
migrate_plan, re-exported here. Roots come from the `env` argument only. Old state folders are never written: copied,
only the bulk moves take from them. Crash points go through migrate_store.CRASH_POINT, one seam for all of migrate."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sinterlib import config, migrate_plugins, migrate_quiet, migrate_store
from sinterlib import migrate_plan as plan_side  # the module: its migrate_plan() is re-exported below
from sinterlib.migrate_plan import (  # noqa: F401 (the plan API, re-exported for the installer, status and doctor)
    DISK_MARGIN, NOTHING_OLD, PLAN_FILE, REHEARSAL_LINE, ROLLBACK_FILE, STEPS, USED_STAMP_FILES, NamesResult, Plan,
    RecordRoots, Refused, StateFolder, antigravity_pairs, build_plan, claude_parents, copy_sizes, gemini_root, half_runs, migrate_plan,
    names_plan, new_name_refusals, old_install, old_record_roots, plan_text, quiet_refusals, real_roots,
    rehearse_refusals, saved_sources, state_folders, write_set_refusals)
from sinterlib.migrate_store import (
    COPY_SKIPPED, INSTALLED_FILE, CreatedList, NewDirs, Record, SavedSet, bulk_in, copy_state, not_copied_in, save_copies,
    verb_restored, write_atomic, write_end)
from sinterlib.old_names import (
    NEW_AG_PLUGIN, NEW_BEFORE_FIELD, NEW_ENV_PREFIX, NEW_HANDOFF_ALLOW, NEW_INSTALLER, NEW_MARKETPLACE, NEW_RECORD_KEY,
    NEW_STATE, OLD_AG_PLUGIN, OLD_BEFORE_FIELD, OLD_ENV_PREFIX, OLD_HANDOFF_ALLOW, OLD_MARKETPLACE, OLD_RECORD_KEY,
    OLD_STATE)

PENDING_FILE = 'pending.json'  # stamp folder: {"harnesses": [...]}, install pending per recorded harness (T13 reads
# and clears it); outside every state folder, so never hashed
AG_MANIFEST = 'plugin.json'  # the Antigravity plugin's manifest; its `name` is the plugin's name
STOP_LINE = 'stopped at {step}: run `migrate --rollback {stamp}`, then start over'
SETTINGS_FILES = ('settings.json', 'settings.local.json')
RECORD_SETTINGS_FILE = 'settings.json'  # the file the install record's settings entries track


@dataclass
class Run:
    """One apply: what every step reads. `saved` = the M3 copies, `created` = created.json."""
    env: Mapping[str, str]
    checkout: Path
    plan: Plan
    record: Record
    saved: SavedSet
    created: CreatedList
    moved_from: Path | None
    now: object


def _crash(step: str, when: str) -> None:
    migrate_store.CRASH_POINT(step, when)  # through the store's global: one seam for every migrate crash point


def _read_object(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_object(path: Path, data: dict) -> None:
    write_atomic(path, (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))


def _rename_keys(data: dict, names: Mapping[str, str]) -> dict:
    """`data` with each key in `names` renamed in its place, values kept; a new key already there wins (old dropped)."""
    renamed = {}
    for key, value in data.items():
        target = names.get(key, key)
        if target != key and target in data:
            continue
        renamed[target] = value
    return renamed


def _swap_allow(allow: list) -> list:
    """OLD_HANDOFF_ALLOW -> NEW_HANDOFF_ALLOW in its place; one entry when both were there."""
    swapped = []
    for item in allow:
        item = NEW_HANDOFF_ALLOW if item == OLD_HANDOFF_ALLOW else item
        if item == NEW_HANDOFF_ALLOW and item in swapped:
            continue
        swapped.append(item)
    return swapped


# --- M4.2 state ---

def step_state(run: Run) -> list[str]:
    """Each old state folder copied to its new name (copy_state: bulk moved, notice/ left, installed.json then the
    marker last); record.json names the old folder before its copy begins (C-3)."""
    for state in run.plan.states:
        run.record.add_old_dir(state.old)
        copy_state(state.old, state.new, bulk_in(state.kind, state.old), not_copied_in(state.kind, state.old),
                   run.created)
    return []


# --- M4.3 record ---

def _moved_id(item: str, parent: Path) -> str:
    """A file id under the old state folder -> the new one, only where the new folder holds that path (notice stays)."""
    prefix = OLD_STATE + '/'
    if item.startswith(prefix) and (parent / NEW_STATE / item[len(prefix):]).exists():
        return NEW_STATE + '/' + item[len(prefix):]
    return item


def translate_record(data: dict, checkout: Path, kind: str, parent: Path) -> dict:
    """The record key -> NEW_RECORD_KEY = the running checkout, the first-backup field renamed (values kept), key order
    kept; claude records: file ids moved by the state copy. machine.json is left as it is (machine_tokens maps it)."""
    translated = _rename_keys(data, {OLD_RECORD_KEY: NEW_RECORD_KEY, OLD_BEFORE_FIELD: NEW_BEFORE_FIELD})
    translated[NEW_RECORD_KEY] = checkout.as_posix()
    files = translated.get('files')
    if kind == 'claude' and isinstance(files, dict):
        translated['files'] = {_moved_id(str(item), parent): value for item, value in files.items()}
    return translated


def step_record(run: Run) -> list[str]:
    for state in run.plan.states:
        path = state.new / INSTALLED_FILE
        data = _read_object(path) if path.is_file() else None
        if data is not None:
            _write_object(path, translate_record(data, run.checkout, state.kind, state.new.parent))
    return []


# --- M4.4 settings ---

def rename_settings(data: dict) -> tuple[dict, dict[str, str], bool]:
    """(renamed settings, env names moved old -> new, handoff allow swapped): env OLD_ENV_PREFIX* -> NEW_ENV_PREFIX*
    with the live value (a new key already set wins), the handoff allow entry in its place."""
    renamed = dict(data)
    block = data.get('env')
    names = {name: NEW_ENV_PREFIX + name[len(OLD_ENV_PREFIX):] for name in block if name.startswith(OLD_ENV_PREFIX)} \
        if isinstance(block, dict) else {}
    if names:
        renamed['env'] = _rename_keys(block, names)
    permissions = data.get('permissions')
    allow = permissions.get('allow') if isinstance(permissions, dict) else None
    swapped = isinstance(allow, list) and OLD_HANDOFF_ALLOW in allow
    if swapped:
        renamed['permissions'] = {**permissions, 'allow': _swap_allow(allow)}
    return renamed, names, swapped


def translate_record_settings(settings: dict, names: Mapping[str, str], swapped: bool) -> dict:
    """Record ids follow the live keys moved: `env.<old>` -> `env.<new>` with its path, the recorded value kept (an
    edit stays an edit: M4.4 ruling); `permissions.allow` recorded list swapped as the live one was."""
    translated = {}
    for item, entry in settings.items():
        name = item[len('env.'):] if item.startswith('env.') else None
        if name in names and isinstance(entry, dict):
            translated[f'env.{names[name]}'] = {**entry, 'path': ['env', names[name]]}
        elif item == 'permissions.allow' and swapped and isinstance(entry, dict) and isinstance(entry.get('value'), list):
            translated[item] = {**entry, 'value': _swap_allow(entry['value'])}
        else:
            translated[item] = entry
    return translated


PLUGIN_SECTIONS = ('enabledPlugins', 'pluginConfigs')  # settings keyed `<plugin>@<marketplace>` that M4.5 moves


def _moved_plugin_ids(plugins: Iterable[str]) -> dict[str, str]:
    return {f'{plugin}@{OLD_MARKETPLACE}': f'{plugin}@{NEW_MARKETPLACE}' for plugin in plugins}


def move_plugin_keys(settings: dict, plugins: Iterable[str]) -> dict:
    """Live settings as M4.5 leaves them: each moved plugin's `<section>.<p>@<old>` key under `<p>@<new>` (a new key
    already there wins); `enabledPlugins` as the CLI writes it: true only when the old value was true, every moved
    plugin present. The plan's view of what install will read after migrate."""
    moved = _moved_plugin_ids(plugins)
    renamed = dict(settings)
    for section in PLUGIN_SECTIONS:
        block = settings.get(section)
        if not moved or not (isinstance(block, dict) or section == 'enabledPlugins'):
            continue
        block = block if isinstance(block, dict) else {}
        if section == 'enabledPlugins':  # run_plugin_step: install, then disable unless the old value was true
            block = {**block, **{old: block.get(old) is True for old in moved}}
        if moved.keys() & block.keys():
            renamed[section] = _rename_keys(block, moved)
    return renamed


def translate_record_plugins(settings: dict, plugins: Iterable[str]) -> dict:
    """Record ids follow M4.5's moved plugins: `<section>.<p>@<old>[...]` -> `<section>.<p>@<new>[...]` with its path,
    the recorded value kept (an edit stays an edit, as M4.4); a new id already recorded wins. Without it the new id
    has no record, and the first mod shipped off reads as a machine edit and install refuses."""
    moved = _moved_plugin_ids(plugins)
    paths: dict[str, list] = {}
    for item, entry in settings.items():
        path = entry.get('path') if isinstance(entry, dict) else None
        if (isinstance(path, list) and len(path) >= 2 and path[0] in PLUGIN_SECTIONS and path[1] in moved
                and item == '.'.join(map(str, path))):
            paths[item] = [path[0], moved[path[1]], *path[2:]]
    translated = _rename_keys(settings, {item: '.'.join(map(str, path)) for item, path in paths.items()})
    for item, path in paths.items():
        new = '.'.join(map(str, path))
        if translated.get(new) is settings[item]:  # moved here, not a new id already recorded
            translated[new] = {**settings[item], 'path': path}
    return translated


def step_settings(run: Run) -> list[str]:
    """Each Claude config folder's settings.json and settings.local.json (saved at M3), then its new record's
    settings ids for what settings.json moved."""
    for claude in migrate_quiet.claude_dirs(run.env):
        moved: tuple[dict[str, str], bool] = ({}, False)
        for name in SETTINGS_FILES:
            path = claude / name
            if not path.is_file() or not path.read_text(encoding='utf-8-sig').strip():
                continue  # absent or empty: nothing to rename
            data = _read_object(path)
            if data is None:  # may hold old names: never a silent skip (N2)
                return [f'settings: {path}: not a JSON object migrate can read']
            renamed, names, swapped = rename_settings(data)
            if renamed != data:
                _write_object(path, renamed)
            if name == RECORD_SETTINGS_FILE:
                moved = (names, swapped)
        record = claude / NEW_STATE / INSTALLED_FILE
        data = _read_object(record) if record.is_file() else None
        if data is not None and isinstance(data.get('settings'), dict) and (moved[0] or moved[1]):
            _write_object(record, {**data, 'settings': translate_record_settings(data['settings'], *moved)})
    return []


# --- M4.5 plugins ---

def step_plugins(run: Run) -> list[str]:
    moved_to = run.checkout if run.moved_from else None
    for claude in migrate_quiet.claude_dirs(run.env):
        lines = migrate_plugins.run_plugin_step(claude, run.checkout, run.saved, run.created, run.moved_from, moved_to,
                                                env=run.env)
        if lines:
            return lines
        moved = migrate_plugins.moved_plugins(claude, run.saved)
        record = claude / NEW_STATE / INSTALLED_FILE
        data = _read_object(record) if moved and record.is_file() else None
        if data is not None and isinstance(data.get('settings'), dict):
            translated = translate_record_plugins(data['settings'], moved)
            if translated != data['settings']:
                _write_object(record, {**data, 'settings': translated})
    return []


# --- M4.6 Antigravity ---

def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()  # install's record hash (plan.sha)


def _follow_manifest_hash(record: Path, old: bytes, new: bytes) -> None:
    """The Antigravity record's manifest hash -> the renamed bytes, only where it held the old bytes' hash: install then
    judges migrate's rename as its own write; an edited manifest stays EDITED. Only the new state folder's record."""
    data = _read_object(record) if record.is_file() else None
    files = data.get('files') if data is not None else None
    if isinstance(files, dict) and files.get(AG_MANIFEST) == _sha(old):
        _write_object(record, {**data, 'files': {**files, AG_MANIFEST: _sha(new)}})


def _unsaved(folder: Path, saved: SavedSet) -> list[str]:
    """Files under `folder` with no saved copy; SQLite sidecars are folded into their database's copy (M-2)."""
    held = {os.path.normcase(key) for key, entry in saved.files.items() if entry.present}
    return [str(Path(directory) / name) for directory, _, names in os.walk(folder) for name in sorted(names)
            if not name.endswith(COPY_SKIPPED) and os.path.normcase(str(Path(directory) / name)) not in held]


def step_antigravity(run: Run) -> list[str]:
    """Plugin folder and plugin_data copied to the new name, the copy's manifest renamed, then the old ones removed
    (else both load). Every file removed must be saved (M3) first: one that is not stops the step before any change."""
    pairs = [(old, new) for old, new in antigravity_pairs(run.env) if old.is_dir()]
    unsaved = [path for old, _ in pairs for path in _unsaved(old, run.saved)]
    if unsaved:
        return [f'antigravity: {path} was not saved before the run: nothing removed' for path in unsaved]
    for _, new in pairs:
        run.created.add(new)
    for old, new in pairs:
        shutil.copytree(old, new)
    manifest = antigravity_pairs(run.env)[0][1] / AG_MANIFEST
    data = _read_object(manifest) if manifest.is_file() else None
    if data is not None and data.get('name') == OLD_AG_PLUGIN:
        old_bytes = manifest.read_bytes()
        _write_object(manifest, {**data, 'name': NEW_AG_PLUGIN})
        _follow_manifest_hash(gemini_root(run.env) / NEW_STATE / INSTALLED_FILE, old_bytes, manifest.read_bytes())
    for old, _ in pairs:
        shutil.rmtree(old)
    return []


# --- M4.7 names, M4.8 end ---

def step_names(run: Run) -> list[str]:
    """The sessions verb with --apply, only when the dry run found a name to rename; record.json keeps each pair (R4)."""
    if not any(result.matches for result in run.plan.names):
        return []
    try:
        results = plan_side.run_names(run.env, run.checkout, apply=True)
    except Refused as refused:
        return refused.lines
    run.record.names = {old: new for result in results for old, new in result.renamed}
    return []


def install_lines(checkout: Path, harnesses: list[str]) -> list[str]:
    installer = checkout / NEW_INSTALLER
    return [f'python "{installer}" install{"" if harness == config.CLAUDE else f" --harness {harness}"} --apply'
            for harness in harnesses]


def step_end(run: Run) -> list[str]:
    """end.json (write point (a)): every file the listing walks; the names databases skipped (the verb reverses
    them). Then install pending per recorded harness."""
    stamp_dir = run.plan.stamp_dir
    write_end(stamp_dir, run.saved, run.created, NewDirs(stamp_dir).paths(), verb_restored(run.saved), run.now)
    _write_object(stamp_dir / PENDING_FILE, {'harnesses': list(run.plan.harnesses)})
    return []


STEP_ACTS: dict[str, Callable[[Run], list[str]]] = {
    'state': step_state, 'record': step_record, 'settings': step_settings, 'plugins': step_plugins,
    'antigravity': step_antigravity, 'names': step_names, 'end': step_end}


# --- apply ---

def _refused(lines: list[str]) -> int:
    print('Refused before any change:')
    for line in lines:
        print(f'  - {line}')
    return 1


def _error_line(step: str, error: Exception) -> str:
    """An expected error (a file, a value) by its text; any other by its type too (N1)."""
    return f'{step}: {error}' if isinstance(error, (OSError, ValueError)) else f'{step}: {type(error).__name__}: {error}'


def _stopped(step: str, lines: list[str], stamp_dir: Path) -> int:
    for line in lines:
        print(line)
    if not (lines and lines[-1].startswith('stopped at ')):  # the plugin step ends with its own sub-step's line
        print(STOP_LINE.format(step=step, stamp=stamp_dir.name))
    return 2


def migrate_apply(env: Mapping[str, str], checkout: Path, now, stamp: str | None, moved_from: Path | None,
                  rehearse: Path | None = None) -> int:
    """0 = done (or nothing old), 1 = refused before any write, 2 = stopped part way (a half run: rollback, then start
    over). record.json is the first write: from there on a crash is a half run every verb refuses but rollback."""
    stamp = stamp if stamp is not None else plan_side.new_stamp()
    plan = build_plan(env, checkout, stamp, rehearse)
    for line in plan.lines:
        print(line)
    if plan.refusals:
        return _refused(plan.refusals)
    if plan.nothing_old:
        return 0
    again = quiet_refusals(env, plan.states, rehearse)  # M1 again: the names dry run and the sizes took time
    if again:
        return _refused(again)
    stamp_dir = plan.stamp_dir
    stamp_dir.mkdir(parents=True, exist_ok=True)
    record = Record(stamp_dir)
    record.names = {}
    try:  # from record.json on, any error = a half run: the stop line and exit 2 (N1); a crash (BaseException) passes
        write_atomic(stamp_dir / PLAN_FILE, plan_text(plan).encode('utf-8'))
        saved = save_copies(stamp_dir, plan.sources)
    except Exception as error:  # noqa: BLE001
        return _stopped('saved', [_error_line('saved', error)], stamp_dir)
    run = Run(env, checkout, plan, record, saved, CreatedList(stamp_dir), moved_from, now)
    for step in STEPS:
        _crash(step, 'before')
        try:
            lines = STEP_ACTS[step](run)
        except Exception as error:  # noqa: BLE001
            lines = [_error_line(step, error)]
        if lines:
            return _stopped(step, lines, stamp_dir)
        record.mark(step)
        _crash(step, 'after')
    print(f'migrated: {stamp_dir} (undo: `migrate --rollback {stamp}`)')
    print(f'install pending: {", ".join(plan.harnesses) or "none"}; run:')
    for line in install_lines(checkout, plan.harnesses):
        print(f'  {line}')
    return 0


def run_cli(args, env: Mapping[str, str], checkout: Path, now) -> int:
    """Every `migrate` mode but the plan (migrate_plan.run_cli calls here)."""
    if args.verify:
        from sinterlib import migrate_view  # imports this module: loaded when called
        return migrate_view.run_cli(args, env, checkout)
    if args.end or args.clean:
        from sinterlib import migrate_end as end_side  # imports this module: loaded when called
        return end_side.run_cli(args, env, checkout, now)
    if args.rollback is not None:
        if args.apply or args.moved_from:
            print('migrate: --rollback goes alone (with --check or --accept-loss); nothing done')
            return 1
        from sinterlib import migrate_rollback as rollback_side  # imports this module: loaded when called
        return rollback_side.migrate_rollback(
            env, checkout, args.rollback or args.stamp or None, args.check, args.accept_loss, rollback_side.ask,
            Path(args.rehearse) if args.rehearse is not None else None, now=now)
    if args.check or args.accept_loss:
        print('migrate: --check and --accept-loss go with --rollback (or --end); nothing done')
        return 1
    if not args.apply:
        print('migrate: --moved-from goes with --apply (the plan takes no old checkout folder); nothing done')
        return 1
    if args.rehearse is not None and not args.rehearse.strip():
        print('migrate: --rehearse needs a folder; nothing done')  # given empty: refused, never a real run
        return 1
    return migrate_apply(dict(env), checkout, now, args.stamp, Path(args.moved_from) if args.moved_from else None,
                         Path(args.rehearse) if args.rehearse is not None else None)
