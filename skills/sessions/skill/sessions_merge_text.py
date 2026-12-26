"""merge's dry-run text and the command (j219, spec 2026-11-30 M1 dry run, M8): the plan in the spec's order 1-8, the
first prompt, and `merge`'s entry point. Reads only: the plan and the facts beside it (tabs, transcripts, handoff
notes, the reopen setting). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import json
import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sessions_base import (config_root, FILES_DIR, process_state,
                           _parse_moment)
from sessions_transcript import find_transcript, read_last_request, RequestNotInTail, TRANSCRIPT_TAIL
from sessions_files import load_session_files
from sessions_agreement import _script_path
from sessions_directory import build_directory, Directory, _mine, _session_caller
from sessions_merge import CLOSE_FIRST, _handoff, MergePlan, plan_merge
from sessions_merge_check import run_merge_check
from sessions_merge_files import not_tracked, not_tracked_lines

READY = 'readiness: ready'
REFUSED = 'readiness: refused'
ALREADY = 'already merged into this session: {names} (files only)'
TAB = 'have {name} rewrite its handoff note, then close it ({status})'
NO_HANDOFF = '({name} has no handoff note)'
OLD_HANDOFF = "({name}'s handoff note is older than its last activity)"
PAUSE_REOPEN = 'pause reopen for {names} until the merge is applied'
ADVICE = ("open a fresh window named {new}: it reads the merged note, the backlog and the sources' handoff notes, "
          "where a source's whole transcript is re-read every turn")
CONTINUE = "to continue a source's transcript instead, run this merge in that source's window"
SIZES = '{name}: transcript {transcript}, handoff note {handoff}'
CONTEXT = ', last context {k}k'  # SIZES' tail when the transcript's last request is known (spec M8)
EMPTIED = 'space {space} emptied'
SNAPSHOT_STAMP = '%Y%m%dT%H%M%SZ'  # apply's snapshot stamp: UTC, safe in file names (task 9)
STAMP_SHOWN = '<YYYYMMDDTHHMMSSZ>'  # SNAPSHOT_STAMP's shape, as the dry run shows it
SNAPSHOT = ('snapshot: --apply first copies the database to {folder}/pre-merge-{target}-' + STAMP_SHOWN + '.db and '
            'each file it changes to {folder}/pre-merge-{target}-' + STAMP_SHOWN + '/ (UTC; the copy may be a moment '
            'older than the merged state)')
SNAPSHOT_RERUN = ('snapshot: a re-run takes no new database snapshot; --apply copies each file it still changes into '
                  "the first apply's folder, {folder}/pre-merge-{target}-" + STAMP_SHOWN + '/ (UTC)')
CHECK_ALONE = 'merge --check takes no {flag}'
SUGGEST_ALONE = 'merge --suggest takes no {flag}'
INTERRUPTED = '[Request interrupted by user'  # Claude Code's user row on Esc (also `... for tool use]`): no prompt
LAST_LINE = "--apply --plan {plan} only on the user's own word typed in this window."
NO_PLAN = 'plan id: none until {reason}'  # a refused dry run's last line, in place of `plan ID` and LAST_LINE
CLOSE_REASON = 'sources close'
REFUSED_REASON = 'the refusals above are resolved'
OTHER_REASON = 'the other refusals are resolved'
UNDO_ALONE = 'merge --undo takes only --apply and --plan, no {flag}'
NEEDS_FROM = 'merge needs --from NAME (repeat for more), unless --check or --undo N'
NEEDS_PLAN = '--apply needs --plan ID, the id the dry run printed'
PLAN_ALONE = '--plan goes with --apply'
NONE = '  none'


@dataclasses.dataclass(frozen=True)
class SourceFacts:
    """What the dry run shows of a source beyond the plan: its tab, transcript and handoff note."""
    name: str
    status: str | None  # its tab's listing status while it runs; None when closed
    transcript_bytes: int | None  # its newest transcript's size; None when it has none
    handoff: str | None  # its handoff note's path
    handoff_bytes: int | None
    handoff_old: bool  # written before its last typed prompt: a turn after it (its own turn's writes do not count)
    context: int | None = None  # its last request's prompt, tokens; None when not known


@dataclasses.dataclass(frozen=True)
class PlanFacts:
    sources: tuple[SourceFacts, ...]  # the plan's tabs (every source resolved), in close order
    target_note: str | None  # the target's note now
    script: str  # sessions.py's path, as the agreement names it
    backup: str  # the snapshot folder


def merge_usage(args: argparse.Namespace) -> str | None:
    """The argument rule argparse cannot say (spec M1): --apply with --plan, --plan only with it, --from unless
    --check or --undo; --suggest alone, --undo with --apply and --plan only. The parser's error, else None."""
    if getattr(args, 'undo', None) is not None:
        words = (('--from', args.sources), ('--name', args.name), ('--note', args.note), ('--space', args.space),
                 ('--check', args.check or None), ('--suggest', getattr(args, 'suggest', None) or None))
        if (word := next((flag for flag, value in words if value is not None), None)) is not None:
            return UNDO_ALONE.format(flag=word)
    if getattr(args, 'suggest', False):
        given = (('--from', args.sources), ('--name', args.name), ('--note', args.note), ('--space', args.space),
                 ('--plan', args.plan))
        flag = next((flag for flag, value in given if value is not None), None)
        return SUGGEST_ALONE.format(flag=flag) if flag is not None else None
    if args.apply and not args.plan:
        return NEEDS_PLAN
    if args.plan and not args.apply:
        return PLAN_ALONE
    if not args.check and not args.sources and getattr(args, 'undo', None) is None:
        return NEEDS_FROM
    return None


