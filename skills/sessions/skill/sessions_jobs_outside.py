"""`jobs --all` and `catch-up` for a chat of another tool: what it reads of the project's jobs. Held back is not shown, never
a lock: that chat can open the database itself. Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from sessions_base import DATABASE, Refusal
from sessions_directory import Caller, find_caller
from sessions_external import _one_line, private_check
from sessions_role_outside import each_text, is_outside

NOT_SHOWN = 'not shown: a private name'
JOINED = re.compile(r'[-_/.]+')  # what a slug, a path or a branch puts between a name's words
GIT_IDS = frozenset({'sha'})  # hex digits from git: a short name found in them is chance


@dataclasses.dataclass(frozen=True)
class OutsideReader:
    caller: Caller  # in the project's main tree and nobody's chat: no job, note or triage is its own
    holds_name: Callable[[str], bool]

    def is_private(self, value: str) -> bool:
        return self.holds_name(value) or self.holds_name(JOINED.sub(' ', value))

    def text(self, value: str) -> str:
        return NOT_SHOWN if self.is_private(value) else _one_line(value)

    def evidence(self, found: Mapping[str, Any]) -> dict[str, Any]:
        """`found` with every text checked, a field added later too."""
        return each_text(found, self.text, GIT_IDS)  # type: ignore[return-value]

    def job_line(self, number: int, line: str) -> str:
        """A line of `jobs`, held back whole behind its number: a name may stand in any of its tags."""
        lead = f'j{number}  '
        rest = line.removeprefix(lead)
        return lead + (NOT_SHOWN if self.is_private(rest) else '  '.join(map(_one_line, rest.split('  '))))


def outside_reader(root: Path, env: Mapping[str, str]) -> OutsideReader | None:
    """None: a Claude chat or the user's own terminal. Else the caller's project by its main tree, as `role show` finds
    it: a worktree has no database and no names list of its own. Refusal: no project set up there, or a names list that
    is there and cannot be read."""
    if not is_outside(env):
        return None
    from sessions_msg_store import msg_root  # call time, both: they load most of the skill
    from sessions_setup_agents import is_set_up, setup_first
    found = find_caller(root, env, need_records=False)
    project = msg_root(found.root)
    try:
        is_ready = (project / DATABASE).is_file() and is_set_up(project)
    except OSError:
        is_ready = False
    if not is_ready:
        raise Refusal(setup_first(root, project))
    return OutsideReader(dataclasses.replace(found, root=project, own=None, session_id=''),
                         private_check(*{project, found.root}))
