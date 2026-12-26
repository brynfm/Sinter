"""`sinter.py profile`: the machine list's profile as it renders; `--tier --apply` changes the usage level in the list
(raw JSON, only `profile.tier`), then install runs again (sinter.py re-enters main). Without --apply the list is never
written, not even for a moment: another install would set the level. No model or effort write anywhere:
they follow through the rule text plus one printed line."""
from __future__ import annotations

import dataclasses
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sinterlib import config, main_tool, on_demand, update_check
from sinterlib.apply import stopped_install, take_over_lists, undo_command, write_bytes
from sinterlib.harness import SWEPT_HARNESSES, HarnessChoice
from sinterlib.plan import EDITED, build, load_record, record_path

SETTABLE = {'tier': config.TIERS}  # profile field -> its values; `--tier` sets it
NOT_SET = 'not set'
PLAN_ONLY = 'Plan only, nothing is written. With --apply:'
NO_LEVEL = 'no level'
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
UNFINISHED = 'The list now says {new}, but the install did not finish.'
STOPPED_BEFORE = 'Refused: the last install here stopped part way. {ways} Nothing was written.'
RUNS_AGAIN = 'The last install here did not finish: install runs again.'
LEVEL_SET = 'The level is set to {tier}. The install is not finished: do what its own message above says.'
LEVEL_ALREADY = ('The level was already {tier}. The install refused or failed, so its own message above still needs '
                 'doing.')
SETTLE_AHEAD = ('The edited items stand in the way: python sinter.py install --apply --discard <id>{flag} takes '
                "Sinter's version and installs the level the list names.")
LIST_AHEAD = 'The list already says {tier}, but the install here has {level}: install runs again.'
LOCKED = ('Refused: a Sinter update or another level change is running. Wait for it to end, then run this again. A '
          'lock left by a run that was cut off lapses {minutes} minutes after that run started. Nothing was written.')
NO_LOCK = ('Refused: the lock {path} could not be made, so an update running at the same time would go unseen. Check '
           'that you can write to that folder, or run this from your own terminal. Nothing was written.')
SESSIONS_EFFORT = re.compile(r'Sessions run [^(]*\(`(\w+)`.*? at (\w+) effort')  # a tier heading's model, effort


@dataclasses.dataclass
class Change:
    lines: list[str] = dataclasses.field(default_factory=list)
    written: dict[Path, tuple[bytes | None, bytes]] = dataclasses.field(default_factory=dict)  # old (None: none), new
    installs: bool = True
    started: bool = False


def _flat(text: str) -> str:
    return ' '.join(text.split())


def _tier_of(machine: dict) -> str | None:
    profile = machine.get('profile')
    return profile.get('tier') if isinstance(profile, dict) else None


def _harness_flag(harness: str) -> str:
    return '' if harness == config.CLAUDE else f' --harness {harness}'


def show(ctx, record) -> list[str]:
    """One line per field with its rendered meaning, from the profile rule's own render; the list it comes from;
    `(unused: ...)` where no rule reads a field; the installed level when the list names another. Another clone or a
    worktree: its own lists, said so."""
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
    else:  # the rendered rule: '# Profile', then one '- ' item per field (reviews_code, languages)
        items = [_flat(item) for item in config.render_profile(ctx).decode('utf-8').split('\n- ')[1:]]
        tier = (f'- tier: {shown["tier"]} -> {on_demand.tier_line(values["tier"])}' if config.AGENTS_RULE in rules
                else f'- tier: {shown["tier"]} (unused: no agents rule)')
        if values['tier'] is None and config.AGENTS_RULE in rules:
            tier += ' Both row sets stay in the agents rule until a tier is set.'
        lines += [tier, f'- reviews_code: {shown["reviews_code"]} -> {items[0]}',
                  f'- languages: {shown["languages"]} -> {items[-1]}']
    if record.level and record.level != values['tier']:
        lines.append(f'Installed now: {record.level}. ' + (f'The next install sets {values["tier"]}, which the list '
                                                           'names.' if values['tier'] else 'The list names no level.'))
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


