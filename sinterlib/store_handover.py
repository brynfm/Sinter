"""The data's moves inside the installs and the uninstall that cause them: Claude Code's install (arrival), its
uninstall (departure), Codex's own install (what is left over from either). Each stop names the command that finishes
it."""
from argparse import Namespace
from dataclasses import replace
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import codex_checks, codex_install, config, own_root, roots, store_move, tool_list
from sinterlib import plan as planning
from sinterlib import status as statusing
from sinterlib import uninstall as uninstalling
from sinterlib.config import CLAUDE, CODEX, Refusal, posix
from sinterlib.own_command import python_name, sinter_command
from sinterlib.store_move import FINISH, finish_command, unset

CODEX_NEXT = 'Codex is installed again after that, so that it works from {folder}.'
CODEX_NOW = 'Codex, installed again to work from {folder}:'
CODEX_STAYS = 'Codex works from Sinter in {folder} once this is done. The data in {here} stays there.'
CODEX_FIRST = ('Codex must be installed again in the same step, and that cannot be done yet: {cause} Nothing was '
               '{undone}.')
IF_STOPPED = ("If this stops part way, run this uninstall again. Once Claude Code's part is gone, this finishes it: "
              '{command}')
OUT_OF_CODEX = '{unfinished} To take Sinter out of Codex instead: {command}. Nothing was removed.'
CODEX_FAILED = "Codex's part is not done: {cause}"
HOOKS = ("Git hooks: where a project of yours has Sinter's private-names check or autonomous mode, its commits and "
         "pushes may be refused after this. If so, run this once in that project's folder: {command}")
FINISH_ARRIVAL, FINISH_DEPARTURE = '--harness claude', '--harness codex'
AS_RECORDED = Namespace(apply=True, discard=[], machine=None, machine_file=None, root=None, contribute=None, main=None,
                        sandbox=False, remove_extension=False, skip_editor_extensions=False)


def for_codex(env, now) -> tuple:
    """(the move Codex's install makes first or None, the environment it goes on with)."""
    moving = store_move.plan_departure(env, now, installing=True)
    if moving is not None:
        return moving, unset(env) if moving.named else env
    root, kind = roots.install_root(env)
    return (store_move.plan_arrival(env, now, root) if kind == CLAUDE else None), env


def _codex(sinter: Path, env, root: Path | None = None) -> tuple:
    """(context, record, list lines) of Codex's recorded install; `root`: as it will be once it works from there."""
    data = config.harness_dirs(env, CODEX)[1]
    record, listed = tool_list.settle(sinter, CODEX, planning.load_record(data), data, None, None)
    context = config.load(sinter, env, record.machine, record, harness=config.HarnessChoice(CODEX, True))
    context = replace(context, version=applying.sinter_version(sinter))
    if root is not None:
        kind = 'own' if root == config.home_dir(env) / roots.OWN else CLAUDE
        context = replace(context, kind=kind, values={**context.values, 'claude_config': posix(root)})
    return context, record, listed


def _refuse_codex(sinter: Path, env, root: Path, undone: str) -> None:
    """Codex's own refusals, before the first write of the move that ends in its install from `root`."""
    bare = unset(env)
    recorded = store_move.recorded_beside(bare, root)
    if recorded:  # any one: several would refuse, and `root` settles it
        bare = store_move.naming(env, recorded[0])
    try:
        context, record, _ = _codex(sinter, bare, root)
        codex_checks.refuse(context, record, env)
        items = codex_install.planned(context, record).items
        if context.kind == CLAUDE:  # the own root goes whole, an edited script with it
            items = [item for item in items if not item.id.startswith(f'{roots.OWN}/')]
        applying.check_blocked(context, items, [])
    except Refusal as refusal:
        cause = str(refusal).replace(store_move.NOTHING_WRITTEN, '')
        raise Refusal(CODEX_FIRST.format(cause=cause, undone=undone)) from None


def _codex_again(sinter: Path, env, now, root: Path) -> tuple[list[str], str]:
    """(its lines, why it is not done or '')."""
    try:
        context, record, listed = _codex(sinter, env)
        said, failed = codex_install.result(context, record, AS_RECORDED, env, now, listed=listed)
    except (Refusal, OSError, ValueError) as error:
        return [], CODEX_FAILED.format(cause=str(error).replace(store_move.NOTHING_WRITTEN, ''))
    said = [line for line in said if line not in (statusing.CHECK_PASS, statusing.CHECK_FAIL)]
    cause = CODEX_FAILED.format(cause='its check failed, as the lines above say.') if failed else ''
    return [CODEX_NOW.format(folder=posix(root)), *said], cause


def _codex_follows(env, moving) -> bool:
    """Codex's install runs again inside Claude Code's: after a move, or after one that stopped before it."""
    if not store_move.codex_recorded(env):
        return False
    home = config.home_dir(env)
    return moving is not None or (not (home / roots.OWN).exists() and own_root.works_there(home, CODEX))


def before_arrival(sinter: Path, env, now, asked: str | None):
    """The move Claude Code's install makes, None for none. Codex's refusals come here, before anything is written.
    `asked`: --main."""
    moving = store_move.plan_arrival(env, now)
    if _codex_follows(env, moving):
        _refuse_codex(sinter, env, config.config_dir(env), 'written')
    return replace(moving, main='') if moving is not None and asked else moving


