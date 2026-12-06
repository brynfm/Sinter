"""The coming install seen before migrate moves anything (spec M2a, M3 last line, M5; plan rev 4.1 I-11, R3 M-4):
install's planner and refusals on the record and live files as migrate will leave them, the paths that install will
write (saved by M3, so rollback covers install's writes), and `migrate --verify` (read-only M5, exit 0/1). Built in
memory, nothing written. Roots from `env` only. migrate_plan's INSTALL_REFUSALS and INSTALL_PREDICTED call here."""
from __future__ import annotations

import dataclasses
import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from sinterlib import config, migrate_plan, migrate_plugins, migrate_quiet, migrate_store, old_install, proven
from sinterlib import pack as packing
from sinterlib import plan as planning
from sinterlib import settings as owned_settings
from sinterlib.migrate import RECORD_SETTINGS_FILE, SETTINGS_FILES, rename_settings, translate_record
from sinterlib.migrate import translate_record_settings
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_STATE, OLD_AG_PLUGIN, OLD_ENV_PREFIX, OLD_MARKETPLACE, OLD_STATE)

INSTALL_LINE = 'the install after migrate{flag} would refuse: {line}'
EDITED_LINE = ('edited on this machine: {items}. Move each aside (keep your copy) or put the installed text back, then '
               'run migrate again')
OLD_WORD = re.compile(rf'(?<![a-z0-9]){re.escape(OLD_STATE)}(?![a-z0-9])', re.IGNORECASE)  # the old name, not a word
SETTINGS_TOKENS = (OLD_MARKETPLACE, OLD_ENV_PREFIX, f'/{OLD_STATE}/')  # M5: none left in a settings file
KNOWN_MARKETPLACES = ('plugins', 'known_marketplaces.json')
TOKENS_DB = 'tokens.db'  # the sessions skill's token store, in the state folder
HANDOFFS = 'handoffs'
FROZEN = (OLD_STATE, MIGRATION_DIR)  # <claude> folders verify never walks: the old folder (kept until clean), stamps


def _open_read_only(path: Path) -> None:
    """Opens `path` read-only and reads its schema: a read-only connection never checkpoints, so the bytes stay."""
    connection = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        connection.execute('SELECT count(*) FROM sqlite_master').fetchone()
    finally:
        connection.close()


OPEN_DATABASE: Callable[[Path], None] = _open_read_only  # tests see whether a database was opened


# --- the view (M2a) ---

def _data(env: Mapping[str, str], harness: str) -> Path:
    return config.harness_dirs(env, harness)[1]


def _recorded(env: Mapping[str, str], harness: str) -> bool:
    data = _data(env, harness)
    return old_install.old_record_file(data) is not None or planning.record_path(data).is_file()


def _view_record(env: Mapping[str, str], checkout: Path, harness: str) -> planning.Record:
    """The record as M4.3 and M4.4 write it: key, backup field and checkout translated; claude settings ids moved
    as the live keys move. File ids stay (the state copy moves no install item: notice/ stays, migrate_store)."""
    data = _data(env, harness)
    old = old_install.old_record_file(data)
    if old is None:
        return planning.load_record(data)  # migrated (or never old): the record as it is
    kind = 'gemini' if harness == config.ANTIGRAVITY else 'claude'
    translated = translate_record(config.read_json(old, 'The old install record'), checkout, kind, data)
    if kind == 'claude' and isinstance(translated.get('settings'), dict):
        _, names, swapped = rename_settings(owned_settings.load(data / RECORD_SETTINGS_FILE))
        translated['settings'] = translate_record_settings(translated['settings'], names, swapped)
    return planning.record_from(translated)


def translated_view(env: Mapping[str, str], checkout: Path,
                    harness: str = config.CLAUDE) -> tuple[config.Context, planning.Record]:
    """Install's context and record for `harness` as migrate will leave them. A local list is read from the old
    folder while it has not moved (the state copy moves it to the place the context names)."""
    data = _data(env, harness)
    record = _view_record(env, checkout, harness)
    machine_file = None
    if record.machine == config.LOCAL and not config.local_list(data).is_file():
        old_list = data / OLD_STATE / config.local_list(data).name
        machine_file = old_list if old_list.is_file() else None
    ctx = config.load(checkout, env, record.machine, record, machine_file, harness=config.HarnessChoice(harness, True))
    if machine_file is not None:
        ctx = dataclasses.replace(ctx, machine_path=config.local_list(data))  # as after the copy: no list item
    return ctx, record


def _planned(view: tuple[config.Context, planning.Record]) -> list:
    """Install's items on the live view: Antigravity reads the old plugin folder while M4.6 has not moved it; Claude's
    settings.json is read with the keys M4.4 renames already renamed."""
    ctx, record = view
    if ctx.harness == config.ANTIGRAVITY:
        old = ctx.claude.parent / OLD_AG_PLUGIN
        live = dataclasses.replace(ctx, claude=old) if old.is_dir() and not ctx.claude.exists() else ctx
        return planning.build(live, record)
    settings = rename_settings(owned_settings.load(ctx.claude / RECORD_SETTINGS_FILE))[0]
    return planning.build(ctx, record, settings)


