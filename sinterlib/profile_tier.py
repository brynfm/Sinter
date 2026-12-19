"""j755: `sinter.py profile`: the machine list's profile as it renders; `--tier` changes the plan tier in one list file
(raw JSON, only `profile.tier`), then install runs again (sinter.py re-enters main). No effort write anywhere: the
session effort follows through the rule text plus one printed line (spec 2e)."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from sinterlib import config
from sinterlib.apply import write_bytes
from sinterlib.harness import SWEPT_HARNESSES, HarnessChoice
from sinterlib.plan import load_record

SETTABLE = {'tier': config.TIERS}  # profile field -> its values; `--tier` sets it. j751's field: not designed, not here
NOT_SET = 'not set'
NOT_INSTALLED = 'No install here yet: run setup-sinter. Nothing was written.'
APPLY_ALONE = '--apply goes with --tier.'
SHARED_OVERLAY = ('One tier for every kind install from this Sinter folder; a per-account tier needs install '
                  '--machine-file.')
SOURCE_DIFFERS = ('Your own list file (the one passed to --machine-file) still says {old}: change it there, or the '
                  'next install --machine-file brings {old} back.')
OTHER_CLONE = ('Refused: Sinter here was installed from {recorded}, not this folder: run profile from that one, or '
               'install from this one first. Nothing was written.')
WORKTREE = ('Refused: Sinter {sinter} is a git worktree of {main}: profile --tier writes only from the main checkout, '
            'whose lists the install reads. Nothing was written.')
NOT_OVERLAY = ('Refused: {path} is there but lies over no "{kind}" (unreadable, not a JSON object, no "base", or '
               'another kind): fix or move it, then run this again. Nothing was written.')
NO_AGENTS = ' (unused: no agents rule; the tier changes no row set here)'
UNFINISHED = 'The list now says {new}, but the install did not finish: run install --apply{flag} to finish, or {undo}.'
SESSIONS_EFFORT = re.compile(r'Sessions run .*? at (\w+) effort')  # the tier heading line of rules/agents.md


def _flat(text: str) -> str:
    return ' '.join(text.split())


def _tier_of(machine: dict) -> str | None:
    profile = machine.get('profile')
    return profile.get('tier') if isinstance(profile, dict) else None


def _harness_flag(harness: str) -> str:
    return '' if harness == config.CLAUDE else f' --harness {harness}'


def show(ctx, record) -> list[str]:
    """Want 1: one line per field with its rendered meaning, from the profile rule's own render; the list it comes
    from; `(unused: ...)` where no rule reads a field. Another clone or a worktree: its own lists, said so (F5)."""
    profile, rules = ctx.machine.get('profile', {}), ctx.machine.get('rules', [])
    values = {'tier': profile.get('tier'), 'reviews_code': profile.get('reviews_code'),
              'languages': profile.get('languages')}
    shown = {name: NOT_SET if value is None else (', '.join(value) if name == 'languages' else
                                                  json.dumps(value)) for name, value in values.items()}
    shown['tier'] = values['tier'] or NOT_SET
    lines = [f'Profile from {config.list_line(ctx)}:']
    if (record.sinter and not _same_folder(record.sinter, ctx.sinter)) or config.worktree_of(ctx.sinter) is not None:
        uses = record.sinter or 'its recorded folder'
        lines.append(f'Read from {config.posix(ctx.sinter)}; the install uses {uses}.')
    if config.PROFILE_RULE not in rules:
        lines += [f'- {name}: {shown[name]} (unused: no profile rule)' for name in values]
    else:  # the rendered rule: '# Profile', then one '- ' item per field (reviews_code, [tier], languages)
        items = [_flat(item) for item in config.render_profile(ctx).decode('utf-8').split('\n- ')[1:]]
        tier = (f'- tier: {shown["tier"]} -> {items[1]}' if config.AGENTS_RULE in rules
                else f'- tier: {shown["tier"]} (unused: no agents rule)')
        if values['tier'] is None and config.AGENTS_RULE in rules:
            tier += ' Both row sets stay in the agents rule until a tier is set.'
        lines += [tier, f'- reviews_code: {shown["reviews_code"]} -> {items[0]}',
                  f'- languages: {shown["languages"]} -> {items[-1]}']
    choices = '|'.join(SETTABLE['tier'])
    lines.append(f'Change the tier: python sinter.py profile --tier {choices} --apply{_harness_flag(ctx.harness)}')
    return lines


def _same_folder(one, other) -> bool:
    return os.path.normcase(str(Path(one).resolve())) == os.path.normcase(str(Path(other).resolve()))


def _sinter_write_refusal(ctx, record) -> str | None:
    """2c (S11): a write into <sinter>/machine.local.json only from the recorded clone's main checkout."""
    if record.sinter and not _same_folder(record.sinter, ctx.sinter):
        return OTHER_CLONE.format(recorded=record.sinter)
    main = config.worktree_of(ctx.sinter)
    if main is not None:
        return WORKTREE.format(sinter=config.posix(ctx.sinter), main=config.posix(main))
    return None