def _session_line(ctx, level: str | None) -> tuple[str, str] | None:
    """(session model alias, effort) of a level's heading in the agents rule's full text as this machine renders it, never a
    copied value; no level: `standard`, which that text names then."""
    profile = {key: value for key, value in ctx.machine.get('profile', {}).items() if key != 'tier'}
    machine = {**ctx.machine, 'profile': {**profile, 'tier': level} if level else profile}
    text = on_demand.text(dataclasses.replace(ctx, machine=machine), on_demand.AGENTS).decode('utf-8')
    marker = f'`{level or "standard"}` tier'
    heading = next((line for line in text.splitlines() if line.startswith(marker)), '')
    found = SESSIONS_EFFORT.search(heading)
    return found.groups() if found else None


def effort_line(ctx, env, tier: str, installed: str | None) -> str | None:
    """The tier's session effort and how to set it, settings.json's current effort (read only), and the session model
    when the `installed` level runs another. Claude Code with the agents rule only."""
    if ctx.harness != config.CLAUDE or config.AGENTS_RULE not in ctx.machine.get('rules', []):
        return None
    wanted = _session_line(ctx, tier)
    if wanted is None:
        return None
    model, effort = wanted
    try:
        before = _session_line(ctx, installed)
    except config.Refusal:  # that level cannot render any more: this one can
        before = None
    try:
        settings = json.loads((config.config_dir(env) / 'settings.json').read_text(encoding='utf-8-sig'))
        current = settings['modelSettings'][model]['effortLevel']
    except (OSError, ValueError, KeyError, TypeError):
        current = None
    now = f' (settings.json has {current} now)' if isinstance(current, str) else ''
    line = (f'The {tier} tier runs sessions at {effort} effort: set it with the VS Code effort control or '
            f'/model, or "modelSettings.{model}.effortLevel" in settings.json{now}.')
    return line if before is not None and before[0] == model else f'{line} Set the session model with /model {model}.'


def _other_harness_lines(ctx, env, tier: str, back: str | None) -> list[str]:
    """Each other recorded swept harness whose list or install does not have the new tier, with its command."""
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
        shares = other.machine_name == ctx.machine_name and _list_file(other) == _list_file(ctx)
        current = tier if shares else _tier_of(other.machine)  # a plan has not written the list
        if current != tier:
            lines.append(f'The {name} install still reads tier {current or NOT_SET}: python sinter.py profile --tier '
                         f'{tier} --apply --harness {name}')
        elif record.level != tier:  # it shares the list this run wrote
            lines.append(f'The {name} install still has level {record.level or back or NOT_SET}: python sinter.py '
                         f'install --harness {name} --apply')
    return lines


def _change(change: Change, ctx, record, tier: str, env, applying: bool) -> None:
    """The new tier in the list this install reads, unless it is there already. Every refusal comes before the first
    write; after it only lines."""
    if tier not in SETTABLE['tier']:  # argparse's choices catch it first; a direct caller too
        raise config.Refusal(f'"{tier}" is no tier: one of {", ".join(SETTABLE["tier"])}. Nothing was written.')
    renamed = config.renamed_refusal(ctx, record)  # first: a fresh overlay would switch that guard off
    if renamed:
        raise config.Refusal(renamed)
    old, stopped, back = _tier_of(ctx.machine), _stopped_folder(ctx), _back(ctx, record, tier)
    if stopped is not None and old != tier:
        level = record.level or '<the level before it>'
        then = '' if record.level == old else f', then python sinter.py profile --tier {level} --apply'
        raise config.Refusal(STOPPED_BEFORE.format(ways=_ways_out(ctx, stopped, old, then)))
    if stopped is None and old == tier == record.level:
        change.lines, change.installs = [f'The tier is already {tier}: nothing written.'], False
        return
    main = config.worktree_of(ctx.sinter)
    if applying and main is not None:  # install --apply would refuse after the write
        raise config.Refusal(WORKTREE.format(sinter=config.posix(ctx.sinter), main=config.posix(main)))
    if ctx.machine_name != config.LOCAL:
        refused = _sinter_write_refusal(ctx, record)
        if refused:
            raise config.Refusal(refused)
    effort = effort_line(ctx, env, tier, record.level or old)  # before the write: rules that cannot render refuse here
    if not applying:
        change.lines.append(PLAN_ONLY)
    if old != tier:
        _write_lists(change, ctx, record, tier, applying)
    else:
        change.lines.append(RUNS_AGAIN if stopped is not None else
                            LIST_AHEAD.format(tier=tier, level=record.level or NO_LEVEL))
    change.lines += [effort] if effort else []
    change.lines += _other_harness_lines(ctx, env, tier, back)
    if back is not None and back != tier:
        change.lines.append(f'Way back: python sinter.py profile --tier {back} --apply{_harness_flag(ctx.harness)} '
                            '(rollback reverts CLAUDE.md, not the list).')


