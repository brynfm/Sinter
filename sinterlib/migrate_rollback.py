"""Migrate's rollback (spec M6): `migrate --rollback [<stamp>]` puts back the state a migration found; rerunnable,
each step checks state first. Order: rehearsal guards, M1, nothing to undo, rollback_refusals, the listing (files
lost) with one typed yes, then rollback.json started, markers and new records out of the resolver's way (M-4),
ROLLBACK_STEPS, rollback.json finished, the last step printed. Old state folders are never written but by the bulk
moves back. Exit 0 done or nothing to undo; 1 refused before the rollback started (rollback.json absent); 2 any
failure once started (rollback open: a rerun resumes, the listing skipped). Roots from `env` only."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sinterlib import config, migrate_plugins, migrate_quiet, migrate_store
from sinterlib import migrate_plan as plan_side
from sinterlib.config import config_dir
from sinterlib.migrate import PENDING_FILE
from sinterlib.migrate_plan import (
    DEVICE_NAMES, NAMES_VERB, REHEARSAL_LINE, ROLLBACK_FILE, SESSIONS_SCRIPT, STAMP_FORMAT, STAMP_TEXT, STEPS,
    StateFolder)
from sinterlib.migrate_store import (
    INSTALLED_FILE, RECORD_FILE, SAVED_DIR, SAVED_FILE, BulkList, CreatedList, NewDirs, Record, SavedSet, copy_back,
    format_listed, listing, read_end, read_saved, stamp_folders, verb_restored, write_atomic)
from sinterlib.process import which_outside_start
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_EXTENSION, NEW_SESSION_PREFIX, NEW_STATE, OLD_EXTENSION, OLD_INSTALLER,
    OLD_MARKETPLACE, OLD_RECORD_KEY, OLD_SESSION_PREFIX, OLD_STATE)

ROLLBACK_STEPS = ('bulk', 'copy_back', 'created', 'orphan_mark', 'new_dirs')  # M6 (1)-(5); C-1: bulk before deletes
MARKERS_POINT = 'rollback:markers'  # CRASH_POINT 'after': markers and new records gone, no step run yet (M-4)
YES_WORD = 'yes'  # the one typed yes over a non-empty listing
ORPHAN_MARK = '.orphaned_at'  # Claude Code's mark in a cache folder whose marketplace was removed
SESSIONS_DB_PARTS = ('.claude', 'session-roles', 'sessions.db')  # sessions_base.DATABASE under a project folder
NAMES_REACHED = STEPS[STEPS.index('names') - 1]  # done = apply reached the names step: its verb may have run
TEMP_NAME = r'\.[a-z0-9_]{8}\.tmp(-wal|-shm|-journal)?'  # migrate_store._temp_beside: mkstemp(prefix=name + '.',
# suffix='.tmp'), and its SQLite sidecars after a hard kill mid-copy (M-6)
EDITOR_COMMANDS = ('code', 'code-insiders')  # probed with --list-extensions for the last step's flag
EDITOR_TIMEOUT_SECONDS = 60
NOTHING_TO_UNDO = 'nothing to undo: no migration record here'
ROLLED_BACK = 'nothing to undo: rolled back already'
DEFAULT_STAMP = 'stamp {stamp}: the last used (another: `migrate --rollback <stamp>`)'
STOPPED = 'rollback stopped at {step}: fix what the lines above name, then run `migrate --rollback {stamp}` again'
FIX_FORWARD = 'fix forward: rollback holds once a later install ran or Claude Code pruned the old cache (M-8)'


def _stdin_is_tty() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def ask(prompt: str) -> str:
    """The default `confirm`: one line typed at the terminal."""
    try:
        return input(prompt)
    except EOFError:
        return ''


def _run_editor(args: list[str], env: Mapping[str, str]) -> tuple[int, str]:
    """which_outside_start: Python 3.10, 3.11 on Windows search the starting folder first even with `path` (M-5)."""
    exe = which_outside_start(args[0], which=lambda name: shutil.which(name, path=plan_side._env_value(env, 'PATH')))
    if exe is None:
        return 127, f'{args[0]}: not found'
    try:
        done = subprocess.run([exe, *args[1:]], capture_output=True, text=True, timeout=EDITOR_TIMEOUT_SECONDS,
                              env=dict(env))
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)
    return done.returncode, done.stdout


STDIN_IS_TTY: Callable[[], bool] = _stdin_is_tty  # a typed yes needs a terminal (m3); tests set it
RUN_EDITOR: Callable[[list[str], Mapping[str, str]], tuple[int, str]] = _run_editor  # `<editor> --list-extensions`


def _time(now) -> str:
    return (now or datetime.now()).isoformat(timespec='seconds')


class RollbackRecord:
    """rollback.json: started, finished times. Open = started, not finished; half_runs reads a truthy finished."""

    def __init__(self, stamp_dir: Path) -> None:
        self.path = stamp_dir / ROLLBACK_FILE

    def _data(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict) -> None:
        write_atomic(self.path, (json.dumps(data, indent=2) + '\n').encode('utf-8'))

    def start(self, now=None) -> None:
        if not self.started():
            self._write({'started': _time(now), 'finished': None})

    def finish(self, now=None) -> None:
        self._write({'started': self._data().get('started') or _time(now), 'finished': _time(now)})

    def started(self) -> bool:
        return bool(self._data().get('started'))

    def finished(self) -> bool:
        return bool(self._data().get('finished'))

    def open(self) -> bool:
        return self.started() and not self.finished()


@dataclass
class Undo:
    """One rollback: what every step reads."""
    env: Mapping[str, str]
    checkout: Path
    stamp_dir: Path
    saved: SavedSet


def _crash(step: str, when: str) -> None:
    migrate_store.CRASH_POINT(step, when)


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _under(path: Path, folder: Path) -> bool:
    inner, outer = (os.path.normcase(os.path.abspath(item)) for item in (path, folder))
    return inner == outer or inner.startswith(outer.rstrip('\\/') + os.sep)


def _delete(path: Path) -> None:
    """A link (symlink, junction) itself, never its target; a folder whole; a file. config.is_link: Path.is_junction
    is Python 3.12+ (floor 3.10)."""
    if config.is_link(path):
        try:
            path.unlink()
        except OSError:
            os.rmdir(path)
    elif path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _bulk_at_new(stamp_dir: Path, folder: Path) -> list[Path]:
    return [new for _, new in BulkList(stamp_dir).moves() if _exists(new) and _under(new, folder)]


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _claude_dirs(env: Mapping[str, str], saved: SavedSet) -> list[Path]:
    """migrate_quiet.claude_dirs plus each config folder whose plugin registry was saved (an account folder holds no
    old things once migrated, so env alone misses it)."""
    found = list(migrate_quiet.claude_dirs(env))
    for key in saved.files:
        path = Path(key)
        if path.parent.name == 'plugins' and path.name in ('known_marketplaces.json', 'installed_plugins.json'):
            found.append(path.parent.parent)
    return plan_side._dedupe(found)


def plugin_step_ran(claude: Path, saved: SavedSet) -> bool:
    return migrate_plugins.plugin_trigger(claude, saved=saved)  # carry 8: the saved copies, never the live files


def _saved_installed(claude: Path, saved: SavedSet) -> dict:
    return migrate_plugins._Saved(saved).json(claude / 'plugins' / 'installed_plugins.json')


def _old_cache_used(claude: Path, saved: SavedSet) -> bool:
    """The step ran with a plugin from the old marketplace: only then did a cache folder exist to be pruned (a machine
    with no plugins rolls back: S M6 rev 5.2 I-2)."""
    return plugin_step_ran(claude, saved) and bool(migrate_plugins._old_plugins(_saved_installed(claude, saved)))


def _old_install_paths(claude: Path, saved: SavedSet) -> list[Path]:
    """Each saved old-marketplace plugin entry's absolute `installPath` (Claude Code prunes per version folder:
    T10-M2)."""
    plugins = _saved_installed(claude, saved).get('plugins')
    entries = [entry for key, value in (plugins.items() if isinstance(plugins, dict) else [])
               if str(key).endswith('@' + OLD_MARKETPLACE) and isinstance(value, list) for entry in value]
    paths = [entry.get('installPath') for entry in entries if isinstance(entry, dict)]
    return plan_side._dedupe(Path(path) for path in paths if isinstance(path, str) and Path(path).is_absolute())


def _new_record_commit(env: Mapping[str, str]) -> str | None:
    for parent in (config_dir(env), plan_side.gemini_root(env)):
        record = parent / NEW_STATE / INSTALLED_FILE
        if record.is_file():
            return str(_json(record).get('commit') or '') or None
    return None


def rollback_refusals(stamp_dir: Path, env: Mapping[str, str]) -> list[str]:
    """Before listing and start(), check and accept-loss runs too. C-3, I-1, the pruned cache (M-8) always; M-8's
    commit check only before the rollback starts (its own markers phase removes the new record)."""
    refusals = [f'{old}: the old state folder is missing: removing the new one would leave no state folder; put it '
                'back, then run the rollback again' for old in Record(stamp_dir).old_dirs if not old.is_dir()]
    refusals += [f'bulk: {old} and {new} are both there: merge them or move one aside by hand, then run the rollback '
                 'again' for old, new in BulkList(stamp_dir).moves() if _exists(old) and _exists(new)]
    end = read_end(stamp_dir)
    if end is not None and end.install_commit and not RollbackRecord(stamp_dir).open():
        commit = _new_record_commit(env)
        if commit != end.install_commit:
            refusals.append(f'an install ran after the migration install (record commit {commit or "none"}, '
                            f'migration install {end.install_commit}): its writes are outside the saved set; '
                            + FIX_FORWARD)
    saved = read_saved(stamp_dir)
    if saved is not None:
        for claude in _claude_dirs(env, saved):
            cache = claude / 'plugins' / 'cache' / OLD_MARKETPLACE
            if not _old_cache_used(claude, saved):
                continue
            gone = [cache] if not cache.is_dir() else [path for path in _old_install_paths(claude, saved)
                                                         if not path.is_dir()]
            refusals += [f'{path} is gone (pruned) while the plugin step ran: ' + FIX_FORWARD for path in gone]
    return refusals


# --- the steps (each checks state first: a rerun redoes nothing done) ---

def _made_by_migrate(undo: Undo) -> Callable[[Path], bool]:
    created = {os.path.normcase(os.path.abspath(path)) for path in CreatedList(undo.stamp_dir).paths()}
    folders = NewDirs(undo.stamp_dir).paths()
    return lambda path: (os.path.normcase(os.path.abspath(path)) in created
                         or any(_under(path, folder) for folder in folders))


def clear_markers(undo: Undo) -> None:
    """M-4, before step 1 on start and every rerun: each migrate-made new installed.json, then `.migrated`, out of the
    new state folders: the resolver (record or marker) reads the old folders from here on."""
    made = _made_by_migrate(undo)
    folders = plan_side._dedupe([*NewDirs(undo.stamp_dir).paths(),
                                 *(old.parent / NEW_STATE for old in Record(undo.stamp_dir).old_dirs)])
    for folder in folders:
        for name in (INSTALLED_FILE, MIGRATED_MARK):
            if (folder / name).is_file() and made(folder / name):
                (folder / name).unlink()


def step_bulk(undo: Undo) -> list[str]:
    """(1) each bulk.json entry at its new place, old place absent, moved back (same volume rename)."""
    lines = []
    for old, new in BulkList(undo.stamp_dir).moves():
        if _exists(old) and _exists(new):
            lines.append(f'bulk: {old} and {new} are both there: merge them or move one aside by hand')
        elif _exists(new):
            old.parent.mkdir(parents=True, exist_ok=True)
            os.rename(new, old)
    return lines


def _names_problems(code: int, text: str) -> list[str]:
    if code != 0:
        return plan_side._names_failure(code, text)
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        return [f'names: {NAMES_VERB} printed no result list: {text.strip()[:200]}']
    return [f'names: {item.get("db")}: {item["error"]}' for item in data if item.get('error')]


def _reverse_names(undo: Undo, db: Path) -> list[str]:
    """M-7: the verb with the prefixes swapped on this one project (rows written since migrate kept); any failure =
    stop naming the db and its saved copy."""
    parts = tuple(os.path.normcase(part) for part in db.parts[-len(SESSIONS_DB_PARTS):])
    if parts == tuple(os.path.normcase(part) for part in SESSIONS_DB_PARTS):
        args = [str(undo.checkout.joinpath(*SESSIONS_SCRIPT)), NAMES_VERB, '--from-prefix', NEW_SESSION_PREFIX,
                '--to-prefix', OLD_SESSION_PREFIX, '--apply', '--json', '--project',
                str(db.parents[len(SESSIONS_DB_PARTS) - 1])]
        problems = _names_problems(*plan_side.RUN_SESSIONS(args, undo.env))
    else:
        problems = [f'{db}: not a project sessions database ({"/".join(SESSIONS_DB_PARTS)})']
    if not problems:
        return []
    entry = undo.saved.files.get(str(db))
    copy = undo.saved.folder / SAVED_DIR / entry.copy if entry is not None and entry.copy else 'none'
    return [*(f'copy_back: {line}' for line in problems),
            f'copy_back: {db} keeps the new names; its saved copy from before the migration: {copy} (put back by '
            'hand, the rows written since are lost)']


def _sweep_temps(path: Path) -> None:
    """The temp siblings _temp_beside leaves beside `path` after a hard kill (carry 4, M-6)."""
    if not path.parent.is_dir():
        return
    pattern = re.compile(re.escape(path.name) + TEMP_NAME, re.IGNORECASE)
    for temp in path.parent.iterdir():
        if pattern.fullmatch(temp.name) and temp.is_file() and not temp.is_symlink():
            temp.unlink()


def step_copy_back(undo: Undo) -> list[str]:
    """(2) saved files back (carry 1: the verb's databases skipped), the temps beside each (apply's writes, a killed
    copy_back; M-6), then each saved sessions.db by the verb. A verb-restored db's siblings: never migrate's, kept."""
    restored = verb_restored(undo.saved)
    copy_back(undo.saved, restored)
    for key in undo.saved.files:
        if not any(_under(Path(key), item) for item in restored):
            _sweep_temps(Path(key))
    if not Record(undo.stamp_dir).done(NAMES_REACHED):
        return []
    return [line for db in restored if db.is_file() for line in _reverse_names(undo, db)]


def step_created(undo: Undo) -> list[str]:
    """(3) created.json paths present deleted, last made first, with their temp siblings (carry 4); never a
    verb-restored path or a folder holding one (carry 3), never one holding bulk at its new place."""
    kept = verb_restored(undo.saved)
    lines = []
    for path in reversed(CreatedList(undo.stamp_dir).paths()):
        if any(_under(item, path) or _under(path, item) for item in kept):
            continue
        bulk = _bulk_at_new(undo.stamp_dir, path)
        if bulk:
            lines += [f'created: {path} kept: bulk {new} still there' for new in bulk]
            continue
        _sweep_temps(path)
        if _exists(path):
            _delete(path)
    return lines


def step_orphan_mark(undo: Undo) -> list[str]:
    """(4) `.orphaned_at` under each config folder's old marketplace cache."""
    for claude in _claude_dirs(undo.env, undo.saved):
        cache = claude / 'plugins' / 'cache' / OLD_MARKETPLACE
        if cache.is_dir() and not cache.is_symlink():
            for mark in sorted(cache.rglob(ORPHAN_MARK)):
                if mark.is_file() and not mark.is_symlink():
                    mark.unlink()
    return []


