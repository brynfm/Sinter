"""install --harness codex: the whole Codex install branch. sinter.py
returns its code right after the list is loaded, so no Claude or Antigravity step (agy validate, approval and copy
lines, Pi, packs, editor extensions, migrate and status checks) runs for Codex.
Order: refusals -> plan -> plan lines; apply: blocked items refuse -> own.md move -> files -> lines -> check.
Files: the launcher and an own root, with their record (own_root), the shared skill files, then their record
(shared_skills), Codex's files, then Codex's record, which lists none of the shared files, the main tool, and Sinter's
tool in Codex (codex_mcp).
A stop at any point: the next install finishes (codex_checks.with_stopped)."""
import dataclasses
from collections.abc import Sequence
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import codex, codex_checks, codex_mcp, codex_sandbox, codex_texts, config
from sinterlib import main_tool, own_root, shared_skills, store_move, tool_list
from sinterlib import plan as planning
from sinterlib import status as statusing
from sinterlib.own_command import sinter_command

CLAUDE_FLAG = '{flag} does nothing for Codex: leave it out. Nothing was written.'
LATER_BACKUP = '<time of the apply>'  # the plan cannot know the backup folder's name: the apply's time
NEW_CHAT_LINE = 'After an install, start a new Codex chat: open ones hold the old text.'
GUARD_CHANGED = ('This changes the command guard: {names}. Codex will not ask you to trust it again, so run '
                 '$sinter-check once more after the install.')
OVERRIDE = '.codex/AGENTS.override.md'
# F-10: Codex docs (AGENTS.md guide; not yet in the FACTS note): Codex home's override file is read in place of AGENTS.md
OVERRIDE_LINE = ('Warning: {path} exists, and Codex reads it in place of ~/.codex/AGENTS.md, so the rules Sinter '
                 'writes do not load: move its text into ~/.codex/sinter/own.md and the file aside, then install again.')


def _flags(args, ctx) -> str:
    """The flags `Write it:` repeats (sinter.py's for Claude): the list, a new --root, a new --contribute, codex."""
    if args.machine_file is not None:
        flags = [f'--machine-file "{config.posix(Path(args.machine_file).absolute())}"']
    else:
        flags = tool_list.flags(config.CODEX, args.machine, ctx.machine_name)
    if args.root is not None:
        flags.append(f'--root "{ctx.values["root"]}"')
    if args.contribute is not None:
        flags.append(f'--contribute {args.contribute}')
    if args.main is not None:
        flags.append(f'--main {args.main}')
    return ' '.join([*flags, f'--harness {config.CODEX}'])


def _refuse_claude_flags(args) -> None:
    for flag, given in (('--sandbox', args.sandbox), ('--remove-extension', args.remove_extension),
                        ('--skip-editor-extensions', args.skip_editor_extensions)):
        if given:
            raise config.Refusal(CLAUDE_FLAG.format(flag=flag))


def guard_bytes(items: list) -> dict:
    """This install's guard files by name (the desired GUARD_DIR items: codex_guard.GUARD_FILES; BESIDE_FILES
    are not guard files: the proof never hashes them)."""
    return {name: item.new for item in items if item.id.startswith(codex.GUARD_DIR) and item.new is not None
            and (name := item.id[len(codex.GUARD_DIR):]) not in codex.BESIDE_FILES}


def guard_changed_lines(items: list) -> list[str]:
    """A reinstall that changes the command guard says so: Codex itself does not ask again (its trust covers the hook
    command, not the files)."""
    guard = [item for item in items if item.id.startswith(codex.GUARD_DIR)
             and item.id[len(codex.GUARD_DIR):] not in codex.BESIDE_FILES]
    changed = [item.id[len(codex.GUARD_DIR):] for item in guard if item.action in planning.CHANGES]
    if not changed or all(item.old is None for item in guard):
        return []
    return [GUARD_CHANGED.format(names=', '.join(changed))]