def dry_install_refusals(view: tuple[config.Context, planning.Record]) -> list[str]:
    """M2a: what install --apply would refuse on this view: worktree, uncommitted shipped files, the proven gate,
    a renamed list, the planner's own refusals, an edited item."""
    ctx, record = view
    lines = [text for text in (config.worktree_text(ctx.sinter, applying=True),) if text]
    dirty = packing.install_dirty(ctx.sinter)
    if dirty:
        lines.append(f'Shipped files have uncommitted changes ({packing.shown_paths(dirty)}): commit them first; the '
                     'install after migrate copies the folder as it is.')
    gated, proved = proven.gate(ctx.sinter, config.is_canary(ctx))
    if not proved:
        lines.append(proven.refusal(gated))
    own = [text for text in (config.renamed_refusal(ctx, record),) if text]
    try:
        items = _planned(view)
    except (config.Refusal, OSError) as error:
        own.append(str(error))
        items = []
    blocked = [item for item in items if item.action == planning.EDITED]
    if blocked:
        own.append(EDITED_LINE.format(items='; '.join(f'{item.id} ({item.why})' for item in blocked)))
    return lines + [INSTALL_LINE.format(flag=config.harness_flag(ctx), line=line) for line in own]


def install_predicted(view: tuple[config.Context, planning.Record]) -> list[Path]:
    """I-11: what install's apply writes or deletes: items and CLAUDE.md under the write root, settings.json when an
    entry changes, the record (always) and a local list copy under `<data>/<new state>/`. The backup folder's name is
    a time: rollback removes it with the new state folder."""
    ctx, record = view
    try:
        items = _planned(view)
    except (config.Refusal, OSError):
        items = []  # INSTALL_REFUSALS names it: migrate refuses before it saves
    changing = [item for item in items if item.action in planning.CHANGES]
    paths = [ctx.claude / item.id for item in changing if item.entry is None]
    if any(item.entry is not None for item in changing):
        paths.append(ctx.claude / RECORD_SETTINGS_FILE)
    paths.append(planning.record_path(ctx.data))
    if planning.local_list_item(ctx) is not None:
        paths.append(config.local_list(ctx.data))
    return paths


def install_refusals(env: Mapping[str, str], checkout: Path) -> list[str]:
    """migrate_plan.INSTALL_REFUSALS: every recorded harness's view."""
    lines: list[str] = []
    for harness in migrate_plan.recorded_harnesses(env):
        if not _recorded(env, harness):
            continue
        try:
            lines += dry_install_refusals(translated_view(env, checkout, harness))
        except (config.Refusal, OSError) as error:
            lines.append(INSTALL_LINE.format(flag=' --harness antigravity' if harness == config.ANTIGRAVITY else '',
                                             line=error))
    return list(dict.fromkeys(lines))


def predicted_writes(env: Mapping[str, str], checkout: Path) -> list[Path]:
    """migrate_plan.INSTALL_PREDICTED: every recorded harness's predicted paths (M3 saves them, absent ones absent)."""
    paths: list[Path] = []
    for harness in migrate_plan.recorded_harnesses(env):
        if not _recorded(env, harness):
            continue
        try:
            paths += install_predicted(translated_view(env, checkout, harness))
        except (config.Refusal, OSError):
            continue  # install_refusals names it
    return paths


# --- verify (M5) ---

def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding='utf-8-sig')
    except OSError:
        return None


def _settings_tokens(claude: Path) -> list[str]:
    out = []
    for name in SETTINGS_FILES:
        text = _text(claude / name)
        if text is None:
            continue
        text = text.replace('\\\\', '/').replace('\\', '/')
        found = [token for token in SETTINGS_TOKENS if token in text]
        if found:
            out.append(f'{claude / name}: holds {", ".join(found)}')
    known = claude.joinpath(*KNOWN_MARKETPLACES)
    if OLD_MARKETPLACE in (_text(known) or ''):
        out.append(f'{known}: holds {OLD_MARKETPLACE}')
    return out


def _state_checks(claude: Path) -> list[str]:
    """tokens.db opens (read-only); every old handoff is in the new folder."""
    new, old = claude / NEW_STATE, claude / OLD_STATE
    out = []
    database = new / TOKENS_DB
    if database.is_file():
        try:
            OPEN_DATABASE(database)
        except sqlite3.Error as error:
            out.append(f'{database}: does not open: {error}')
    elif (old / TOKENS_DB).is_file():
        out.append(f'{database}: missing ({old / TOKENS_DB} has one)')
    if (old / HANDOFFS).is_dir():
        missing = sorted(path.name for path in (old / HANDOFFS).iterdir() if not (new / HANDOFFS / path.name).exists())
        if missing:
            out.append(f'{new / HANDOFFS}: missing {", ".join(missing)}')
    return out