def step_new_dirs(undo: Undo) -> list[str]:
    """(5) each new state folder removed whole; per folder refused while bulk sits at its new place under it (C-1) or
    its old folder is missing (C-3). A held folder (a pre-existing tests/) is no new_dirs entry: kept."""
    kept = verb_restored(undo.saved)
    lines = []
    for folder in NewDirs(undo.stamp_dir).paths():
        if not _exists(folder) or any(_under(item, folder) for item in kept):
            continue
        bulk = _bulk_at_new(undo.stamp_dir, folder)
        old = folder.parent / OLD_STATE
        if bulk:
            lines += [f'new_dirs: {folder} kept: bulk {new} is still there' for new in bulk]
        elif not old.is_dir():
            lines.append(f'new_dirs: {folder} kept: its old state folder {old} is missing')
        else:
            _delete(folder)
    return lines


ROLLBACK_ACTS: dict[str, Callable[[Undo], list[str]]] = {
    'bulk': step_bulk, 'copy_back': step_copy_back, 'created': step_created, 'orphan_mark': step_orphan_mark,
    'new_dirs': step_new_dirs}


# --- the last step (M6: printed; F runs it) ---

def _editor_holds_new(env: Mapping[str, str]) -> bool:
    for command in EDITOR_COMMANDS:
        try:
            code, text = RUN_EDITOR([command, '--list-extensions'], env)
        except Exception:  # a probe failing never fails a finished rollback
            continue
        if code == 0 and NEW_EXTENSION.casefold() in {line.strip().casefold() for line in text.splitlines()}:
            return True
    return False