def hook_line(script: str = f'"$HOME/{own_root.LAUNCHER}" sessions/privacy_hooks.py') -> str:
    """Hooks written before the launcher name a folder that a move takes away, and no list of projects exists."""
    return HOOKS.format(command=f'{python_name()} {script} renew')


def _arrival_hook_line(env, moving) -> str:
    """With no tool that follows there is no launcher: Claude Code's install writes none."""
    if _codex_follows(env, moving):
        return hook_line()
    return hook_line(f'"{posix(config.config_dir(env))}/skills/sessions/privacy_hooks.py"')


def launcher_goes(env) -> list[str]:
    """hook_line where Codex's uninstall takes the launcher and Claude Code's Sinter stays: hooks written while Sinter
    was in `~/.sinter` find neither then. Asked before the uninstall; what it refuses is its own to say."""
    home = config.home_dir(env)
    try:
        root, kind = roots.install_root(env)
        goes = (home / own_root.LAUNCHER).is_file() and own_root.LAUNCHER in own_root.plan_release(home, CODEX).files
    except Refusal:
        return []
    return [hook_line(f'"{posix(root)}/skills/sessions/privacy_hooks.py"')] if goes and kind == CLAUDE else []


def _left(env) -> list[str]:
    """store_move.left_lines once Claude Code's install into this folder is done."""
    here, main = config.config_dir(env), config.config_dir(unset(env))
    if not store_move.codex_recorded(env):
        return []
    is_root = roots._same(here, main) or not store_move.recorded_beside(env, here)
    root = here if is_root else store_move.works_from(unset(env))
    return store_move.left_lines(env, root) if root is not None else []


def arrival_plan(env, moving, flags: str, plan: list[str]) -> list[str]:
    out = store_move.lines(moving, False) if moving is not None else []
    if _codex_follows(env, moving):
        out.append(CODEX_NEXT.format(folder=posix(config.config_dir(env))))
    if out:
        out.append(_arrival_hook_line(env, moving))
        out += codex_install.move_command(flags) if planning.NOTHING in plan else []
    return out + _left(env)


def arrive(sinter: Path, env, moving, now) -> tuple[list[str], list[str]]:
    """(lines, causes of a failed check), after Claude Code's files and record are written."""
    here = config.config_dir(env)
    command = finish_command(env, CLAUDE, FINISH_ARRIVAL, here)
    follows = _codex_follows(env, moving)
    if moving is not None or follows:  # at once: a kill after the move leaves nobody to say it
        print(_arrival_hook_line(env, moving), flush=True)
    try:
        said = store_move.apply(moving) if moving is not None else []
    except Refusal as refusal:
        return [], [FINISH.format(cause=refusal, command=command)]
    if not follows:
        return said + _left(env), []
    more, cause = _codex_again(sinter, env, now, here)
    return said + more, [FINISH.format(cause=cause, command=command)] if cause else []


def before_uninstall(sinter: Path, env, data: Path, record, now):
    """The move Claude Code's uninstall makes, None for none. Every refusal, Codex's install included, comes here."""
    try:
        uninstalling.check(data, record)
    except Refusal as refusal:  # gone already: whether a stopped departure left something to do
        more = [store_move.unfinished(env)] if store_move.unfinished(env) else store_move.status_lines(env)
        raise Refusal(' '.join([str(refusal), *more])) from None
    moving = store_move.plan_departure(env, now)
    if moving is not None:
        _refuse_codex(sinter, env, moving.target.parent, 'removed')
    return moving


def refuse_unfinished(env) -> None:
    """A bare uninstall means Codex once Claude Code's part is gone: never while its data waits for the finish."""
    unfinished = store_move.unfinished(env)
    if unfinished:
        command = sinter_command('uninstall --harness codex')
        raise Refusal(OUT_OF_CODEX.format(unfinished=f'{unfinished}.', command=command))


def if_stopped(env, moving) -> str:
    """Said before Claude Code's part goes: a kill after that leaves nobody to say it."""
    command = finish_command(env, CODEX, FINISH_DEPARTURE, moving.source.parent)
    return f'{IF_STOPPED.format(command=command)}\n{hook_line()}'


def uninstall_plan(env, moving) -> list[str]:
    if moving is not None:
        return [*store_move.lines(moving, False), CODEX_NEXT.format(folder=posix(moving.target.parent)), hook_line()]
    return stays_line(env)


def stays_line(env) -> list[str]:
    """Codex goes on in another Claude folder: this one's data stays."""
    here = config.config_dir(env)
    if not store_move.codex_recorded(env):
        return []
    rest = store_move.recorded_beside(env, here)
    return [CODEX_STAYS.format(folder=' or '.join(map(posix, rest)), here=posix(here / store_move.NEW_STATE)),
            hook_line()] if rest else []


def depart(sinter: Path, env, moving, now) -> tuple[list[str], bool]:
    """(lines, failed), after Claude Code's own part is gone."""
    try:
        said = store_move.apply(moving)
    except Refusal as refusal:
        command = finish_command(env, CODEX, FINISH_DEPARTURE, moving.source.parent)
        return [FINISH.format(cause=refusal, command=command), statusing.CHECK_FAIL], True
    more, cause = _codex_again(sinter, unset(env), now, moving.target.parent)
    if cause:
        command = finish_command(env, CODEX, FINISH_DEPARTURE, None)
        return [*said, *more, FINISH.format(cause=cause, command=command), statusing.CHECK_FAIL], True
    return [*said, *more, statusing.CHECK_PASS], False
