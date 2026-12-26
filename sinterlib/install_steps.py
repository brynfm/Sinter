"""What an install for Claude Code and one for Antigravity both ask and say. Each keeps its own order of steps:
sinter.py for Claude Code, antigravity_install.py for Antigravity."""
from collections.abc import Mapping, Sequence
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import cache_place, config, contribute, core_pieces, full_pass, level_note, machine_tokens, proven
from sinterlib import pack as packing
from sinterlib import status as statusing
from sinterlib import tool_list


def flags(args, context) -> list[str]:
    """The start of the flags `Write it:` repeats: the list (a local one already recorded needs none), a new --root, a
    new --contribute, --main."""
    if args.machine_file is not None:
        out = [f'--machine-file "{config.posix(Path(args.machine_file).absolute())}"']
    else:
        out = tool_list.flags(context.harness, args.machine, context.machine_name)
    if args.root is not None:
        out.append(f'--root "{context.values["root"]}"')
    if args.contribute is not None:
        out.append(f'--contribute {args.contribute}')
    if args.main is not None:
        out.append(f'--main {args.main}')
    return out


def gates(context, record, args) -> list[str]:
    """Refusals before any plan or write; else the plan's lines on a commit the canary has not proved."""
    renamed = config.renamed_refusal(context, record)
    if renamed:  # a projects folder or profile never changes quietly
        raise config.Refusal(renamed)
    stopped = applying.stopped_rollback(context.data)  # else half-reverted files plan as edited
    if stopped:
        raise config.Refusal(f'A rollback stopped part way ({stopped}): finish it first with sinter.py rollback '
                             f'--apply. Nothing was written.')
    gated, proved = proven.gate(context.sinter, config.is_canary(context))
    if args.apply and not proved and not args.unproven:
        raise config.Refusal(proven.refusal(gated))
    return gated


def notes(context, record, applies: bool, listed: Sequence[str] = ()) -> list[str]:
    """Lines on this machine's choices, read before the apply changes what they read. `listed`: tool_list.settle's."""
    declined = core_pieces.declined(context)  # warned once, recorded by the apply; never refuses
    warned = core_pieces.warning(declined or [], record.declined_pieces)
    if applies and declined is not None:
        record.declined_pieces = declined
    asked = [] if context.contribute else [contribute.QUESTION]  # asked until answered
    return [*warned, *listed, *cache_place.lines(context, record), *level_note.upgrade_lines(context, record), *asked]


def heading(context, dirty: list, gated: list, applies: bool) -> list[str]:
    """The lines above everything else, first one first."""
    out = [config.RENAMED.format(old=context.renamed_from, new=context.machine_name)] if context.renamed_from else []
    out += filter(None, (machine_tokens.tokens_note(context),
                         config.worktree_text(context.sinter, applying=False)))  # an apply refused before this point
    if not applies:
        out += gated
        if dirty:
            out.append(f'Uncommitted shipped files: {packing.shown_paths(dirty)}. --apply refuses until they are '
                       'committed.')
    if context.profile_added:
        out.append('The machine list names no profile rule: CLAUDE.md takes the rendered # Profile first.')
    if context.packs_added:
        out.append(f'Skill copies added: {", ".join(context.packs_added)}. Their plugins are off, and your own '
                   'third_party list lacks them; third_party_remove leaves one out.')
    return out


def proof(context, env, dirty: list, causes: list, own_writes: Mapping[str, bytes]) -> list[str]:
    """After `Check: pass`: what this apply proves of the commit, and a warning on its full test run."""
    canary, failed = config.is_canary(context), statusing.EXTENSIONS_FAILED in causes
    return proven.prove(context.sinter, canary, context.harness, dirty, failed, context.version,
                        lambda: packing.edited_since(context.sinter, own_writes)) + \
        full_pass.lines(context.sinter, env, canary, context.harness, dirty, failed)
