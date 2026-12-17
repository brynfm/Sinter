"""install --harness codex (j636 spec §Install "Plan/apply", plan I3): the whole Codex install branch. sinter.py
returns its code right after the list is loaded, so no Claude or Antigravity step (agy validate, approval and copy
lines, Pi, packs, editor extensions, migrate and status checks) runs for Codex.
Order: refusals -> plan -> plan lines; apply: blocked items refuse -> own.md move -> files -> lines -> check."""
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import codex, codex_checks, config
from sinterlib import plan as planning
from sinterlib import status as statusing

CLAUDE_FLAG = '{flag} is for Claude Code only; this install is for Codex. Nothing was written.'
LATER_BACKUP = '<time of the apply>'  # the plan cannot know the backup folder's name: the apply's time
OVERRIDE = '.codex/AGENTS.override.md'
# F-10: Codex docs (AGENTS.md guide; not yet in the FACTS note): Codex home's override file is read in place of AGENTS.md
OVERRIDE_LINE = ('Warning: {path} exists, and Codex reads it in place of ~/.codex/AGENTS.md, so the rules Sinter '
                 'writes do not load: move its text into ~/.codex/sinter/own.md and the file aside, then install again.')


def _flags(args, ctx) -> str:
    """The flags `Write it:` repeats (sinter.py's for Claude): the list, a new --root, a new --contribute, codex."""
    if args.machine_file is not None:
        flags = [f'--machine-file "{config.posix(Path(args.machine_file).absolute())}"']
    else:
        flags = [] if ctx.machine_name == config.LOCAL else [f'--machine {ctx.machine_name}']
    if args.root is not None:
        flags.append(f'--root "{ctx.values["root"]}"')
    if args.contribute is not None:
        flags.append(f'--contribute {args.contribute}')
    return ' '.join([*flags, f'--harness {config.CODEX}'])


def _refuse_claude_flags(args) -> None:
    for flag, given in (('--sandbox', args.sandbox), ('--remove-extension', args.remove_extension),
                        ('--skip-editor-extensions', args.skip_editor_extensions)):
        if given:
            raise config.Refusal(CLAUDE_FLAG.format(flag=flag))


def _guard_bytes(items: list) -> dict:
    """This install's guard files by name (the desired GUARD_DIR items: codex_guard.GUARD_FILES)."""
    return {item.id[len(codex.GUARD_DIR):]: item.new for item in items
            if item.id.startswith(codex.GUARD_DIR) and item.new is not None}


def lines(ctx, items: list, move, cwd: Path, backup: Path | None = None) -> list[str]:
    """The Codex plan's and apply's own lines: the own.md move (both paths), each replaced file's backup path, the
    trust line, the AGENTS.md budget, the guard proof. `backup`: the apply's folder (None: the plan)."""
    home = Path(ctx.claude)
    folder = config.posix(backup) if backup is not None else f'{config.posix(ctx.data)}/sinter/backup/{LATER_BACKUP}'
    out = []
    if move is not None:
        out.append(f'Move: {config.posix(move.source)} -> {config.posix(move.own)} (your text; the new AGENTS.md ends '
                   'with it)')
    out += [f'Backup of {item.id}: {folder}/{item.id}' for item in items
            if item.entry is None and item.old is not None and item.action in planning.CHANGES]
    command = codex.desired_command(ctx)
    agents = next((item.new for item in items if item.id == codex.AGENTS), None) or b''
    if (home / OVERRIDE).exists():
        out.append(OVERRIDE_LINE.format(path=config.posix(home / OVERRIDE)))
    out.append(codex.trust_line(command))
    out += codex.budget_lines(len(agents), codex.doc_cap(home), cwd)
    out.append(codex.guard_proof_line(home, command, _guard_bytes(items)))
    return out


def run(context, record, args, env, now, cwd: Path | None = None) -> int:
    """Plan (default) or apply; prints its lines; exit 1 on Check: FAIL. A refusal raises config.Refusal (sinter.py
    prints it, exit 1). `cwd`: the project whose AGENTS.md files the budget counts (sinter.py: Path.cwd())."""
    codex_checks.refuse(context, record, env)
    _refuse_claude_flags(args)
    record = codex_checks.with_stopped(context, record)  # F-1, F-12: what a stopped first apply wrote is Sinter's
    items = planning.build(context, record)
    move = codex_checks.own_move(context, record)
    cwd = Path.cwd() if cwd is None else Path(cwd)
    if not args.apply:
        print('\n'.join(planning.format_plan(context, items, None, _flags(args, context)) +
                        lines(context, items, move, cwd)))
        return 0
    applying.check_blocked(context, items, args.discard)  # I2: an EDITED item refuses before own.md is written
    if move is not None:
        codex_checks.write_own(move)  # P8: after every refusal; a rerun after a stop finds the same bytes and goes on
    out, made = applying.run(context, record, items, args.discard, now)
    out += lines(context, items, move, cwd, made)
    checked = codex.check_lines(context.claude, planning.load_record(context.data), codex.desired_command(context))
    print('\n'.join(out + checked))
    return 1 if checked[-1] == statusing.CHECK_FAIL else 0