def _close_order(tabs: list[tuple[str, tuple[str, ...], tuple[str, str] | None]]) -> list[int]:
    """Indexes of `tabs` (name, ids, wait as (on id, on name)) in close order: a waiter before the source it waits
    on, else as given; a cycle as given."""
    waits_on: dict[int, int] = {}
    for at, (_, _, wait) in enumerate(tabs):
        for other, (name, ids, _) in enumerate(tabs):
            if wait is not None and other != at and (wait[0] in ids or wait[1].casefold() == name.casefold()):
                waits_on[at] = other
                break
    order: list[int] = []
    left = list(range(len(tabs)))
    while left:
        ready = next((at for at in left if all(waiter in order for waiter, on in waits_on.items() if on == at)),
                     left[0])
        order.append(ready)
        left.remove(ready)
    return order


def _interrupted(content: object) -> bool:
    """Claude Code's user row for an Esc: every text it holds starts INTERRUPTED, and no image (T6-m9)."""
    if isinstance(content, str):
        return content.startswith(INTERRUPTED)
    parts = [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []
    texts = [part.get('text') for part in parts if part.get('type') == 'text']
    return (bool(texts) and all(isinstance(text, str) and text.startswith(INTERRUPTED) for text in texts)
            and not any(part.get('type') == 'image' for part in parts))


def _typed_prompt(raw: bytes) -> datetime | None | bool:
    """A transcript line's typed prompt time; None when the line is one but its time cannot be read; False when the
    line is no typed prompt: not a user row, a subagent's, a tool result, harness text (isMeta, an Esc's INTERRUPTED
    row: T6-m9) or a compaction."""
    try:
        row = json.loads(raw)
    except ValueError:
        return False
    message = row.get('message') if isinstance(row, dict) else None
    if (not isinstance(row, dict) or row.get('type') != 'user' or not isinstance(message, dict)
            or any(row.get(flag) is True for flag in ('isSidechain', 'isMeta', 'isCompactSummary'))
            or 'toolUseResult' in row):
        return False
    content = message.get('content')
    parts = [part.get('type') for part in content if isinstance(part, dict)] if isinstance(content, list) else []
    if _interrupted(content):
        return False
    typed = (bool(content.strip()) if isinstance(content, str)
             else bool({'text', 'image'} & set(parts)) and 'tool_result' not in parts)
    return _parse_moment(row.get('timestamp')) if typed else False


def _last_prompt(transcript: Path) -> datetime | None:
    """When the user last typed a prompt in this transcript, from its last TRANSCRIPT_TAIL bytes; None when not
    known (none in the tail with a readable time, the file unreadable). A turn's own rows (tool results, the closing
    reply) come after its prompt, so a note written in that turn is newer than it; file times say nothing. A typed row
    whose time cannot be read is passed over (T6-m10): the prompt before it is earlier still, so a note older than
    that one is older than the last prompt too."""
    try:
        with open(transcript, 'rb') as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - TRANSCRIPT_TAIL))
            tail = handle.read()
    except OSError:
        return None
    end = len(tail)
    while end > 0:
        hit = tail.rfind(b'"user"', 0, end)
        if hit < 0:
            return None
        start = tail.rfind(b'\n', 0, hit) + 1
        stop = tail.find(b'\n', hit)
        found = _typed_prompt(tail[start:len(tail) if stop < 0 else stop])
        if isinstance(found, datetime):
            return found
        end = start
    return None


