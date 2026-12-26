"""The install after migrate (spec M9 (b), M5, R5). While migrate's install is pending for a harness (its stamp
folder's PENDING_FILE lists it), that harness's `install --apply`: `migrate --verify` for it first, each problem a cause
of Check: FAIL (M5); on Check: pass, end.json takes the paths this install wrote (update_end: every other entry kept,
so a foreign write stays listed) and the commit its record holds (M-8), then that harness's flag clears. A stopped or
failed install changes neither: the next install tries again. Every passed install then runs `migrate --clean` (R5:
install calls it on every run, so every machine ends the window without a job). Roots from `env` and the install's
context only."""
from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from sinterlib import config, main_tool, migrate_view
from sinterlib import apply as applying
from sinterlib import plan as planning
from sinterlib import status as statusing
from sinterlib.migrate import PENDING_FILE
from sinterlib.migrate_end import migrate_clean
from sinterlib.migrate_plan import ROLLBACK_FILE
from sinterlib.migrate_store import END_FILE, read_end, stamp_folders, update_end, write_atomic
from sinterlib.old_names import MIGRATION_DIR

VERIFY_CAUSE = 'Migrate verify: {line}'  # M5: a problem after the migration's install = a cause of Check: FAIL
TAKEN_LINE = 'Migration {stamp}: its end state takes this install\'s writes; the {harness} install is no longer pending.'
END_FAILED = ('Migration {stamp}: could not finish taking this install\'s writes into its end state ({error}); the '
              '{harness} install stays pending: run the same install again.')
END_MISSING = ('Migration {stamp}: its end state ({end}) is missing or unreadable, so no install can take its writes '
               '({error}); the {harness} install stays pending: run `migrate --rollback {stamp}`, then start over.')
CLEAN_ERROR = 'migrate --clean stopped: {error}; the next install tries again.'


def _harnesses(stamp_dir: Path) -> list[str]:
    try:
        data = json.loads((stamp_dir / PENDING_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    listed = data.get('harnesses') if isinstance(data, dict) else None
    return [each for each in listed if isinstance(each, str)] if isinstance(listed, list) else []


def pending_stamp(claude: Path, harness: str) -> Path | None:
    """The newest stamp folder under migrate's own root `claude` whose PENDING_FILE lists `harness` and whose rollback
    never started (a finished rollback removes the file too)."""
    for stamp_dir in reversed(stamp_folders(claude / MIGRATION_DIR)):
        if not (stamp_dir / ROLLBACK_FILE).exists() and harness in _harnesses(stamp_dir):
            return stamp_dir
    return None


def install_pending(claude: Path, harness: str) -> bool:
    """One flag per harness (I-5): migrate set it at its end; that harness's passed install clears it."""
    return pending_stamp(claude, harness) is not None


def clear_pending(stamp_dir: Path, harness: str) -> None:
    left = [each for each in _harnesses(stamp_dir) if each != harness]
    write_atomic(stamp_dir / PENDING_FILE,
                 (json.dumps({'harnesses': left}, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))


def _pruned(backups: Path, keys: Iterable[str]) -> list[Path]:
    """Each backup folder end.json lists files under that is gone now: install's prune (apply.BACKUPS_KEPT) removes
    whole folders there."""
    root = os.path.normcase(os.path.abspath(backups)).rstrip(os.sep) + os.sep
    found = {}
    for key in keys:
        norm = os.path.normcase(os.path.abspath(key))
        if norm.startswith(root):
            folder = backups / Path(key).parts[len(backups.parts)]
            if not folder.exists():
                found.setdefault(os.path.normcase(str(folder)), folder)
    return list(found.values())


def written(ctx, made: Path | None, end_keys: Iterable[str]) -> list[Path]:
    """The paths this install wrote (M9 (b)): each item of its manifest (a file under the write root, settings.json
    for a setting, the machine list under the data parent), its record, the main tool's file, the backup
    folder it made (files under it), and each backup folder its prune removed."""
    paths = [planning.record_path(ctx.data)]
    if (main_file := paths[0].with_name(main_tool.MAIN_FILE)).is_file():
        paths.append(main_file)
    manifest = applying.read_manifest(made) if made is not None else None
    items = manifest.get('items') if isinstance(manifest, dict) else None
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str):
            continue
        if item.get('kind') == 'setting':
            paths.append(ctx.claude / 'settings.json')
        elif item.get('kind') == 'machine_list':
            paths.append(ctx.data / item['id'])
        else:
            paths.append(ctx.claude / item['id'])
    if made is not None:
        paths += [made, *_pruned(made.parent, end_keys)]
    return list(dict.fromkeys(paths))


def _record_commit(data: Path) -> str | None:
    try:
        record = json.loads(planning.record_path(data).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    commit = record.get('commit') if isinstance(record, dict) else None
    return str(commit) if commit else None


def _take_end(stamp_dir: Path, ctx, made: Path | None, now) -> None:
    """end.json first, then the flag: stopped between them, the next install takes the same writes again."""
    end = read_end(stamp_dir)
    update_end(stamp_dir, written(ctx, made, end.hashes if end is not None else []), now, _record_commit(ctx.data))
    clear_pending(stamp_dir, ctx.harness)


def _clean(env: Mapping[str, str], now) -> list[str]:
    try:
        return migrate_clean(env, now)
    except OSError as error:
        return [CLEAN_ERROR.format(error=f'{type(error).__name__}: {error}')]


def check_lines(env: Mapping[str, str], ctx, python_ok: bool, made: Path | None, more: list, now) -> list[str]:
    """install --apply's Check lines (status.check_lines, LAST line Check: pass or FAIL) with migrate's part: while
    this harness's install is pending, migrate --verify's problems join the causes; on pass, the end state and the
    flag (one line), then migrate --clean's lines, all before the Check line. A harness migrate never sweeps (Codex):
    the Check lines alone."""
    if not config.traits(ctx.harness).swept:
        return statusing.check_lines(ctx, python_ok, made, more)
    stamp_dir = pending_stamp(config.config_dir(env), ctx.harness)
    if stamp_dir is not None:
        more = [*more, *(VERIFY_CAUSE.format(line=line)
                         for line in migrate_view.verify_after_install(env, harnesses=[ctx.harness]))]
    checked = statusing.check_lines(ctx, python_ok, made, more)
    if checked[-1] != statusing.CHECK_PASS:
        return checked
    lines = []
    if stamp_dir is not None:
        try:
            _take_end(stamp_dir, ctx, made, now)
        except (OSError, ValueError) as error:  # T13c-m1: end.json gone -> another install fails the same way
            text = END_MISSING if read_end(stamp_dir) is None else END_FAILED
            failed = text.format(stamp=stamp_dir.name, harness=ctx.harness, end=stamp_dir / END_FILE,
                                 error=f'{type(error).__name__}: {error}')
            return [*checked[:-1], failed, statusing.CHECK_FAIL]
        lines.append(TAKEN_LINE.format(stamp=stamp_dir.name, harness=ctx.harness))
    return [*checked[:-1], *lines, *_clean(env, now), checked[-1]]
