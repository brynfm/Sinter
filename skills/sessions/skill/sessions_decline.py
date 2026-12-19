"""`decline <role>` / `decline --undo <role>` (j387 R11): record that the person declined a session role, on one
`Declined roles:` line in the agreement's project part, under the agreement lock. `ready` reads the line. Runs
without a session: the user's own shell may run it."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sessions_agreement import (
    declined_items, declined_role, project_body, _spaces_part, with_declined, without_declined)
from sessions_base import AGREEMENT, CORE_ROLES, NOT_SET_UP, Refusal, WriteFailed
from sessions_coordination import agreement_lock
from sessions_directory import find_caller
from sessions_files import write_atomic
from sessions_hosting import PLANNED_ROLES

ROLE = re.compile(r'\w+')  # one word: `ready` reads each entry's first word


def known_role(text: str, role: str) -> bool:
    """A core or planned role (j780: `platform` on any agreement), or a stack role the agreement names in its project
    part or spaces (R11): any whole word of their text, headings and the `Declined roles:` line left out (review 3b
    M1: `decline project` named nothing). Stack roles have no structured list in the agreement, so a word the text
    uses otherwise still passes."""
    if role in CORE_ROLES or role in PLANNED_ROLES:
        return True
    named = '\n'.join(line for line in (without_declined(project_body(text)) + '\n' + _spaces_part(text)).splitlines()
                      if not line.lstrip().startswith('#'))
    return re.search(rf'(?<![\w]){re.escape(role)}(?![\w])', named, re.IGNORECASE) is not None


def run_decline(root: Path, env: Mapping[str, str], now: datetime, role_text: str, undo: bool = False) -> int:
    """`decline`: add the role to the agreement's `Declined roles:` line with today's date; --undo takes it off."""
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    role = declined_role(role_text)
    path = caller.root / AGREEMENT
    with agreement_lock(caller.root):
        text = path.read_text(encoding='utf-8')
        if not ROLE.fullmatch(role) or not known_role(text, role):
            print(f"decline: '{role_text}' is not a core role ({', '.join(CORE_ROLES)}), a planned role "
                  f"({', '.join(PLANNED_ROLES)}) or a role the agreement's project part names.")
            return 2
        items = declined_items(text)
        held = [name for name, _ in items]
        if undo:
            if role not in held:
                print(f'{role} is not declined: nothing to undo.')
                return 0
            items = [item for item in items if item[0] != role]
        else:
            if role in held:
                print(f'{role} is already declined.')
                return 0
            items.append((role, now.astimezone().strftime('%Y-%m-%d')))
        try:
            write_atomic(path, with_declined(text, items))
        except OSError as error:
            raise WriteFailed(f'Could not write {path.as_posix()} ({error}). Nothing changed; try again in a '
                              'moment.') from error
    print(f'{"Took back" if undo else "Declined"} {role} in {path.as_posix()}; `ready` '
          + ('counts it missing again.' if undo else 'counts it declined. Undo: sessions.py decline --undo ' + role))
    return 0
