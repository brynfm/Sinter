"""The coming install seen before migrate moves anything (spec M2a, M3 last line, M5; plan rev 4.1 I-11, R3 M-4):
install's planner and refusals on the record and live files as migrate will leave them, the paths that install will
write (saved by M3, so rollback covers install's writes), and `migrate --verify` (read-only M5, exit 0/1). Built in
memory, nothing written. Roots from `env` only. migrate_plan's INSTALL_REFUSALS and INSTALL_PREDICTED call here."""
from __future__ import annotations

import dataclasses
import json
import re
import sqlite3
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from sinterlib import config, extensions, migrate_plan, migrate_plugins, migrate_quiet, migrate_store, old_install
from sinterlib import apply as applying
from sinterlib import pack as packing
from sinterlib import plan as planning
from sinterlib import proven
from sinterlib import settings as owned_settings
from sinterlib.migrate import RECORD_SETTINGS_FILE, SETTINGS_FILES, rename_settings, translate_record
from sinterlib.migrate import move_plugin_keys, translate_record_plugins, translate_record_settings
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_INSTALLER, NEW_STATE, OLD_AG_PLUGIN, OLD_ENV_PREFIX, OLD_INSTALLER,
    OLD_MARKETPLACE, OLD_STATE)

INSTALL_LINE = 'the install after migrate{flag} would refuse: {line}'
EDITED_LINE = ('edited on this machine: {items}. Move each aside (keep your copy) or put the installed text back, then '
               'run migrate again')
EDITED_SETTINGS_LINE = ('settings edited on this machine: {items}. For each, set it back to the recorded value in '
                        'settings.json, then run migrate again')
STOPPED_LINE = 'a rollback stopped part way ({folder}): finish it first with {how}, then run migrate again'
STOPPED_OLD = f'{OLD_INSTALLER} rollback --apply from a checkout before the rename'  # sinter.py refuses an old install
FOREIGN_LINE = ('{path}: not an installed file, yet named with the old name: the check after install would fail on it '
                'for good. Rename it or move it out of {root}, then run migrate again')
OLD_WORD = re.compile(rf'(?<![a-z0-9]){re.escape(OLD_STATE)}(?![a-z0-9])', re.IGNORECASE)  # the old name, not a word
SETTINGS_TOKENS = (OLD_MARKETPLACE, OLD_ENV_PREFIX)  # M5: none left in a settings file; the old folder: _state_tokens
CONFIG_FOLDERS = ('.claude', '.gemini')  # M5 (review T13b M-3): the old folder counts under these, never a checkout's
KNOWN_MARKETPLACES = ('plugins', 'known_marketplaces.json')
ROOT_MARK = '<root>'  # a write root's prefix in a recorded item, so only the part below it is matched
OUTSIDE_PATH = re.compile(  # an absolute path left once roots are marked: outside them (checkout, python, projects);
    # unquoted after a space, `=`, `(`, or the colon ending a settings id (`hooks.Stop.x:C:/...`, review I5)
    r'"(?:[a-z]:/|/|~/)[^"]*"' r"|'(?:[a-z]:/|/|~/)[^']*'" r'|(?<![^\s=(:])(?:[a-z]:/|/|~/)\S*', re.IGNORECASE)
TOKENS_DB = 'tokens.db'  # the sessions skill's token store, in the state folder
HANDOFFS = 'handoffs'
FROZEN = (OLD_STATE, MIGRATION_DIR)  # <claude> folders verify never walks: the old folder (kept until clean), stamps


def _open_read_only(path: Path) -> None:
    """Opens `path` read-only and reads its schema: a read-only connection never checkpoints, so the bytes stay."""
    folder = str(Path(__file__).resolve().parents[1] / 'skills' / 'sessions' / 'skill')
    if folder not in sys.path:
        sys.path.append(folder)  # last: nothing already importable is shadowed
    from outside_hook_core import read_only_uri  # a share's empty authority (j570)
    from sqlite_journal import places_of, refuse_linked
    refuse_linked(places_of(path))
    connection = sqlite3.connect(read_only_uri(path.resolve()), uri=True)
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
    """The record as M4.3-M4.5 write it: key, backup field and checkout translated; claude settings ids moved as the
    live keys move (M4.4) and the plugins move (M4.5). File ids stay (the state copy moves no install item: notice/
    stays, migrate_store)."""
    data = _data(env, harness)
    old = old_install.old_record_file(data)
    if old is None:
        return planning.load_record(data)  # migrated (or never old): the record as it is
    kind = 'gemini' if harness == config.ANTIGRAVITY else 'claude'
    translated = translate_record(config.read_json(old, 'The old install record'), checkout, kind, data)
    if kind == 'claude' and isinstance(translated.get('settings'), dict):
        _, names, swapped = rename_settings(owned_settings.load(data / RECORD_SETTINGS_FILE))
        translated['settings'] = translate_record_plugins(translate_record_settings(
            translated['settings'], names, swapped), migrate_plugins.moved_plugins(data))
    return planning.record_from(translated)


