"""install --harness pi: the whole Pi install branch, codex_install's shape. sinter.py returns its code right after the
list is loaded, so no Claude, Antigravity or Codex step runs for Pi.
Order: refusals -> plan -> plan lines; apply: blocked items refuse -> own.md move -> files -> record -> lines -> check.
A stop at any point: the next install finishes."""
from dataclasses import replace
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import antigravity, codex_checks, config, pi_extension, pi_harness, pi_session, pi_skills, tool_list
from sinterlib import plan as planning
from sinterlib import status as statusing
from sinterlib.own_command import sinter_command

NO_USE = '{flag} does nothing for Pi: leave it out. Nothing was written.'
NO_LIST = ('Sinter has no Pi list for this system: write your own and name it: '
           f'{sinter_command("install --harness pi --machine-file PATH")}. Nothing was written.')
NOT_INSTALLED = ("Pi is not installed here: no agent folder at {path} (PI_CODING_AGENT_DIR, else ~/.pi/agent). Install "
                 'Pi, or set PI_CODING_AGENT_DIR to its agent folder, then install. Nothing was written.')
NO_CLAUDE = ('Sinter for Pi needs Sinter installed for Claude Code on this machine first: its session extension runs '
             f"that install's sessions.py. Run {sinter_command('install --harness claude')}, then this again. "
             'Nothing was written.')
CHANGED = 'Not as installed: {item_id}'
OLDER_EXTENSION = ("Claude Code's install wrote the session extension from an older Sinter: run "
                   f"{sinter_command('install --harness claude --apply')}, then this again.")
NEW_CHAT_LINE = 'After an install, start a new Pi chat, or type /reload: open ones hold the old text.'


def settle(record, machine: str | None, machine_file):
    """The record naming the list this install reads: the one named now, else the recorded one, else Sinter's own for
    this system."""
    name = config.LOCAL if machine_file is not None else machine or record.machine \
        or tool_list.default_name(config.PI)
    if name is None:
        raise config.Refusal(NO_LIST)
    return replace(record, machine=name)


def _flags(args, ctx) -> str:
    """The flags `Write it:` repeats."""
    if args.machine_file is not None:
        flags = [f'--machine-file "{config.posix(Path(args.machine_file).absolute())}"']
    else:
        flags = tool_list.flags(config.PI, args.machine, ctx.machine_name)
    return ' '.join([*flags, *([f'--contribute {args.contribute}'] if args.contribute is not None else []),
                     f'--harness {config.PI}'])


def _refuse_flags(args) -> None:
    for flag, given in (('--sandbox', args.sandbox), ('--remove-extension', args.remove_extension),
                        ('--main', args.main), ('--root', args.root),
                        ('--skip-editor-extensions', args.skip_editor_extensions)):
        if given:
            raise config.Refusal(NO_USE.format(flag=flag))


def refuse(ctx) -> None:
    """Before anything is planned or written: no agent folder (a broken link counts as none); no Claude install (the
    extension's session-command.json names its sessions.py: Codex's NO_CLAUDE check)."""
    agent = Path(ctx.claude)
    if not agent.is_dir():
        raise config.Refusal(NOT_INSTALLED.format(path=config.posix(agent)))
    if ctx.kind == 'own' or not antigravity.claude_installed(ctx):  # own: only Codex has Sinter here
        raise config.Refusal(NO_CLAUDE)


def older_extension(ctx, items: list, discard=()) -> list[str]:
    """[OLDER_EXTENSION] when no Pi record is here yet and an extension file is EDITED (not discarded): the hand-over
    met an extension Claude's install wrote from an older Sinter; Claude's install brings it current. Else []."""
    if planning.record_path(ctx.data).is_file():
        return []
    folder = pi_extension.folder_id(pi_session.installer()) + '/'
    edited = [item for item in items if item.action == planning.EDITED and item.id.startswith(folder)
              and item.id not in discard]
    return [OLDER_EXTENSION] if edited else []


def check_lines(ctx) -> list[str]:
    """Each file Pi's record lists holds the bytes recorded, then LAST `Check: pass` or `Check: FAIL`."""
    changed = [CHANGED.format(item_id=item_id) for item_id, sha in sorted(planning.load_record(ctx.data).files.items())
               if codex_checks.live_sha(Path(ctx.claude), item_id) != sha]
    return changed + [statusing.CHECK_FAIL if changed else statusing.CHECK_PASS]


def run(context, record, args, env, now) -> int:
    """Plan (default) or apply; prints its lines; exit 1 on Check: FAIL. A refusal raises config.Refusal (sinter.py
    prints it, exit 1)."""
    pi_harness.refuse_overlap(env, context.claude)
    refuse(context)
    _refuse_flags(args)
    record = pi_harness.with_stopped(context, record)  # what a stopped apply wrote is Sinter's
    pi_harness.refuse_own(context, record)
    items = pi_extension.judged(context, record, planning.build(context, record))
    move = pi_harness.own_move(context, record)
    said = pi_harness.lines(context, move) + pi_skills.lines(context) + [NEW_CHAT_LINE]
    if not args.apply:
        print('\n'.join(planning.format_plan(context, items, None, _flags(args, context)) + said +
                        older_extension(context, items)))
        return 0
    try:  # an EDITED item refuses before own.md is written
        applying.check_blocked(context, items, args.discard)
    except config.Refusal as refusal:
        raise config.Refusal(' '.join([str(refusal), *older_extension(context, items, args.discard)])) from None
    if move is not None:
        codex_checks.write_own(move)  # after every refusal; a rerun after a stop finds the same bytes and goes on
    out, _ = applying.run(context, record, items, args.discard, now)
    checked = check_lines(context)
    print('\n'.join(out + said + checked))
    return 1 if checked[-1] == statusing.CHECK_FAIL else 0
