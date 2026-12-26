"""`setup --state-dir PATH`: a project's sessions state in a writable folder inside it, `.claude/session-roles` a
symbolic link there (CIDE #6: the Linux Bash sandbox mounts every .claude read-only; the kernel follows the link out
of that mount). Every reader keeps its path. Spec: docs/2026-10-19-sessions-state-outside-claude-design.md.
"""
from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path

import sessions_store as store
from sessions_base import DANGLING, FILES_DIR, Refusal, State, WriteFailed, _real, process_state, record_state
from sessions_command_words import printed_word
from sessions_directory import Caller

TEMPORARY_SUFFIX = '.new'  # the link is made beside the folder first: one rename puts it in place (spec step 6)
LINK_EXCLUDE = '/.claude/session-roles'  # no trailing slash: EXCLUDES' directory-only entry never matches a link


@dataclasses.dataclass(frozen=True)
class StateDirPlan:
    top: Path
    roles: Path  # top / FILES_DIR
    target: Path  # real, absolute
    link_text: str  # relative: survives the project folder moving
    action: str  # already | move | make | repair
    make_parent: bool
    existing_ancestor: Path  # the target's nearest folder that existed at plan time

    @property
    def relative(self) -> str:
        return self.target.relative_to(os.path.realpath(self.top)).as_posix()


def _platform() -> str:
    return sys.platform


def _device(path: Path) -> int:
    return os.stat(path).st_dev


def _writable(folder: Path) -> bool:
    return os.access(folder, os.W_OK | os.X_OK)


def refuse_windows() -> None:
    if _platform() == 'win32':
        raise Refusal('setup --state-dir is for Linux and macOS, where a Bash sandbox can mount .claude read-only; '
                      'Windows needs none.')


def plan_state_dir(root: Path, caller: Caller, top: Path, state_dir: str) -> StateDirPlan:
    """Spec steps 1-5: what the move would do, or a Refusal. Writes nothing."""
    refuse_windows()
    real_top = Path(os.path.realpath(top))
    target = Path(os.path.realpath(top / state_dir))
    if real_top not in target.parents or '.claude' in target.relative_to(real_top).parts:
        raise Refusal(f'--state-dir {state_dir}: name a folder inside the project ({top.as_posix()}) and outside its '
                      '.claude folder.')
    roles = top / FILES_DIR
    if real_top not in Path(os.path.realpath(roles.parent)).parents:
        raise Refusal(f'{roles.parent.as_posix()} is a link to a folder outside this project: its state is not moved.')
    plan = StateDirPlan(top, roles, target, os.path.relpath(target, os.path.realpath(roles.parent)),
                        _action(roles, target, target.relative_to(real_top).as_posix()), not target.parent.exists(),
                        _nearest(target.parent))
    if plan.action == 'already':
        return plan
    _refuse_running(root, caller, top)
    _refuse_disk(plan)
    return plan


def _temporary(roles: Path) -> Path:
    return roles.with_name(roles.name + TEMPORARY_SUFFIX)


def _refuse_leftover(roles: Path) -> None:
    """A link left at the temporary name by a run that died is ours to replace; anything else is not."""
    temporary = _temporary(roles)
    if os.path.lexists(temporary) and not os.path.islink(temporary):
        raise Refusal(f'{temporary.as_posix()} exists and is not a link: move it aside by hand, then run this again.')


def _action(roles: Path, target: Path, relative: str) -> str:
    _refuse_leftover(roles)
    if os.path.islink(roles):
        pointed = os.readlink(roles)
        if not os.path.exists(roles):
            raise Refusal(DANGLING.format(target=pointed))
        if _real(roles) == _real(target):
            return 'already'
        raise Refusal(f'.claude/session-roles links to {pointed} already. Moving it again is by hand: close the '
                      f'sessions here, move that folder to {relative}, and point the link there.')
    if os.path.lexists(roles) and not roles.is_dir():
        raise Refusal('.claude/session-roles is a file, not a folder: move it aside by hand, then run this again.')
    if os.path.lexists(target) and not target.is_dir():
        raise Refusal(f'{relative} is a file: name a new or empty folder.')
    full = target.is_dir() and any(target.iterdir())
    if roles.is_dir():
        if full:
            raise Refusal(f'{relative} is not empty, and .claude/session-roles holds this project\'s state: name a '
                          'new or empty folder.')
        return 'move'
    if full:
        if (target / store.DB_NAME).is_file():
            return 'repair'
        raise Refusal(f'{relative} is not empty and holds no {store.DB_NAME}: name a new or empty folder. If it is '
                      'an interrupted move, move it back to .claude/session-roles and run this again.')
    return 'make'