def translated_view(env: Mapping[str, str], checkout: Path,
                    harness: str = config.CLAUDE) -> tuple[config.Context, planning.Record]:
    """Install's context and record for `harness` as migrate will leave them. config reads an old install's local
    list and own.md from its old folder (old_install.reading): the bytes the state copy puts where install reads."""
    record = _view_record(env, checkout, harness)
    return config.load(checkout, env, record.machine, record, None, harness=config.HarnessChoice(harness, True)), record


def _live_ctx(ctx: config.Context) -> config.Context:
    """Antigravity reads the old plugin folder while M4.6 has not moved it (its files land in the new one)."""
    if ctx.harness != config.ANTIGRAVITY:
        return ctx
    old = ctx.claude.parent / OLD_AG_PLUGIN
    return dataclasses.replace(ctx, claude=old) if old.is_dir() and not ctx.claude.exists() else ctx


def _planned(view: tuple[config.Context, planning.Record]) -> list:
    """Install's items on the live view (_live_ctx); Claude's settings.json is read with the keys M4.4 renames
    and M4.5 moves already moved."""
    ctx, record = view
    if ctx.harness == config.ANTIGRAVITY:
        return planning.build(_live_ctx(ctx), record)
    settings = move_plugin_keys(rename_settings(owned_settings.load(ctx.claude / RECORD_SETTINGS_FILE))[0],
                                migrate_plugins.moved_plugins(ctx.claude))
    return planning.build(ctx, record, settings)


def _stopped_rollback(ctx: config.Context) -> str | None:
    """install's stopped-rollback refusal (apply.stopped_rollback): on the old folder while the old record is live (the
    state copy brings its backup/ over), else on the new one."""
    old = old_install.old_record_file(ctx.data) is not None
    folder = applying.stopped_rollback(ctx.data, OLD_STATE if old else None)
    return STOPPED_LINE.format(folder=folder, how=STOPPED_OLD if old else f'{NEW_INSTALLER} rollback --apply') \
        if folder else None


def _edited_lines(items: list, record: planning.Record) -> list[str]:
    """Edited files: moved aside or put back; edited settings entries: set back to the recorded value (M-4)."""
    files = [f'{item.id} ({item.why})' for item in items if item.entry is None]
    settings = []
    for item in (item for item in items if item.entry is not None):
        kept = record.settings.get(item.entry.id)
        recorded = isinstance(kept, dict) and 'value' in kept
        settings.append(f'{item.id} (recorded {json.dumps(kept["value"])})' if recorded else f'{item.id} ({item.why})')
    return [*([EDITED_LINE.format(items='; '.join(files))] if files else []),
            *([EDITED_SETTINGS_LINE.format(items='; '.join(settings))] if settings else [])]


def dry_install_refusals(view: tuple[config.Context, planning.Record]) -> list[str]:
    """M2a: what install --apply would refuse on this view: worktree, uncommitted shipped files, the proven gate,
    a renamed list, a stopped rollback, the planner's own refusals, the extensions list, an edited item."""
    ctx, record = view
    lines = [text for text in (config.worktree_text(ctx.sinter, applying=True),) if text]
    dirty = packing.install_dirty(ctx.sinter)
    if dirty:
        lines.append(f'Shipped files have uncommitted changes ({packing.shown_paths(dirty)}): commit them first; the '
                     'install after migrate copies the folder as it is.')
    gated, proved = proven.gate(ctx.sinter, config.is_canary(ctx))
    if not proved:
        lines.append(proven.refusal(gated))
    own = [text for text in (config.renamed_refusal(ctx, record), _stopped_rollback(ctx)) if text]
    try:
        items = _planned(view)
    except (config.Refusal, OSError) as error:
        own.append(str(error))
        items = []
    if ctx.harness == config.CLAUDE and not config.files_only(ctx):  # install plans extensions for a full Claude run
        try:
            extensions.plan(ctx)
        except (config.Refusal, OSError) as error:
            own.append(str(error))
    own += _edited_lines([item for item in items if item.action == planning.EDITED], record)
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


def _pruned(folder: Path, root: Path, going: set[str]) -> bool:
    """apply.prune_folders on this view: a folder inside skills/<name> holding a file install removes and, besides
    such files, only caches (no link) goes."""
    parts = folder.relative_to(root).parts
    if len(parts) < 2 or parts[0] != 'skills':
        return False
    inside = list(folder.rglob('*'))
    if any(config.is_link(path) for path in (folder, *inside)):
        return False
    files = [path for path in inside if path.is_file()]
    gone = [path.relative_to(root).as_posix() in going for path in files]
    return any(gone) and all(flag or config.ignored(path.relative_to(folder)) for path, flag in zip(files, gone))


