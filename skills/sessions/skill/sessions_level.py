"""The usage level of this Claude config folder: the board's `level` data, the hint when the largest tracked plan fits
another level, `account`'s level lines, keep-level and register's line. Truth = the install's own record
(installed.json `level`). Reads no usage figure and changes no level. Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import json
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from sessions_accounts import (
    Account, accounts_path, antigravity_data_dir, load, load_for_write, PLAN_LABELS, Registry, REGISTRY_BUSY, _save)
from sessions_base import config_root, own_root, PLAN_SIZES
from sessions_coordination import file_lock
from sessions_raised import sinter_folder
from sessions_state import state_dir

LEVELS = ('economy', 'standard', 'full', 'extended')  # twin of sinterlib.levels.LEVELS (not importable once installed)
PLAN_LEVELS = {'pro': 'economy', 'max': 'standard', 'teams-standard': 'standard', 'ultra': 'full',
               'teams-premium': 'full'}
NOTICE_LEVELS = ('economy', 'standard')  # a second working session prints one line
ONE_FOLDER = 'Applies to every project on this machine.'
SEVERAL_FOLDERS = ("Applies to every project opened with this Claude folder; other accounts' folders follow at their "
                   'next install.')
ANTIGRAVITY = 'Applies to every project opened with Antigravity.'  # its install has a level of its own
HINT = 'Your largest tracked plan is {plan}: {level} fits it.'
NOTICE = ('Level {level}: {count} other session(s) working here. Each working session is the largest share of usage; '
          'allowed.')
NOTHING_TO_KEEP = 'No level hint to keep: the level fits the largest tracked plan, or no hint applies here.'
KEPT = 'Level {level} kept: its hint returns only when the level or your largest tracked plan changes.'


def installed_level(state: Path) -> str | None:
    """The level the install recorded in `state`; None: no record, unreadable, no level or one unknown here."""
    try:
        record = json.loads((state / 'installed.json').read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return None
    level = record.get('level') if isinstance(record, dict) else None
    return level if isinstance(level, str) and level in LEVELS else None


def is_extended(state: Path) -> bool:
    return installed_level(state) == LEVELS[-1]


def _folder_key(folder: Path) -> str:
    return os.path.normcase(os.path.realpath(folder))


def several_folders(home: Path, state: Path) -> bool:
    """Whether this machine has a config folder per account: `state`'s folder is neither ~/.claude nor Sinter's
    own root, or another holds an install. The accounts registry is machine-wide and does not say which folder an
    account uses."""
    single = {_folder_key(home / '.claude'), _folder_key(own_root(home) or home / '.claude')}
    return (_folder_key(state.parent) not in single
            or any(home.glob('.claude-*/sinter/installed.json')))


def _largest_plan(accounts: Sequence[Account]) -> str | None:
    """The largest plan tracked. An account idle for weeks counts, else the hint would come and go with use."""
    plans = [account.plan for account in Registry(tuple(accounts)).tracked if account.plan in PLAN_LEVELS]
    return max(plans, key=lambda plan: PLAN_SIZES[plan]) if plans else None


def suggested(accounts: Sequence[Account]) -> str | None:
    plan = _largest_plan(accounts)
    return None if plan is None else PLAN_LEVELS[plan]


def _misfit(name: str | None, fits: str | None) -> bool:
    """`extended` is a person's choice, never suggested: a plan that fits `full` fits it too."""
    return name is not None and fits is not None and fits != name and (name, fits) != ('extended', 'full')


def _state(env: Mapping[str, str]) -> Path:
    return antigravity_data_dir() or state_dir(config_root(env))


def _scope(several: bool) -> str:
    if antigravity_data_dir() is not None:
        return ANTIGRAVITY
    return SEVERAL_FOLDERS if several else ONE_FOLDER