def _context(transcript: Path) -> int | None:
    try:
        found = read_last_request(transcript)
    except (OSError, RequestNotInTail):
        return None
    return found[1] if found is not None else None


def _source_facts(config: Path, name: str, ids: tuple[str, ...], status: str | None) -> SourceFacts:
    paths = [path for path in (find_transcript(config, sid) for sid in ids) if path is not None]
    newest = max(paths, key=lambda path: path.stat().st_mtime, default=None)
    handoff = _handoff(config, ids)
    note = Path(handoff).stat() if handoff is not None else None
    prompted = _last_prompt(newest) if newest is not None else None
    return SourceFacts(name, status, newest.stat().st_size if newest is not None else None, handoff,
                       note.st_size if note is not None else None,
                       note is not None and prompted is not None and note.st_mtime < prompted.timestamp(),
                       _context(newest) if newest is not None else None)


def read_facts(plan: MergePlan, env: Mapping[str, str], directory: Directory) -> PlanFacts:
    """The facts the dry run shows beside the plan (spec M1 2, M8, M9), for every source resolved, running or
    closed. `directory`: the one the plan was made from, so tabs and readiness agree. Reads only."""
    config = config_root(env)
    root = plan.caller.root
    running = {row.session_id: row.status for row in directory.running}
    files = load_session_files(root)
    tabs: list[tuple[str, tuple[str, ...], tuple[str, str] | None]] = []
    for who in plan.tabs:
        file = files.get(who.session_id)
        ids = tuple(dict.fromkeys([who.session_id, *(file.former_ids if file is not None else ())]))
        wait = file.waiting if file is not None else None
        tabs.append((who.name, ids, (wait.on_id or '', wait.on_name or '') if wait is not None else None))
    sources = tuple(_source_facts(config, name, ids, next(
        (running[directory.aliases.get(sid, sid)] for sid in ids if directory.aliases.get(sid, sid) in running),
        None)) for name, ids, _ in (tabs[at] for at in _close_order(tabs)))
    mine, _ = _mine(plan.caller, files)
    return PlanFacts(sources, mine.note if mine is not None else None, _script_path(config),
                     (root / FILES_DIR / 'backup').as_posix())


def _kb(size: int | None) -> str:
    return 'none' if size is None else f'{-(-size // 1024)} KB'


def _names(plan: MergePlan) -> dict[str, str]:
    """Sessions row (str) -> the party's name, for the counts."""
    return {str(plan.target_id): plan.target_name, **{str(source.session_id): source.who.name
                                                       for source in plan.sources}}


def _diff(plan: MergePlan) -> list[str]:
    """Each file change as a unified diff, line ends normalized (a CRLF file's text keeps CRLF in the plan)."""
    lines: list[str] = []
    for change in plan.files.changes:
        try:
            shown = change.path.relative_to(change.repository).as_posix()
        except ValueError:
            shown = change.path.as_posix()
        lines += difflib.unified_diff(change.before.splitlines(), change.after.splitlines(), shown, shown,
                                      lineterm='')
    return lines


def first_prompt(plan: MergePlan, facts: PlanFacts) -> list[str]:
    """The prompt for the merged session's fresh window (spec M8): its row, the sources' stored lines, its backlog,
    their handoff notes, then go. Apply prints it again (task 9)."""
    run = f'python "{facts.script}"'
    sources = [source.who.name for source in plan.sources] or plan.already_merged
    notes = [f'{source.handoff} ({source.name})' for source in facts.sources if source.handoff]
    return [f'You are {plan.new_name}, merged from {", ".join(sources)}.',
            f'1. Read your row: {run} list',
            f"2. Read each source's stored note, wait, stuck lines and set-aside jobs: {run} merge --check",
            f'3. Read your backlog: {run} backlog',
            f"4. Read the sources' handoff notes: {'; '.join(notes)}" if notes else '4. No source left a handoff note.',
            f'5. Then: {run} go --entry j<id>, the job you take']


def _tabs(plan: MergePlan, facts: PlanFacts) -> list[str]:
    lines: list[str] = []
    for source in facts.sources:
        if source.status is not None:
            lines.append(TAB.format(name=source.name, status=source.status))
        if source.handoff is None:
            lines.append(NO_HANDOFF.format(name=source.name))
        elif source.handoff_old:
            lines.append(OLD_HANDOFF.format(name=source.name))
    if plan.tabs:  # j169 R1: the mod reopens closed sessions in every project, at the PC or away
        lines.append(PAUSE_REOPEN.format(names=', '.join(who.name for who in plan.tabs)))
    return lines


