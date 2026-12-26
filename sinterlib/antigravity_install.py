"""install --harness antigravity: the whole Antigravity install branch. sinter.py returns its code right after the list
is loaded, so no step of Claude Code's install (settings, editor extensions, packs, Pi) runs here.
Order: refusals -> plan -> plan lines; apply: files -> main tool -> `agy plugin validate` -> lines -> check."""
from collections.abc import Callable, Sequence

from sinterlib import antigravity, cache_place, config, devmachine, extensions, install_steps, main_tool
from sinterlib import apply as applying
from sinterlib import migrate_install, roots
from sinterlib import plan as planning
from sinterlib import status as statusing


def _flags(args, context) -> str:
    """The flags `Write it:` repeats. The harness always: bare, the command would pick Claude Code beside this one."""
    return ' '.join([*install_steps.flags(args, context), f'--harness {config.ANTIGRAVITY}'])


def _refuse_flags(args) -> None:
    if args.skip_editor_extensions:
        raise config.Refusal(extensions.SKIP_NEEDS_FULL)
    for flag, given in (('--sandbox', args.sandbox), ('--remove-extension', args.remove_extension)):
        if given:
            raise config.Refusal(config.NOT_FOR_ANTIGRAVITY.format(what=flag))


def run(context, record, args, env, now, choice, python_ok: Callable[[str], bool], dirty: list,
        listed: Sequence[str] = ()) -> int:
    """result, printed; exit 1 on Check: FAIL. `choice`: a list may name Antigravity where the command chose Claude
    Code; the lines are addressed as the command chose."""
    said, failed = result(context, record, args, env, now, python_ok, dirty, listed)
    if choice.note:
        said.insert(0, choice.note)
    print('\n'.join(main_tool.addressed(env, choice.name, said)))
    return 1 if failed else 0


def result(context, record, args, env, now, python_ok: Callable[[str], bool], dirty: list,
           listed: Sequence[str] = ()) -> tuple[list[str], bool]:
    """(lines, whether the check failed) of the plan (default) or the apply. A refusal raises config.Refusal (sinter.py
    prints it, exit 1). `dirty`: shipped files with uncommitted changes. `listed`: tool_list.settle's lines."""
    gated = install_steps.gates(context, record, args)
    _refuse_flags(args)
    root, flags = roots.work_root(env), _flags(args, context)
    chosen, main_line = main_tool.at_install(env, root, context.harness, args.main, args.harness,
                                             main_tool.recorded(env), flags)
    applying.take_over_lists(context, record)
    items = planning.build(context, record)
    notes = install_steps.notes(context, record, args.apply, listed)
    if not args.apply:
        plan = planning.format_plan(context, items, None, flags)
        plan += [main_line, *main_tool.save_lines(root, plan, args.main, flags)]
        plan += devmachine.plan_lines(context, context.sinter)  # an offer only; Windows only
        return [*install_steps.heading(context, dirty, gated, False), *plan, *_plugin_lines(context, items),
                *notes], False
    lines, made = applying.run(context, record, items, args.discard, now)
    # The files are written: what fails from here on is a cause of the check, not an end
    causes = [cache_place.make(context), main_tool.save(root, chosen) if chosen and args.main else None]
    validated = antigravity.validate(context.claude)
    causes = [*filter(None, causes), *statusing.validate_causes(validated)]
    lines += [main_line, *notes, *validated, *_plugin_lines(context, items)]
    lines[:0] = install_steps.heading(context, dirty, gated, True)
    checked = migrate_install.check_lines(env, applying.for_check(context), python_ok(context.values['python']), made,
                                          causes, now)
    failed = checked[-1] == statusing.CHECK_FAIL
    proof = [] if failed else install_steps.proof(context, env, dirty, causes, {})
    return [*lines, *proof, *checked], failed


def _plugin_lines(context, items: list) -> list[str]:
    """An own list left unused, the command prefix to approve, and the Claude tree's copy of it; read only."""
    unused = config.own_list_unused(context)
    return [*([unused] if unused else []), *antigravity.approval_lines(context, items),
            *antigravity.claude_copy_lines(context, items)]