def last_step_lines(env: Mapping[str, str]) -> list[str]:
    record = next((data for parent in (config_dir(env), plan_side.gemini_root(env))
                   if (data := _json(parent / OLD_STATE / INSTALLED_FILE))), {})
    checkout = Path(str(record.get(OLD_RECORD_KEY) or 'OLD_CHECKOUT'))
    installer = checkout / OLD_INSTALLER
    machine = record.get('machine') or 'MACHINE'
    harnesses = plan_side.recorded_harnesses(env)
    lines = ['last step: the old install from its checkout at the recorded commit',
             f'  git -C "{checkout}" checkout {record.get("commit") or "RECORDED_COMMIT"}']
    if config.CLAUDE in harnesses:  # M-4: an Antigravity-only machine never had the Claude install
        flag = f' --remove-extension {NEW_EXTENSION}' if _editor_holds_new(env) else ''
        # the plan line carries no flag: the old installer refuses --remove-extension without --apply (T14); without
        # it NEW never shows as a remove item, only as `extra`
        lines += [f'  python "{installer}" install --machine {machine}   (its plan may list only: install (or update) '
                  f'{OLD_EXTENSION}; extra, reminder and policy lines aside; any other item: stop, report)',
                  f'  python "{installer}" install --machine {machine} --apply{flag}']
    for harness in harnesses:
        if harness != config.CLAUDE:
            lines += [f'  python "{installer}" install --harness {harness}   (its plan must list no item, else stop '
                      'and report)', f'  python "{installer}" install --harness {harness} --apply']
    return lines