def lines(ctx, items: list, move, cwd: Path, backup: Path | None = None) -> list[str]:
    """The Codex plan's and apply's own lines: the own.md move (both paths), each replaced file's backup path, the
    trust line, the AGENTS.md budget, the $sinter-check lines per surface. `backup`: the apply's folder (None: the
    plan)."""
    home = Path(ctx.claude)
    folder = config.posix(backup) if backup is not None else f'{config.posix(ctx.data)}/sinter/backup/{LATER_BACKUP}'
    out = codex_texts.left_out_lines(ctx)
    if move is not None:
        out.append(f'Move: {config.posix(move.source)} -> {config.posix(move.own)} (your text; the new AGENTS.md ends '
                   'with it)')
    out += [f'Backup of {item.id}: {folder}/{item.id}' for item in items
            if item.entry is None and item.old is not None and item.action in planning.CHANGES]
    command = codex.desired_command(ctx)
    agents = next((item.new for item in items if item.id == codex.AGENTS), None) or b''
    if (home / OVERRIDE).exists():
        out.append(OVERRIDE_LINE.format(path=config.posix(home / OVERRIDE)))
    out += codex_sandbox.warning_lines(home)
    out += guard_changed_lines(items)
    out += codex_checks.switched_off_lines(codex_checks.live_switched_off(home))
    out.append(codex.trust_line(command))
    out += codex.budget_lines(len(agents), codex.doc_cap(home), cwd)
    out += codex.guard_off_lines(home, guard_bytes(items))
    out += codex.proof_lines(home, command, guard_bytes(items))
    return out


def remove_probe_files(home: Path) -> list[str]:
    """--apply (D13): $sinter-check's probe files go, after the lines that read them and once their verdicts are kept
    (codex.record_verdicts; not kept -> the files stay, so the plan still reads them); one line each."""
    out = []
    try:
        codex.record_verdicts(home)
    except OSError as error:
        return [f'Probe files kept: the sandbox result could not be saved ({error.strerror or error}).']
    for path in codex.probe_files(home):
        try:
            path.unlink()
        except OSError as error:
            out.append(f'Could not remove probe file {config.posix(path)}: {error.strerror or error}')
        else:
            out.append(f'Removed probe file: {config.posix(path)}')
    return out


def _main_tool(context, args, env, moving=None) -> tuple[str | None, str]:
    """(the main tool once this install is done, its line)."""
    before = [tool for tool in main_tool.recorded(env) if tool != config.CODEX]
    if context.kind == 'claude' and config.CLAUDE not in before:  # the one account folder
        before = [config.CLAUDE, *before]
    return main_tool.at_install(env, Path(context.values['claude_config']), config.CODEX, args.main, config.CODEX,
                                before, f'--harness {config.CODEX}',
                                moving.main_root if moving is not None and moving.takes_main else None)


@dataclasses.dataclass(frozen=True)
class Planned:
    """What this install would do, a stopped apply's own files counted as Sinter's (F-1, F-12)."""
    record: planning.Record
    shared: shared_skills.SharedRecord
    own: own_root.OwnPlan
    items: list


def planned(context, record, main: str | None = None) -> Planned:
    """`main`: the main tool once this install is done (default: the recorded one)."""
    record = codex_checks.with_stopped(context, record)
    shared = shared_skills.load(Path(context.claude))
    own = own_root.plan(context, config.CODEX, codex.own_skills(context),
                        main or main_tool.read(Path(context.values['claude_config'])))
    # D10: shared skill ids judged against the shared record's shas (a stopped apply's, live-checked, win)
    files = shared_skills.judged_files(shared, config.CODEX, codex.shipped_skills(context), record.files)
    judged = dataclasses.replace(record, files={**files, **own.judged})
    return Planned(record, shared, own, own.with_records(planning.build(context, judged)))


def _first_parts(home: Path, plan: Planned) -> tuple:
    """What is written before Codex's own files, each with its record."""
    written = {item.id: planning.sha(item.new) for item in plan.items
               if item.id.startswith(shared_skills.SKILLS_DIR) and item.new is not None}
    after = shared_skills.after_install(plan.shared, config.CODEX, written)
    return (plan.own.first_part(plan.items),
            applying.FirstPart(lambda item_id: item_id.startswith(shared_skills.SKILLS_DIR),
                               lambda: shared_skills.save(home, after), shared_skills.SHARED_SKILL_RECORD))


def run(context, record, args, env, now, cwd: Path | None = None, listed: Sequence[str] = (), moving=None) -> int:
    """result, printed; exit 1 on Check: FAIL. The one caller whose apply may start codex."""
    said, failed = result(context, record, args, env, now, cwd, listed, moving, adds_tool=True)
    print('\n'.join(said))
    return 1 if failed else 0


def move_command(flags: str) -> list[str]:
    """A plan with no file to write names no command: this one makes the move, or adds the tool."""
    return [f'Do it: {sinter_command(f"install {flags} --apply")}']