def _install_leaves(path: Path, root: Path, owned: set[str], going: set[str]) -> bool:
    if path.relative_to(root).as_posix() in owned:
        return False  # install's own: removed, or refused as edited (dry_install_refusals names it)
    folder = path if path.is_dir() else path.parent
    while folder != root and root in folder.parents:
        if _pruned(folder, root, going):
            return False
        folder = folder.parent
    return True


def foreign_old_lines(view: tuple[config.Context, planning.Record]) -> list[str]:
    """Review I3: verify's live scan (_live_old) on this view minus what install removes or prunes; what is left is
    the person's own and fails the check after install for good: the plan refuses first. Only while the old record
    is live (migrate acts on this harness); after, verify alone checks it."""
    ctx, record = view
    if old_install.old_record_file(ctx.data) is None:
        return []
    live = _live_ctx(ctx)
    try:
        items = _planned(view)
        wanted = set(planning.desired(live))
    except (config.Refusal, OSError):
        return []  # dry_install_refusals names it
    going = {item.id for item in items if item.entry is None and item.id not in wanted} | (set(record.files) - wanted)
    root, whole = live.claude, ctx.harness == config.ANTIGRAVITY
    return [FOREIGN_LINE.format(path=path, root=root) for path in _live_old(root, record, whole)
            if _install_leaves(path, root, wanted | going, going)]


def install_refusals(env: Mapping[str, str], checkout: Path) -> list[str]:
    """migrate_plan.INSTALL_REFUSALS: every recorded harness's view."""
    lines: list[str] = []
    for harness in migrate_plan.recorded_harnesses(env):
        if not _recorded(env, harness):
            continue
        try:
            view = translated_view(env, checkout, harness)
            lines += dry_install_refusals(view) + foreign_old_lines(view)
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


def _state_tokens(claude: Path) -> tuple[str, ...]:
    """The old state folder as a settings file names it: under this config folder or any `.claude`/`.gemini`."""
    return (f'{claude.as_posix()}/{OLD_STATE}/', *(f'/{folder}/{OLD_STATE}/' for folder in CONFIG_FOLDERS))


def _settings_tokens(claude: Path) -> list[str]:
    out = []
    for name in SETTINGS_FILES:
        text = _text(claude / name)
        if text is None:
            continue
        text = text.replace('\\\\', '/').replace('\\', '/')
        found = [token for token in SETTINGS_TOKENS if token in text]
        found += [token for token in _state_tokens(claude) if token.casefold() in text.casefold()][:1]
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
    """pluginConfigs options equal M4.5 (v)'s (migrate_plugins.saved_options: the live stamp's saved copies, plugins
    of the saved installed_plugins.json only; none after clean: nothing to compare)."""
    marker = _text(config.config_dir(env) / NEW_STATE / MIGRATED_MARK)
    stamp = (marker or '').strip()
    if not migrate_plan.STAMP_TEXT.fullmatch(stamp):
        return []
    saved = migrate_store.read_saved(config.config_dir(env) / MIGRATION_DIR / stamp)
    return [line for claude in (migrate_quiet.claude_dirs(env) if saved is not None else [])
            for line in migrate_plugins.verify_plugins(claude, migrate_plugins.saved_options(saved, claude), {})]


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


def _write_roots(env: Mapping[str, str], root: Path) -> list[str]:
    """Where install writes, as a recorded item names it: the harness root, each config folder, `~/.claude`,
    `~/.gemini` (absolute and `~/` forms), longest first so a nested root marks whole."""
    home = config.home_dir(env)
    folders = [root, *migrate_quiet.claude_dirs(env), *(home / folder for folder in CONFIG_FOLDERS)]
    return sorted({*(folder.as_posix() for folder in folders), *(f'~/{folder}' for folder in CONFIG_FOLDERS)},
                  key=len, reverse=True)


def _old_in_item(item: str, roots: list[str]) -> bool:
    """Ruling T14a-C2: the old name inside a write root or outside any path (a plugin or marketplace id); never in
    the part of a path above a write root, nor in a path outside them (a checkout folder keeps the old name)."""
    text = item.replace('\\', '/')
    for root in roots:
        text = re.sub(re.escape(root) + r'''(?=/|$|[\s"'])''', ROOT_MARK, text, flags=re.IGNORECASE)
    return bool(OLD_WORD.search(OUTSIDE_PATH.sub('', text)))


def _harness_checks(env: Mapping[str, str], checkout: Path | None, harness: str) -> list[str]:
    root, data = config.harness_dirs(env, harness)
    record_file = planning.record_path(data)
    if not record_file.is_file():
        return []
    record = planning.load_record(data)
    roots = _write_roots(env, root)
    out = [f'{record_file}: records {item}' for item in [*record.files, *record.settings] if _old_in_item(item, roots)]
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
    for harness in (config.SWEPT_HARNESSES if harnesses is None else harnesses):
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