def render_plan(plan: MergePlan, facts: PlanFacts) -> list[str]:
    """The dry run (spec M1 1-8): readiness, tabs, database, role, files, prompts, first window, snapshot and plan
    id; its last line LAST_LINE, or NO_PLAN when refused."""
    def block(header: str, body: list[str]) -> list[str]:
        return [header, *(f'  {line}' for line in body)] if body else [header, NONE]

    names = _names(plan)
    lines = [REFUSED, *(f'  {refusal}' for refusal in plan.refusals)] if plan.refusals else [READY]
    if plan.refusals and (not plan.target_id or not plan.new_name):  # no target or no name: nothing below holds one
        return [*lines, _no_plan(plan)]
    if plan.already_merged:
        lines.append(f'  {ALREADY.format(names=", ".join(plan.already_merged))}')
    lines += block('tabs:', _tabs(plan, facts))
    counts = [f'counts before: {names.get(row, row)}: '
              + ', '.join(f'{origin} {count}' for origin, count in found.items()) for row, found in plan.counts.items()]
    lines += block('database:', [*plan.reference_lines, *counts])
    role = [f'{plan.target_name}: {facts.target_note or "(no note)"}',
            *(f'{source.who.name}: {source.record.get("note") or "(no note)"}' for source in plan.sources),
            f'merged note: {plan.note or "(no note)"}'] if plan.target_name else []
    lines += block('role:', role)
    lines += block('same name in another tool:', plan.same_names) if plan.same_names else []
    lines += block('files:', [*_diff(plan), *(EMPTIED.format(space=space) for space in plan.files.emptied),
                              *plan.files.kept, *plan.files.mentions,
                              *not_tracked_lines(plan.caller.root, not_tracked(plan.files.changes))])
    lines += block('prompts:', plan.files.prompts)
    window = [ADVICE.format(new=plan.new_name or plan.target_name), CONTINUE,
              *(SIZES.format(name=source.name, transcript=_kb(source.transcript_bytes),
                             handoff=_kb(source.handoff_bytes))
              + (CONTEXT.format(k=round(source.context / 1000)) if source.context is not None else '')
              for source in facts.sources)]
    lines += block('first window:', window) + ['  first prompt:', *(f'    {line}' for line in first_prompt(plan, facts))]
    rerun = plan.already_merged and not plan.sources  # Rev 2.1: pre-images of files still to write, no db copy
    lines.append((SNAPSHOT_RERUN if rerun else SNAPSHOT).format(folder=facts.backup, target=plan.target_id))
    if plan.refusals:
        return [*lines, _no_plan(plan)]
    return [*lines, f'plan {plan.plan_id}', LAST_LINE.format(plan=plan.plan_id)]


def _no_plan(plan: MergePlan) -> str:
    """A refused plan's last line (j238 fix 5): no id apply would refuse, so none leaks into a summary."""
    closing = {CLOSE_FIRST.format(name=who.name) for who in plan.tabs}
    reasons = ([CLOSE_REASON] if closing & set(plan.refusals) else []) + (
        [OTHER_REASON if closing & set(plan.refusals) else REFUSED_REASON] if set(plan.refusals) - closing else [])
    return NO_PLAN.format(reason=' and '.join(reasons))


def run_merge(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`merge`: fold closed sessions into the calling one. Dry run by default: prints the plan, exit 0 when nothing
    refuses, else 1 (the refusals printed, none raised). --apply: sessions.py sends it to apply_merge (task 9, a
    higher part). --check: run_merge_check (reads only).
    --check with a merge's own words: exit 2 naming the first (the parser lets them through)."""
    if args.check:
        given = (('--from', args.sources), ('--name', args.name), ('--note', args.note), ('--space', args.space))
        flag = next((flag for flag, value in given if value is not None), None)
        if flag is not None:
            print(CHECK_ALONE.format(flag=flag))
            return 2
    if args.check:
        return run_merge_check(root, env, now)
    caller = _session_caller(root, env, writes=False)
    directory = build_directory(config_root(env), env, now, state_of=process_state, caller=caller)
    plan = plan_merge(caller, env, now, list(args.sources), args.name, args.note, args.space, directory)
    from sessions_merge_apply import snapshot_refusals  # call time: it imports this file
    plan.refusals += snapshot_refusals(plan)
    print('\n'.join(render_plan(plan, read_facts(plan, env, directory))))
    return 1 if plan.refusals else 0
