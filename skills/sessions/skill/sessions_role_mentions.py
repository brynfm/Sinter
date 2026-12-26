"""Which hand-kept lists still name the chat a role left, after the role's first release. Read only: the lines are for a
person or a chat to change by hand. Part of sessions.py, one module per area."""
from __future__ import annotations

from pathlib import Path

LINES_MAX = 12
STILL_NAMING = "Still naming {chat}, not {role} (change by hand; CLAUDE.md, rules and settings are the user's):"


def still_named(project: Path, chat: str, role: str) -> list[str]:
    """One finished line for each place that names `chat`; none when the role goes by the same name. Decision notes
    are left out: history nobody edits."""
    from sessions_agreement import project_spaces  # call time, both: parts above this one, and `lines` guards them too
    from sessions_merge_files import _notebook_prompt, scan_mentions
    if chat.casefold() == role.casefold():
        return []
    spaces = [f'Spaces, {space.name}: {chat}' for space in project_spaces(project).spaces
              if chat.casefold() in {member.casefold() for member in space.sessions}]
    return [*spaces, *_notebook_prompt(project, [chat]), *scan_mentions(project, [chat], with_decisions=False)]


def lines(project: Path, chat: str, role: str) -> list[str]:
    """still_named as printed, its head first."""
    try:
        found = still_named(project, chat, role)
    except Exception:  # the release is written by now: no file or folder that cannot be read makes it fail
        return []
    if not found:
        return []
    more = [f'and {len(found) - LINES_MAX} more'] if len(found) > LINES_MAX else []
    return [STILL_NAMING.format(chat=chat, role=role), *(f'  {line}' for line in [*found[:LINES_MAX], *more])]