def _refuse_running(root: Path, caller: Caller, top: Path) -> None:
    """A session here still writes the state (its hooks and mod too): the move waits until every one is closed."""
    if not caller.records_read or caller.unreadable:
        raise Refusal(f"Cannot read Claude Code's session records from here ({(root / 'sessions').as_posix()}): set "
                      'CLAUDE_CONFIG_DIR as Claude Code has it, and run again.')
    project = _real(top)
    running = [record.address or f'pid {record.pid}' for record in caller.records
               if record.cwd and _inside(_real(Path(record.cwd)), project)
               and record_state(record, process_state) in (State.RUNNING, State.UNVERIFIED)]
    if running:
        raise Refusal(f'Sessions still run in this project ({", ".join(running)}): close every one, then run this '
                      'again from your own terminal. One whose process cannot be checked counts as running.')


def _inside(folder: str, project: str) -> bool:
    return folder == project or folder.startswith(project.rstrip(os.sep) + os.sep)


def _refuse_disk(plan: StateDirPlan) -> None:
    claude = plan.roles.parent
    if _device(_nearest(plan.target)) != _device(claude if claude.exists() else plan.top):
        raise Refusal(f'{plan.relative} is on another disk than the project: pick a folder on the same disk (the move '
                      'is one rename).')
    if not _writable(_nearest(plan.target.parent)):
        raise Refusal(_sudo(plan))


def _nearest(path: Path) -> Path:
    while not path.exists() and path.parent != path:
        path = path.parent
    return path


def _sudo(plan: StateDirPlan) -> str:
    return (f'{plan.target.parent.as_posix()} cannot be made or written by you. Run once, from your own terminal: '
            f'sudo install -d -o "$USER" {printed_word(plan.target.parent.as_posix(), "<that folder>")}, then this again.')


def state_dir_excludes(plan: StateDirPlan) -> tuple[str, str]:
    return LINK_EXCLUDE, f'/{plan.relative}/'


def make_state_dir(plan: StateDirPlan) -> None:
    """Spec steps 5-6: the link first, under a temporary name; then the state moved (or made); then one rename puts
    the link in place. Never deletes state: only a link of ours is ever removed."""
    _refuse_leftover(plan.roles)  # before anything is made: a refusal writes nothing
    temporary = _temporary(plan.roles)
    try:
        plan.target.parent.mkdir(parents=True, exist_ok=True)
    except PermissionError as error:
        raise Refusal(_sudo(plan)) from error
    plan.roles.parent.mkdir(parents=True, exist_ok=True)  # a first setup has no .claude yet
    if os.path.islink(temporary):
        os.unlink(temporary)  # left by a run that died
    try:
        os.symlink(plan.link_text, temporary, target_is_directory=True)
    except OSError as error:
        _unmake_parent(plan)
        raise Refusal(f'Could not make the link {temporary.as_posix()} ({error}): nothing changed.') from error
    try:
        if plan.action == 'move':
            os.rename(plan.roles, plan.target)
        elif plan.action == 'make':
            plan.target.mkdir(exist_ok=True)
    except OSError as error:
        os.unlink(temporary)
        _unmake_parent(plan)
        raise Refusal(f'Could not move .claude/session-roles to {plan.relative} ({error}): nothing changed.') from error
    try:
        os.rename(temporary, plan.roles)
    except OSError as error:
        os.unlink(temporary)
        raise WriteFailed(f'A hook made .claude/session-roles again while the state moved, or it cannot be replaced '
                          f'({error}): the state is in {plan.relative}, new files are in .claude/session-roles. '
                          f'Close the sessions here, move those files into {plan.relative}, remove '
                          '.claude/session-roles, and run this again: it finishes the move.') from None


def _unmake_parent(plan: StateDirPlan) -> None:
    """The folders this run made above the target, removed again (only empty ones, only below the nearest folder that
    existed when it planned): a refusal leaves the project as it was."""
    if not plan.make_parent:
        return
    folder = plan.target.parent
    while folder != plan.existing_ancestor and plan.existing_ancestor in folder.parents:
        try:
            os.rmdir(folder)
        except OSError:
            return
        folder = folder.parent


def describe_state_dir(plan: StateDirPlan, dry_run: bool, added: list[str] | None = None) -> list[str]:
    """The lines setup prints: the plan on a dry run, else what was done."""
    where, link = plan.relative, plan.link_text
    if plan.action == 'already':
        return [f'.claude/session-roles links to {where} already: nothing to do.']
    if dry_run:
        return [{'move': f"Would move this project's sessions state to {where} and link .claude/session-roles there "
                         f'({link}).',
                 'make': f'Would make {where} and link .claude/session-roles there ({link}).',
                 'repair': f'Would finish an interrupted move: link .claude/session-roles to {where} ({link}).'}
                [plan.action]]
    lines = [{'move': f"Moved this project's sessions state to {where}:",
              'make': f"Made {where} for this project's sessions state:",
              'repair': f'Finished an interrupted move to {where}:'}[plan.action],
             f'  .claude/session-roles links there ({link}): every reader keeps its path']
    if added:
        lines.append(f'  kept out of git: {", ".join(added)}')
    return lines