def _read_object(path: Path) -> dict | None:
    try:
        data = config.read_json(path, 'The local list')
    except config.Refusal:
        return None
    return data if isinstance(data, dict) else None


def _create(target: Path, data: bytes, kind: str) -> None:
    """F2: whole file or none: a temp file beside it, linked in only where no file is (os.link fails then)."""
    descriptor, temp = tempfile.mkstemp(prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(data)
        os.link(temp, target)
    except FileExistsError:  # appeared since the check: someone else's
        raise config.Refusal(NOT_OVERLAY.format(path=config.posix(target), kind=kind)) from None
    finally:
        os.unlink(temp)


def _post_write(error: Exception) -> str:
    """F3: a step after the list write failed: its cause, never 'Nothing was written'."""
    return str(error).replace(' Nothing was written.', '').rstrip('.')


def _with_tier(raw: dict, tier: str) -> bytes:
    """The file's own data with only profile.tier set; every other key and the order kept."""
    data = dict(raw)
    profile = data.get('profile')
    data['profile'] = {**profile, 'tier': tier} if isinstance(profile, dict) else {'tier': tier}
    return (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


def effort_line(ctx, env, tier: str) -> str | None:
    """2e: the tier's session effort, read from the rendered agents rule's tier heading (never a copied value), how to
    set it, and settings.json's current value (read only). Claude Code with the agents rule only."""
    if ctx.harness != config.CLAUDE or config.AGENTS_RULE not in ctx.machine.get('rules', []):
        return None
    path = ctx.sinter / 'rules' / f'{config.AGENTS_RULE}.md'
    try:
        data = path.read_bytes().replace(b'\r\n', b'\n')
    except OSError:
        return None
    marker = config.TIER_MARKERS[tier].decode('utf-8')
    text = config.agents_for_tier(data, tier, path).decode('utf-8')
    heading = next((line for line in text.splitlines() if line.startswith(marker)), '')
    found = SESSIONS_EFFORT.search(heading)
    if not found:
        return None
    try:
        settings = json.loads((config.config_dir(env) / 'settings.json').read_text(encoding='utf-8-sig'))
        current = settings['modelSettings']['opus']['effortLevel']
    except (OSError, ValueError, KeyError, TypeError):
        current = None
    now = f' (settings.json has {current} now)' if isinstance(current, str) else ''
    return (f'The {tier} tier runs sessions at {found.group(1)} effort: set it with the VS Code effort control or '
            f'/model, or "modelSettings.opus.effortLevel" in settings.json{now}.')


def _other_harness_lines(ctx, env, tier: str) -> list[str]:
    """2f: each other recorded swept harness whose list does not read the new tier, with its command."""
    lines = []
    for name in SWEPT_HARNESSES:
        if name == ctx.harness:
            continue
        try:
            record = load_record(config.harness_dirs(env, name)[1])
            if not record.machine:
                continue
            other = config.load(ctx.sinter, env, record.machine, record, harness=HarnessChoice(name, True))
        except (config.Refusal, OSError, ValueError, KeyError, TypeError) as error:  # F3: after the write: a line
            lines.append(f'The {name} install: its list could not be read ({_post_write(error)}); its tier is '
                         'unchanged.')
            continue
        current = _tier_of(other.machine)
        if current != tier:
            lines.append(f'The {name} install still reads tier {current or NOT_SET}: python sinter.py profile --tier '
                         f'{tier} --apply --harness {name}')
    return lines


def change(ctx, record, tier: str, env, applying: bool) -> tuple[list[str], list[str] | None, str]:
    """2a-2f: (lines, install argv to re-enter or None when nothing was written, the line for an install that did not
    finish). Every refusal before the first write; after it only lines (F3)."""
    if tier not in SETTABLE['tier']:  # argparse's choices catch it first; a direct caller too
        raise config.Refusal(f'"{tier}" is no tier: one of {", ".join(SETTABLE["tier"])}. Nothing was written.')
    renamed = config.renamed_refusal(ctx, record)  # first (S10): a fresh overlay would switch that guard off
    if renamed:
        raise config.Refusal(renamed)
    old = _tier_of(ctx.machine)
    if old == tier:
        return [f'The tier is already {tier}: nothing written.'], None, ''
    local = ctx.machine_name == config.LOCAL
    main = config.worktree_of(ctx.sinter)
    if applying and main is not None:  # install --apply would refuse after the write
        raise config.Refusal(WORKTREE.format(sinter=config.posix(ctx.sinter), main=config.posix(main)))
    overlay = ctx.sinter / config.LOCAL_LIST_DEFAULT
    if local:  # the copy; its base laid over the kind or not (ctx.overlay_path is then the copy itself)
        target, create = config.list_path(ctx), False
    elif ctx.overlay_path is not None:
        target, create = ctx.overlay_path, False
    else:
        target, create = overlay, True
        if overlay.exists():  # overlay_source found none: not this kind's
            raise config.Refusal(NOT_OVERLAY.format(path=config.posix(overlay), kind=ctx.machine_name))
    if not local:
        refused = _sinter_write_refusal(ctx, record)
        if refused:
            raise config.Refusal(refused)
    raw = {} if create else config.read_json(target, 'The machine list')
    if not isinstance(raw, dict):
        raise config.Refusal(f'The machine list {config.posix(target)} is not a JSON object. Nothing was written.')
    companion = None
    if local:  # S1: this machine's evident source: same base and tier as the copy before the edit
        own = _read_object(overlay) if overlay.is_file() else None
        if (own is not None and own.get('base') == raw.get('base') and (_tier_of(own) or 'standard') ==
                (_tier_of(raw) or 'standard') and _sinter_write_refusal(ctx, record) is None):
            companion = own
    effort = effort_line(ctx, env, tier)  # before the write: a misshapen agents rule refuses here
    shown = old or NOT_SET
    if create:
        _create(target, _with_tier({'base': ctx.machine_name}, tier), ctx.machine_name)
    else:
        write_bytes(target, _with_tier(raw, tier))
    unused = '' if config.AGENTS_RULE in ctx.machine.get('rules', []) else NO_AGENTS  # F6
    lines = [f'tier: {shown} -> {tier} in {config.posix(target)}' + (' (created)' if create else '') + unused]
    if companion is not None:
        try:
            write_bytes(overlay, _with_tier(companion, tier))
            lines.append(f'tier: {shown} -> {tier} in {config.posix(overlay)}')
        except OSError as error:  # F3: the copy is written; the source keeps the old tier
            lines.append(f'{config.posix(overlay)} could not be written ({_post_write(error)}): '
                         + SOURCE_DIFFERS.format(old=shown))
    elif local:
        lines.append(SOURCE_DIFFERS.format(old=shown))
    if not local:
        lines.append(SHARED_OVERLAY)
    lines += [effort] if effort else []
    lines += _other_harness_lines(ctx, env, tier)
    flag = _harness_flag(ctx.harness)
    undo = (f'profile --tier {old} --apply{flag} to undo' if old is not None else
            f'remove "tier" from {config.posix(target)} to undo')
    if old is not None:
        lines.append(f'Way back: python sinter.py profile --tier {old} --apply{flag} (rollback '
                     'reverts CLAUDE.md, not the list).')
    again = ['install', *(['--harness', ctx.harness] if ctx.harness != config.CLAUDE else []),
             *(['--apply'] if applying else [])]
    return lines, again, UNFINISHED.format(new=tier, flag=flag, undo=undo)
