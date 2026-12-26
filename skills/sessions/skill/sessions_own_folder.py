"""The folders Sinter keeps below a project's session-roles are folders of its own, never links, and a project's own
files are written inside the project only (sessions_links)."""
from __future__ import annotations

import re
from pathlib import Path

from sessions_base import FILES_DIR, Refusal
from sessions_links import away_words, is_link as is_link, is_linked, leads_out, linked_folder

LINKED = '{path} is a link: Sinter uses only a folder of its own there. Remove the link, then again.'
UNSEEN = '{path} cannot be looked at, so nothing is written there: set its rights right, then again.'
LEADS_OUT = ('{path} is a link that leads out of the project, and Sinter changes only what lies in it. Put a real file or '
             'folder there with the contents copied into it, then again.')
REPLACED = ('{path} is a link, and this would put a file in its place. Put a real file there with the contents copied '
            'into it, then again.')
STAMPED_NAME = re.compile(r'\d{1,16}-[0-9a-f]{4}\.json')  # the mods' and the side bar's files: <ms>-<4 hex>.json


def refuse_linked(folder: Path) -> None:
    """Refusal where a folder below session-roles, down to `folder`, is a link, or session-roles leaves the project;
    elsewhere no look."""
    if (linked := linked_folder(folder)) is not None:
        raise Refusal(away_words(linked) or (LINKED if is_linked(linked) else UNSEEN).format(path=linked.as_posix()))


def outside_problem(project: Path, path: Path, replaced: bool = False) -> str | None:
    """Why the project's own file `path` is not written, None: it may be. `replaced`: the new text takes the place of
    `path` itself, so no link there at all: a private file's text would come along."""
    if (part := leads_out(project, path)) is not None:
        text = LEADS_OUT if is_linked(part) else UNSEEN
    elif replaced and is_linked(path):
        part, text = path, REPLACED
    else:
        return None
    return text.format(path=part.relative_to(project).as_posix())


def refuse_outside(project: Path, path: Path, replaced: bool = False) -> None:
    if (problem := outside_problem(project, path, replaced)) is not None:
        raise Refusal(problem)


def own_folder(project: Path, *names: str) -> Path:
    """session-roles/<names>, each part a folder of its own or not there yet; else Refusal."""
    folder = project.joinpath(FILES_DIR, *names)
    refuse_linked(folder)
    return folder