def _write_lists(change: Change, ctx, record, tier: str, applying: bool) -> None:
    """The tier into the list file this install reads, and into the own list a copy was made from; not `applying`: only
    the checks and lines. Each file's bytes are noted before its write: a run cut off in between knows what to put
    back."""
    local, overlay = ctx.machine_name == config.LOCAL, ctx.sinter / config.LOCAL_LIST_DEFAULT
    target = _list_file(ctx)
    create = target is None
    if create:
        target = overlay
        if overlay.exists():  # overlay_source found none: not this kind's
            raise config.Refusal(NOT_OVERLAY.format(path=config.posix(overlay), kind=ctx.machine_name))
    raw = {} if create else config.read_json(target, 'The machine list')
    if not isinstance(raw, dict):
        raise config.Refusal(f'The machine list {config.posix(target)} is not a JSON object. Nothing was written.')
    companion = None
    if local:  # this machine's evident source: same base and tier as the copy before the edit
        own = _read_object(overlay) if overlay.is_file() else None
        if (own is not None and own.get('base') == raw.get('base') and (_tier_of(own) or 'standard') ==
                (_tier_of(raw) or 'standard') and _sinter_write_refusal(ctx, record) is None):
            companion = own
    shown = _tier_of(ctx.machine) or NOT_SET
    new = _with_tier({'base': ctx.machine_name} if create else raw, tier)
    if applying:
        change.written[target] = (None if create else target.read_bytes(), new)
        if create:
            _create(target, new, ctx.machine_name)
        else:
            write_bytes(target, new)
    unused = '' if config.AGENTS_RULE in ctx.machine.get('rules', []) else NO_AGENTS
    lines = change.lines
    lines.append(f'tier: {shown} -> {tier} in {config.posix(target)}' + (' (created)' if create else '') + unused)
    if companion is not None:
        try:
            new = _with_tier(companion, tier)
            if applying:
                change.written[overlay] = (overlay.read_bytes(), new)
                write_bytes(overlay, new)
            lines.append(f'tier: {shown} -> {tier} in {config.posix(overlay)}')
        except OSError as error:  # the copy is written; the source keeps the old tier
            lines.append(f'{config.posix(overlay)} could not be written ({_post_write(error)}): '
                         + SOURCE_DIFFERS.format(old=shown))
    elif local:
        lines.append(SOURCE_DIFFERS.format(old=shown))
    if not local:
        lines.append(SHARED_OVERLAY)


def _list_file(ctx) -> Path | None:
    """The file of this machine's own that its list is read from; None: a kind alone, with none yet."""
    return config.list_path(ctx) if ctx.machine_name == config.LOCAL else ctx.overlay_path