# --- the verb ---

def _stamp_dir(env: Mapping[str, str], stamp: str | None) -> tuple[Path | None, str | None]:
    """The named stamp's folder, else the last used one (M-8; stamps are free text): the latest time name
    (STAMP_FORMAT), else the newest record.json (saved.json, rollback.json for a folder without one); None = none."""
    folder = config_dir(env) / MIGRATION_DIR
    if stamp:
        if not STAMP_TEXT.fullmatch(stamp) or stamp.endswith('.') or DEVICE_NAMES.fullmatch(stamp):
            return None, f'stamp {stamp!r}: not a migration folder name'
        return folder / stamp, None
    names = (RECORD_FILE, SAVED_FILE, ROLLBACK_FILE)
    used = [each for each in stamp_folders(folder) if any((each / name).is_file() for name in names)]
    timed = [(when, each) for each in used if (when := _stamp_time(each.name)) is not None]
    if timed:
        return max(timed)[1], None
    if not used:
        return None, None
    return max(used, key=lambda each: next((each / name).stat().st_mtime_ns for name in names
                                           if (each / name).is_file())), None


def _stamp_time(name: str) -> datetime | None:
    """The time a STAMP_FORMAT name stands for; None for any other name (round trip: strptime takes short fields)."""
    try:
        when = datetime.strptime(name, STAMP_FORMAT)
    except ValueError:
        return None
    return when if when.strftime(STAMP_FORMAT) == name else None


