"""sinter.py status for Codex: what differs from Sinter here, whether the guard and the sandbox were seen to work,
whether Codex has Sinter's tool, and whether the installed files are whole. Reads only."""
from pathlib import Path

from sinterlib import codex, codex_checks, codex_install, codex_mcp, codex_sandbox, codex_texts, config, tool_list
from sinterlib import own_root, store_move
from sinterlib import status as statusing
from sinterlib.own_command import sinter_command

HEADER = 'Sinter for Codex, from {sinter}. Machine list: {machine}. Its scripts and data: {root}.'
INSTALL = sinter_command('install --harness codex')
NOT_INSTALLED = f'Sinter is not installed for Codex here: {INSTALL}.'
HINTS = {statusing.EDITED_HERE: f"take Sinter's: {INSTALL} --apply --discard <id>",
         statusing.NEWER: f'{INSTALL}, then --apply',
         statusing.BOTH: f"{INSTALL} --apply --discard <id> takes Sinter's",
         statusing.MISSING_HERE: f'{INSTALL}, then --apply'}
FIX = f'To mend it: {INSTALL}, then --apply.'


def _live_guard(items: list) -> dict:
    """The guard files as they are here: a proof holds for these, whatever an update would bring."""
    wanted = codex_install.guard_bytes(items)
    live = {item.id[len(codex.GUARD_DIR):]: item.old for item in items if item.id.startswith(codex.GUARD_DIR)}
    return {name: data if live.get(name) is None else live[name] for name, data in wanted.items()}


def _check(ctx, guard_off: list[str], is_switched_off: bool) -> list[str]:
    """codex.check_lines, less its way back (uninstall); a guard that is off fails it too, or one switched off in Codex,
    which no install mends."""
    home = Path(ctx.claude)
    *causes, verdict = codex.check_lines(home, codex_checks.installed(home, ctx.data), codex.desired_command(ctx))
    causes = [cause for cause in causes if cause != codex.UNDO_LINE]
    missing = own_root.missing_line(home)
    causes += [f'Cause: {missing}'] if missing else []
    if causes or guard_off:
        return [*causes, FIX, statusing.CHECK_FAIL]
    return [statusing.CHECK_FAIL if is_switched_off else verdict]


def lines(ctx, record, items: list, cwd: Path, env) -> list[str]:
    """`record`: the install record; `cwd`: the project whose AGENTS.md files share Codex's size cap. The last line
    is `Check: pass` or `Check: FAIL`."""
    home, command = Path(ctx.claude), codex.desired_command(ctx)
    out = [HEADER.format(sinter=record.sinter, machine=ctx.machine_name, root=ctx.values['claude_config'])]
    out += codex_texts.left_out_lines(ctx)
    out += statusing.format_status(statusing.differences(items), HINTS)
    if (home / codex_install.OVERRIDE).exists():
        out.append(codex_install.OVERRIDE_LINE.format(path=config.posix(home / codex_install.OVERRIDE)))
    out += codex_sandbox.warning_lines(home)
    agents = next((item.new for item in items if item.id == codex.AGENTS), None) or b''
    out += codex.budget_lines(len(agents), codex.doc_cap(home), cwd)
    guard_off = codex.guard_off_lines(home, codex_install.guard_bytes(items))
    out += guard_off + codex.proof_lines(home, command, _live_guard(items))
    off = codex_checks.live_switched_off(home)
    out += codex_checks.switched_off_lines(off) + codex_mcp.status_lines(ctx, env)
    return out + _check(ctx, guard_off, 'PreToolUse' in off)


def run(sinter: Path, env, record, cwd: Path, brief: bool = False) -> tuple[list[str], bool]:
    """(lines, whether the check failed); `brief`: one line, or none when nothing differs."""
    if not record.machine:
        return ([] if brief else [NOT_INSTALLED]), False
    unfinished = store_move.unfinished(env)
    if unfinished:  # no folder to compare with: a list of files would send the person to install first
        return ([unfinished] if brief else [unfinished, statusing.CHECK_FAIL]), not brief
    data = config.harness_dirs(env, config.CODEX)[1]
    record, _ = tool_list.settle(sinter, config.CODEX, record, data, None, None)
    ctx = config.load(sinter, env, record.machine, record, harness=config.HarnessChoice(config.CODEX, True))
    plan = codex_install.planned(ctx, record)
    record, items = plan.record, plan.items
    if brief:
        said = statusing.brief(statusing.differences(items), config.CODEX)
        return ([said] if said else []), False
    out = lines(ctx, record, items, cwd, env)
    return out, out[-1] == statusing.CHECK_FAIL
