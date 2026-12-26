"""Which folder outside a project its snapshot may go to: kept in this machine's own state. The project's database says
where it goes, and a project may bring that database along."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from sessions_base import config_root, Refusal
from sessions_coordination import file_lock
from sessions_files import write_atomic
from sessions_mode import share_key
from sessions_state import state_dir

RECORD_NAME = 'snapshot-folders.json'  # {share_key(project): where the folder leads}


def _record_path(env: Mapping[str, str]) -> Path:
    return state_dir(config_root(env)) / RECORD_NAME


def _record(path: Path) -> dict[str, object]:
    try:
        found = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Refusal(f'{path.as_posix()} cannot be read ({error}): fix or delete it, then again.') from error
    if not isinstance(found, dict):
        raise Refusal(f'{path.as_posix()} is damaged: fix or delete it, then again.')
    return found


def _is_inside(project: Path, folder: str) -> bool:
    return (project / folder).resolve().is_relative_to(project.resolve())


def _leads_to(project: Path, folder: str) -> str:
    """Not the folder as given: a link there may be pointed at another place later."""
    return str((project / folder).resolve())


def renamed(env: Mapping[str, str], old: Path, new: Path, apply: bool) -> bool:
    """The entry of a project whose folder got another name follows it. True: there was one."""
    held = _record(_record_path(env)).get(share_key(old))
    if isinstance(held, str) and apply:
        remember(env, new, held)
        remember(env, old, None)
    return isinstance(held, str)


def remember(env: Mapping[str, str], project: Path, folder: str | None) -> None:
    """The user's own choice of `folder`; None, or one in the project: no entry is needed."""
    path = _record_path(env)
    wanted = _leads_to(project, folder) if folder is not None and not _is_inside(project, folder) else None
    if wanted is None and not path.exists():
        return
    try:
        with file_lock(path.with_name(RECORD_NAME + '.lock'), f'{path.as_posix()} is busy: run again in a moment.'):
            before = _record(path)
            after = {key: value for key, value in before.items() if key != share_key(project)}
            if wanted is not None:
                after[share_key(project)] = wanted
            if after != before:
                write_atomic(path, json.dumps(after, indent=2, sort_keys=True) + '\n')
    except OSError as error:
        raise Refusal(f'{path.as_posix()} cannot be written ({error}): nothing was changed.') from error


def may_hold(env: Mapping[str, str], project: Path, folder: str) -> bool:
    return _is_inside(project, folder) or \
        _record(_record_path(env)).get(share_key(project)) == _leads_to(project, folder)