def _options(env: Mapping[str, str]) -> list[str]:
    """pluginConfigs options equal the saved settings' (the live stamp's copy; none after clean: nothing to compare)."""
    marker = _text(config.config_dir(env) / NEW_STATE / MIGRATED_MARK)
    stamp = (marker or '').strip()
    if not migrate_plan.STAMP_TEXT.fullmatch(stamp):
        return []
    saved = migrate_store.read_saved(config.config_dir(env) / MIGRATION_DIR / stamp)
    out = []
    for claude in migrate_quiet.claude_dirs(env) if saved is not None else []:
        entry = saved.files.get(str(claude / RECORD_SETTINGS_FILE))
        if entry is None or not entry.present:
            continue
        try:
            configs = json.loads((saved.folder / migrate_store.SAVED_DIR / entry.copy).read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        configs = configs.get('pluginConfigs') if isinstance(configs, dict) else None
        suffix = '@' + OLD_MARKETPLACE
        options = {key[:-len(suffix)]: value.get(migrate_plugins.OPTIONS_KEY) if isinstance(value, dict) else None
                   for key, value in (configs if isinstance(configs, dict) else {}).items() if key.endswith(suffix)}
        out += migrate_plugins.verify_plugins(claude, options, {})
    return out


def _live_old(root: Path, record: planning.Record, whole: bool) -> list[Path]:
    """Paths under `root` holding the old name: the whole write root (a plugin folder), else the top level and the
    folders install writes into (the record's first parts), never the state, stamp or old folders."""
    found = [path for path in sorted(root.iterdir()) if OLD_WORD.search(path.name) and path.name not in FROZEN] \
        if root.is_dir() else []
    tops = [root] if whole else [root / top for top in sorted({Path(item).parts[0] for item in record.files})
                                 if top not in (*FROZEN, NEW_STATE)]
    for top in tops:
        if top.is_dir():
            found += [path for path in sorted(top.rglob('*')) if OLD_WORD.search(path.relative_to(root).as_posix())]
    return list(dict.fromkeys(found))


def _harness_checks(env: Mapping[str, str], checkout: Path | None, harness: str) -> list[str]:
    root, data = config.harness_dirs(env, harness)
    record_file = planning.record_path(data)
    if not record_file.is_file():
        return []
    record = planning.load_record(data)
    out = [f'{record_file}: records {item}' for item in [*record.files, *record.settings] if OLD_WORD.search(item)]
    out += [f'{path}: an old name' for path in _live_old(root, record, harness == config.ANTIGRAVITY)]
    if checkout is not None:  # status: nothing to do
        flag = ' --harness antigravity' if harness == config.ANTIGRAVITY else ''
        try:
            items = _planned(translated_view(env, checkout, harness))
        except (config.Refusal, OSError) as error:
            return [*out, f'install{flag}: {error}']
        to_do = [item.id for item in items if item.action in planning.CHANGES]
        if to_do:
            out.append(f'install{flag}: {len(to_do)} to do ({packing.shown_paths(to_do)}): status is not up to date')
    return out


def verify_after_install(env: Mapping[str, str], checkout: Path | None = None,
                         harnesses: Iterable[str] | None = None) -> list[str]:
    """M5 = `migrate --verify`: problem lines, empty = pass. Migrate's checks (settings, marketplaces, tokens.db,
    handoffs, options; with `checkout`, no name row left to rename), then per harness (`harnesses`, default every
    installed one): no recorded or live path under its write root holds the old name outside frozen folders; with
    `checkout`, install has nothing to do. Reads only."""
    out = [f'not migrated: {line}' for line in migrate_plan.old_install(env)]
    for claude in migrate_quiet.claude_dirs(env):
        out += _settings_tokens(claude) + _state_checks(claude)
    out += _options(env)
    if checkout is not None:
        try:
            out += [f'names: {result.db}: rows still under the old prefix {result.counts}'
                    for result in migrate_plan.names_plan(env, checkout) if result.matches]
        except migrate_plan.Refused as refused:
            out += refused.lines
    for harness in (config.HARNESSES if harnesses is None else harnesses):
        out += _harness_checks(env, checkout, harness)
    return out


def run_cli(args, env: Mapping[str, str], checkout: Path) -> int:
    """`migrate --verify [--rehearse DIR]`: the rehearsal guard first (R3 M-4: no database opens on a refusal)."""
    others = [flag for flag, given in (('--apply', args.apply), ('--rollback', args.rollback is not None),
                                       ('--end', args.end), ('--clean', args.clean), ('--check', args.check),
                                       ('--accept-loss', args.accept_loss), ('--moved-from', args.moved_from)) if given]
    if others:
        print(f'migrate: --verify goes alone (with --rehearse), not with {", ".join(others)}; nothing done')
        return 1
    if args.rehearse is not None:
        rehearse = Path(args.rehearse)
        print(migrate_plan.REHEARSAL_LINE.format(dir=rehearse.resolve()))
        refused = migrate_plan.rehearse_refusals(env, checkout, migrate_plan.record_roots(env), rehearse,
                                                 migrate_plan.real_roots())
        if refused:
            print('Refused before any check:')
            for line in refused:
                print(f'  - {line}')
            return 1
    problems = verify_after_install(env, checkout)
    for line in problems:
        print(f'  - {line}')
    print(f'verify: FAIL ({len(problems)})' if problems else 'verify: pass')
    return 1 if problems else 0