def run(tier: str, env, harness: str, applying: bool, load, install) -> int:
    """`profile --tier`: the tier into the list, then `install(argv)`; its exit code. `load(record)` gives the
    machine's context: read under the lock, so a change that ended just before is seen."""
    try:
        lock = update_check.take_apply_lock(env, datetime.now(timezone.utc))
    except OSError:
        raise config.Refusal(NO_LOCK.format(path=config.posix(update_check.apply_lock_path(env)))) from None
    if lock is None:
        raise config.Refusal(LOCKED.format(minutes=update_check.STALE_APPLY_SECONDS // 60))
    try:
        return _run_locked(tier, env, harness, applying, load, install)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def _run_locked(tier: str, env, harness: str, applying: bool, load, install) -> int:
    data = config.harness_dirs(env, harness)[1]
    record = load_record(data)
    ctx = load(record)
    change, code = Change(), None
    try:  # from before the first write: Ctrl+C at any point after it puts the list back too
        _change(change, ctx, record, tier, env, applying)
        print('\n'.join(main_tool.addressed(env, harness, change.lines)))
        if not change.installs:
            code = 0
            return code
        change.started = True
        bare = harness == config.CLAUDE and config.select_harness(None, env).name == config.CLAUDE
        again = ['install', *([] if bare else ['--harness', harness])]
        code = install([*again, '--apply']) if applying else install(again, tier)
        return code
    finally:
        if applying and code != 0 and (change.started or change.written):  # neither: a refusal, which says all itself
            edited = code is not None and _edited(load, data)  # before the list goes back
            after = _after_failure(ctx, change, tier, record, load_record(data).level, edited)
            print('\n'.join(main_tool.addressed(env, harness, after)))


def _stopped_folder(ctx) -> Path | None:
    stopped = stopped_install(ctx, record_path(ctx.data))
    return stopped[0] if stopped else None


def _edited(load, data: Path) -> bool:
    """Items edited on this machine stand in the way of the install that just ended."""
    try:
        record = load_record(data)
        ctx = load(record)
        take_over_lists(ctx, record)
        return any(item.action == EDITED for item in build(ctx, record))
    except (config.Refusal, OSError):  # the install said so itself
        return False


def _back(ctx, record, tier: str) -> str | None:
    """The level before this change: the installed one; a record from before levels has none: the list's old tier."""
    return record.level or (old if (old := _tier_of(ctx.machine)) != tier else None)


def _ways_out(ctx, folder: Path, listed: str | None, undo_then: str) -> str:
    """How to end an install stopped part way: the level it was setting again, or rollback (Claude Code only) and
    `undo_then`. Another level over it would read the stopped install's own writes as edits of this machine."""
    flag = _harness_flag(ctx.harness)
    again = f'profile --tier {listed} --apply{flag}' if listed else f'install --apply{flag}'
    finish = f'Finish it: python sinter.py {again}.'
    if undo_command(ctx, folder) != 'sinter.py rollback':
        return finish
    return f'{finish} Or undo it: python sinter.py rollback --apply{undo_then}.'


def _after_failure(ctx, change: Change, tier: str, record, level: str, edited: bool) -> list[str]:
    """The list follows what the install record says it applied, so the two never stay apart. `record`: from before
    this run; `level`: the record's now."""
    back, flag = _back(ctx, record, tier), _harness_flag(ctx.harness)
    stopped = _stopped_folder(ctx)
    if stopped is not None:
        then = (f'python sinter.py profile --tier {back} --apply{flag}' if back else
                f'remove "tier" from {config.posix(_list_file(ctx) or ctx.sinter / config.LOCAL_LIST_DEFAULT)}')
        settle = [SETTLE_AHEAD.format(flag=flag)] if edited else []
        return settle + [UNFINISHED.format(new=tier) + ' ' + _ways_out(ctx, stopped, tier, f', then {then}')]
    if level == tier and record.level != tier:
        return [LEVEL_SET.format(tier=tier)]
    if level == tier:
        return [LEVEL_ALREADY.format(tier=tier)] + ([_settle(ctx)] if edited else [])
    stuck = [line for path, (old, new) in change.written.items() if (line := _put_back(path, old, new, tier))]
    if stuck:
        return [f'The level stays {back or NO_LEVEL}.', *stuck, *([SETTLE_AHEAD.format(flag=flag)] if edited else [])]
    stays = [f'The level stays {back or NO_LEVEL}: nothing was changed.']
    if not change.written:
        stays.append(f'The list still says {tier}, so the next install sets it.')
        return stays + ([SETTLE_AHEAD.format(flag=flag)] if edited else [])
    return stays + ([_settle(ctx)] if edited else [])


def _settle(ctx) -> str:
    """For a list and an install that agree: adopt works then, where the harness and the list have it."""
    flag, commands = _harness_flag(ctx.harness), config.traits(ctx.harness).commands
    adopts = ctx.machine_name != config.LOCAL and (commands is None or 'adopt' in commands)
    keep = f', or python sinter.py adopt <id>{flag} to keep yours' if adopts else ''
    return (f"Settle the edited items first: python sinter.py install --apply --discard <id>{flag} to take Sinter's "
            f'version{keep}. Then run this again.')


def _put_back(path: Path, old: bytes | None, new: bytes, tier: str) -> str | None:
    """The bytes from before this run, only over the ones it wrote; a line when the file stays as it is."""
    try:
        now = path.read_bytes() if path.exists() else None
        if now == old:  # cut off before its write
            return None
        if now != new:
            named = _tier_of(_read_object(path) or {}) if now is not None else None
            return (f'{config.posix(path)} was changed meanwhile, so it was left as it is: it names '
                    + (f'the level {named}, and the next install sets that.' if named else 'no level.'))
        if old is None:
            path.unlink()
        else:
            write_bytes(path, old)
    except OSError as error:
        return (f'{config.posix(path)} could not be put back ({_post_write(error)}): it still says {tier}, and the '
                'next install would set that.')
    return None
