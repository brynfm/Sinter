"""check's work-style lines (j223) and split-board lines (j226, work styles 4): read files only, never write."""
from __future__ import annotations

import os
from pathlib import Path

from sessions_base import AGREEMENT, _home, _real
from sessions_agreement import agreement_style, PER_PROJECT, style_problem, WORKSPACE
from sessions_setup import _repositories
from sessions_spaces import find_repositories, inner_repositories


def style_checks(project: Path, text: str) -> list[tuple[bool, str]]:
    """check's lines for the agreement's work style: advisory, never a failure, but an unknown `Style:` value fails."""
    style = agreement_style(text)
    count = inner_repositories(project)
    tail = ''
    if style == PER_PROJECT and count >= 2:
        tail = (f'; this folder holds {count} repositories: if they are one workspace, setup --refresh --style '
                'workspace makes it one board')
    elif style == WORKSPACE and count < 2:
        tail = f'; only {_repositories(count)} under it'
    results = [(True, f'style: {style}{tail}')]
    problem = style_problem(text)
    if problem:
        results.append((False, f'{problem} (setup --refresh --style workspace or per-project sets it)'))
    return results


def split_board_checks(project: Path, text: str, stop: Path | None = None) -> list[tuple[bool, str]]:
    """check's lines for jobs split across two boards: from a workspace, each repository under it keeping its own
    agreement; from any board, the nearest workspace above it whose repositories include it. The walk up stops below
    `stop` (default the home folder, as project_root's does) or at the filesystem root."""
    results: list[tuple[bool, str]] = []
    if agreement_style(text) == WORKSPACE:
        here = _real(project)
        for repository in find_repositories(project)[0]:
            if _real(repository) != here and (repository / AGREEMENT).is_file():
                inner = Path(os.path.relpath(repository, project)).as_posix()
                results.append((False, f'{inner} keeps its own sessions agreement: sessions started there get a '
                                       f'separate board. Open sessions in {project.as_posix()} instead; once its jobs '
                                       f'are moved or closed, remove {inner}/{AGREEMENT.as_posix()}.'))
    parent = _workspace_above(project, _home() if stop is None else stop)
    if parent is not None:
        results.append((False, f'this session\'s board is {project.as_posix()}, inside the workspace '
                               f'{parent.as_posix()}: open the session in {parent.as_posix()} to share its board.'))
    return results


def unset_checks(project: Path, stop: Path | None = None) -> list[tuple[bool, str]]:
    """check's lines for a project not set up: inside a board of any style (old workspaces have no Style line,
    j229), the folder to open first and no setup advice (setup there would split the board, j226 review I1); else
    the setup advice."""
    parent = board_above(project, stop)
    if parent is None:
        return [(True, f'project {project.as_posix()} is not set up (/sessions setup)')]
    kind = 'workspace' if _style_at(parent) == WORKSPACE else 'board'
    return [(False, f'this session is in {project.as_posix()}, a repository inside the {kind} {parent.as_posix()}: '
                    f'open the session in {parent.as_posix()} to share its board.'),
            (True, f'project {project.as_posix()} is not set up')]


def board_above(project: Path, stop: Path | None = None) -> Path | None:
    """The nearest folder above `project`, below `stop` (default the home folder), holding an agreement of any style
    whose repositories include `project`; None when there is none (setup's refusal and unset_checks, j229)."""
    return _board_above(project, _home() if stop is None else stop, workspace_only=False)


def _style_at(folder: Path) -> str | None:
    try:
        return agreement_style((folder / AGREEMENT).read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError):
        return None


def _workspace_above(project: Path, stop: Path | None) -> Path | None:
    """The nearest folder above `project`, below `stop`, holding a workspace agreement whose repositories include
    `project`; None when there is none."""
    return _board_above(project, stop, workspace_only=True)


def _board_above(project: Path, stop: Path | None, workspace_only: bool) -> Path | None:
    """The walk under board_above and _workspace_above. No home folder known (`stop` None): it runs to the
    filesystem root, reading agreements only, as project_root's does."""
    stops = {_real(stop)} if stop is not None else set()
    here = _real(project)
    for parent in Path(os.path.abspath(project)).parents:
        if _real(parent) in stops:
            return None
        try:
            text = (parent / AGREEMENT).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):  # none there, or unreadable: not a workspace this check can name
            continue
        if workspace_only and agreement_style(text) != WORKSPACE:
            continue
        if any(_real(found) == here for found in find_repositories(parent)[0]):
            return parent
    return None