def board_level(env: Mapping[str, str], registry: Registry) -> dict:
    """The board JSON's `level`. With several folders the registry cannot say whose plan counts here: no hint."""
    state = _state(env)
    several = several_folders(Path.home(), state)
    name = installed_level(state)
    plan = None if several else _largest_plan(registry.accounts)
    fits = None if plan is None else PLAN_LEVELS[plan]
    kept = registry.level_kept.get(_folder_key(state.parent)) == (name, fits)
    hint = HINT.format(plan=PLAN_LABELS[plan], level=fits) if plan and _misfit(name, fits) and not kept else None
    return {'name': name, 'number': None if name is None else LEVELS.index(name) + 1, 'names': list(LEVELS),
            'suggested': fits, 'hint': hint, 'scope': _scope(several)}


def _level_or_none(env: Mapping[str, str], registry: Registry) -> dict | None:
    try:
        return board_level(env, registry)
    except Exception:  # noqa: BLE001 - an indicator: the board and `account` stand without it
        return None


def _codex_level() -> str | None:
    """Codex's level, from Sinter's own record under Codex's home (sinterlib.harness.harness_dirs); nothing else there
    is opened: that folder holds Codex's login."""
    try:
        return installed_level(state_dir(Path.home() / '.codex'))
    except Exception:  # noqa: BLE001 - as _level_or_none
        return None


def add_levels(data: dict, env: Mapping[str, str], registry: Registry) -> None:
    """Put `level` on the board's data, its `accounts` and its Codex `otherTools`. An account's level is this folder's:
    None with several folders. Never raises."""
    level = _level_or_none(env, registry)
    data['level'] = level
    shared = level['name'] if level is not None and level['scope'] == ONE_FOLDER else None
    for entry in data['accounts']:
        entry['level'] = shared
    codex = [entry for entry in data['otherTools'] if entry['tool'] == 'codex']
    found = _codex_level() if codex else None
    for entry in codex:
        entry['level'] = found


def _change_command(clone: Path) -> str:
    """Pasted into any shell: quoted when the path needs it. Without a harness sinter.py changes Claude's level."""
    script = f'{clone.as_posix()}/sinter.py'
    if not re.fullmatch(r'[\w:/.~-]+', script):
        script = f'"{script}"'
    harness = '' if antigravity_data_dir() is None else ' --harness antigravity'
    return f'python {script} profile --tier <name> --apply{harness}'


def account_level_lines(env: Mapping[str, str], registry: Registry) -> list[str]:
    """`account`'s first lines: the level, whom it covers, the command that changes it, then the hint when any."""
    level = _level_or_none(env, registry)
    if level is None:
        return []
    name = 'not recorded' if level['name'] is None else f'{level["name"]} ({level["number"]} of {len(LEVELS)})'
    clone = sinter_folder(_state(env).parent)
    change = '' if clone is None else f' Change: {_change_command(clone)}'
    return [f'Level: {name}. {level["scope"]}{change}', *([level['hint']] if level['hint'] else [])]


def can_keep(env: Mapping[str, str], registry: Registry) -> bool:
    """Whether a hint applies here, kept already or not: a request applied twice says the same."""
    level = board_level(env, registry)
    return _misfit(level['name'], level['suggested'])


def keep_level(env: Mapping[str, str]) -> tuple[bool, str]:
    """Silence the hint for this folder's level and suggestion as the record and the registry hold them now. Whether it
    applied and one sentence; raises as sessions_accounts.apply_request does."""
    path = accounts_path(env)
    with file_lock(path.with_suffix('.lock'), REGISTRY_BUSY):
        registry = load_for_write(path)
        level = board_level(env, registry)
        if not _misfit(level['name'], level['suggested']):
            return False, NOTHING_TO_KEEP
        kept = {**registry.level_kept, _folder_key(_state(env).parent): (level['name'], level['suggested'])}
        _save(path, dataclasses.replace(registry, level_kept=kept))
    return True, KEPT.format(level=level['name'])


def working_notice(env: Mapping[str, str], others: int) -> str | None:
    """register's line at the smaller levels while `others` sessions work in this project. Says so, never refuses."""
    level = installed_level(_state(env)) if others else None
    return NOTICE.format(level=level, count=others) if level in NOTICE_LEVELS else None