def _states(env: Mapping[str, str], stamp_dir: Path | None) -> list[StateFolder]:
    olds = Record(stamp_dir).old_dirs if stamp_dir is not None else []
    found = {plan_side._key(old): StateFolder('', old, old.parent / NEW_STATE) for old in olds}
    for state in plan_side.state_folders(env):
        found.setdefault(plan_side._key(state.old), state)
    return list(found.values())


def _outside(stamp_dir: Path, rehearse: Path) -> list[str]:
    """A rehearsal: every path the rollback writes under DIR (a stamp folder copied from elsewhere names others)."""
    saved = read_saved(stamp_dir)
    paths = [stamp_dir, *(Path(key) for key in (saved.files if saved else {})), *CreatedList(stamp_dir).paths(),
             *NewDirs(stamp_dir).paths(), *Record(stamp_dir).old_dirs,
             *(path for move in BulkList(stamp_dir).moves() for path in move)]
    folder = rehearse.resolve()
    return [f'rehearsal: {path} (written by rollback) is not under {folder}' for path in plan_side._dedupe(paths)
            if not plan_side._under(path, folder)]


def _run(undo: Undo, record: RollbackRecord, now, say: Callable[[str], None]) -> int:
    step = 'start'
    try:
        record.start(now)
        step = 'markers'
        clear_markers(undo)
        _crash(MARKERS_POINT, 'after')
        for step in ROLLBACK_STEPS:
            _crash(f'rollback:{step}', 'before')
            lines = ROLLBACK_ACTS[step](undo)
            if lines:
                for line in lines:
                    say(line)
                say(STOPPED.format(step=step, stamp=undo.stamp_dir.name))
                return 2
            _crash(f'rollback:{step}', 'after')
        step = 'finish'
        (undo.stamp_dir / PENDING_FILE).unlink(missing_ok=True)  # no install pending any more
        record.finish(now)
    except Exception as error:  # top-level handler (W4-I3): open rollback = 2, a rerun resumes
        say(f'{step}: {type(error).__name__}: {error}')
        say(STOPPED.format(step=step, stamp=undo.stamp_dir.name))
        return 2 if record.started() else 1
    say(f'rolled back: {undo.stamp_dir}')
    for line in last_step_lines(undo.env):
        say(line)
    return 0