def _move_first(moving, args, context, env) -> list[str]:
    try:
        return store_move.apply(moving)
    except config.Refusal as refusal:
        folder = (moving.target if moving.arrives else moving.source).parent
        command = store_move.finish_command(env, config.CODEX, _flags(args, context), folder, moving.arrives,
                                            moving.named)
        raise config.Refusal(store_move.FINISH.format(cause=refusal, command=command)) from None


def _checked(context, problem: str | None) -> list[str]:
    """The apply's last lines. `problem`: why Codex did not take the tool; no reason to undo what is installed."""
    home = Path(context.claude)
    checked = codex.check_lines(home, codex_checks.installed(home, context.data), codex.desired_command(context))
    if problem is None:
        return checked
    return [codex_mcp.NOT_ADDED.format(cause=problem, command=codex_mcp.add_command(context)), *checked[:-1],
            statusing.CHECK_FAIL]


def result(context, record, args, env, now, cwd: Path | None = None, listed: Sequence[str] = (),
           moving=None, adds_tool: bool = False) -> tuple[list[str], bool]:
    """(lines, whether the check failed) of the plan (default) or the apply. A refusal raises config.Refusal (sinter.py
    prints it, exit 1). `cwd`: the project whose AGENTS.md files the budget counts (sinter.py: Path.cwd()).
    `listed`: tool_list.settle's lines. `moving`: the data's move this install makes first (store_move.Move).
    `adds_tool`: whether an apply may start codex; without it the tool's state and the command are told."""
    codex_checks.refuse(context, record, env)
    _refuse_claude_flags(args)
    before = record
    chosen, main_line = _main_tool(context, args, env, moving)
    plan = planned(context, record, chosen)
    record, items = plan.record, plan.items
    if moving is not None and moving.arrives:  # the own root goes whole, its scripts too
        items = [item for item in items if not item.id.startswith(f'{own_root.OWN}/')]
    home = Path(context.claude)
    move = codex_checks.own_move(context, record)
    cwd = Path.cwd() if cwd is None else Path(cwd)
    root = Path(context.values['claude_config'])
    is_first = not planning.record_path(context.data).is_file()
    if not args.apply:
        tool = codex_mcp.step(context, env, is_first, adds_tool, before_files=True)
        said = planning.format_plan(context, items, None, _flags(args, context))
        saving = main_tool.save_lines(root, said, args.main, _flags(args, context))
        moves = store_move.lines(moving, False) if moving is not None else []
        if (moves or tool.adds) and planning.NOTHING in said:
            moves += move_command(_flags(args, context))
        moves += store_move.left_lines(env, root, moving)
        return [*said, *listed, *moves, main_line, *saving, *lines(context, items, move, cwd), *tool.lines,
                NEW_CHAT_LINE], False
    applying.check_blocked(context, items, args.discard)  # I2: an EDITED item refuses before own.md is written
    moved = _move_first(moving, args, context, env) if moving is not None else []
    try:
        if moving is not None:
            plan = planned(context, before, chosen)
            record, items = plan.record, plan.items
        if move is not None:
            codex_checks.write_own(move)  # P8: after every refusal; a rerun after a stop finds the same bytes, goes on
        out, made = applying.run(context, record, items, args.discard, now, first_parts=_first_parts(home, plan))
    except config.Refusal as refusal:
        if not moved:
            raise
        said = str(refusal).replace(store_move.NOTHING_WRITTEN, '')
        raise type(refusal)('\n'.join([*moved, said])) from None
    out = moved + out
    try:
        main_tool.write(root, chosen)
    except OSError as error:  # the files are written: a cause, not an end
        main_line = f'The main tool is not saved: {error}. Run the install again.'
    out += [*listed, main_line, *store_move.left_lines(env, root)]
    out += codex.clear_guard_off(home)  # before lines(): the guard just written starts with no OFF record
    out += lines(context, items, move, cwd, made)
    tool = codex_mcp.step(context, env, is_first, adds_tool, before_files=False)  # last: it asks for the files too
    problem = codex_mcp.add(context) if tool.adds else None
    out += tool.done_lines(problem)
    out += remove_probe_files(home)
    out.append(NEW_CHAT_LINE)
    checked = _checked(context, problem)
    return out + checked, checked[-1] == statusing.CHECK_FAIL