def migrate_rollback(env: Mapping[str, str], checkout: Path, stamp: str | None, check_only: bool, accept_loss: bool,
                     confirm: Callable[[str], str], rehearse: Path | None = None, now=None) -> int:
    """S M6. Under check_only stdout = [REHEARSAL_LINE], `LISTED n`, n path lines; all else stderr (I-9)."""
    info = sys.stderr if check_only else sys.stdout

    def say(line: str) -> None:
        print(line, file=info)

    def refused(lines: list[str], stamp_dir: Path | None) -> int:
        say('Refused, nothing changed:')
        for line in lines:
            say(f'  - {line}')
        return 2 if stamp_dir is not None and RollbackRecord(stamp_dir).open() else 1

    def nothing(line: str) -> int:
        say(line)
        if check_only:
            print(format_listed([]))  # every --check exit 0 prints LISTED (W4-I2)
        return 0

    stamp_dir, problem = _stamp_dir(env, stamp)
    if problem:
        return refused([problem], None)
    if rehearse is not None:
        print(REHEARSAL_LINE.format(dir=rehearse.resolve()))
    if not stamp and stamp_dir is not None:
        say(DEFAULT_STAMP.format(stamp=stamp_dir.name))
    if rehearse is not None:
        lines = plan_side.rehearse_refusals(env, checkout, plan_side.record_roots(env), rehearse,
                                            plan_side.real_roots())
        if not lines and stamp_dir is not None:
            lines = _outside(stamp_dir, rehearse)
        if lines:
            return refused(lines, stamp_dir)
    lines = plan_side.quiet_refusals(env, _states(env, stamp_dir), rehearse)  # M1
    if lines:
        return refused(lines, stamp_dir)
    if stamp_dir is not None and RollbackRecord(stamp_dir).finished():
        code = nothing(ROLLED_BACK)
        if not check_only:  # M-3: a kill after finish() or a lost terminal: the last step's only copy is here
            for line in last_step_lines(env):
                say(line)
        return code
    if stamp_dir is None or not any((stamp_dir / name).is_file() for name in (RECORD_FILE, SAVED_FILE)):
        return nothing(NOTHING_TO_UNDO)
    lines = rollback_refusals(stamp_dir, env)
    if lines:
        return refused(lines, stamp_dir)
    saved = read_saved(stamp_dir) or SavedSet(stamp_dir, {})
    record = RollbackRecord(stamp_dir)
    if check_only or not record.open():  # an open rollback skips the listing (S M6)
        listed = listing(saved, CreatedList(stamp_dir), NewDirs(stamp_dir).paths(), read_end(stamp_dir),
                         verb_restored(saved))
        if check_only:
            print(format_listed(listed))
            return 0
        if listed and not accept_loss:
            if not STDIN_IS_TTY():
                return refused([f'{len(listed)} file(s) would be lost and no terminal can take a typed {YES_WORD}: '
                                'see them with --check, go on with --accept-loss'], stamp_dir)
            prompt = '\n'.join([f'Rollback loses these {len(listed)} file(s), changed since the migration ended:',
                                *(f'  - {path}' for path in listed), f'Type {YES_WORD} to go on: '])
            if confirm(prompt).strip() != YES_WORD:
                say('declined: nothing changed')
                return 1
    return _run(Undo(env, checkout, stamp_dir, saved), record, now, say)
