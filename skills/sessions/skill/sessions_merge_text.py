"""merge's dry-run text and the command (j219, spec 2026-11-30 M1 dry run, M8): the plan in the spec's order 1-8, the
first prompt, and `merge`'s entry point. Reads only: the plan and the facts beside it (tabs, transcripts, handoff
notes, the reopen setting). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import dataclasses
import difflib
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sessions_base import config_root, FILES_DIR, find_transcript, process_state
from sessions_files import load_session_files
from sessions_agreement import _script_path
from sessions_directory import build_directory, _mine, _session_caller
from sessions_mode import AUTONOMOUS, read_mode
from sessions_board import away_of
from sessions_merge import _handoff, MergePlan, plan_merge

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
SNAPSHOT = ('snapshot: --apply first copies the database to {folder}/pre-merge-{target}-<stamp>.db and each file it '
            'changes to {folder}/pre-merge-{target}-<stamp>/ (the copy may be a moment older than the merged state)')
LAST_LINE = "--apply --plan {plan} only on the user's own word typed in this window."
NOT_BUILT = 'merge {flag}: not built yet'
NEEDS_FROM = 'merge needs --from NAME (repeat for more), unless --check'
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
    handoff_old: bool  # written before its transcript's last write


@dataclasses.dataclass(frozen=True)
class PlanFacts:
    sources: tuple[SourceFacts, ...]  # the plan's tabs (every source resolved), in close order
    target_note: str | None  # the target's note now
    reopens: bool  # the project reopens closed sessions: autonomous, or the board's reopenAttended (away)
    script: str  # sessions.py's path, as the agreement names it
    backup: str  # the snapshot folder


def merge_usage(args: argparse.Namespace) -> str | None:
    """The argument rule argparse cannot say (spec M1): --apply with --plan, --plan only with it, --from unless
    --check. The parser's error, else None."""
    if args.apply and not args.plan:
        return NEEDS_PLAN
    if args.plan and not args.apply:
        return PLAN_ALONE
    if not args.check and not args.sources:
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


def _source_facts(config: Path, name: str, ids: tuple[str, ...], status: str | None) -> SourceFacts:
    stats = [path.stat() for path in (find_transcript(config, sid) for sid in ids) if path is not None]
    newest = max(stats, key=lambda stat: stat.st_mtime, default=None)
    handoff = _handoff(config, ids)
    note = Path(handoff).stat() if handoff is not None else None
    return SourceFacts(name, status, newest.st_size if newest is not None else None, handoff,
                       note.st_size if note is not None else None,
                       note is not None and newest is not None and note.st_mtime < newest.st_mtime)


def read_facts(plan: MergePlan, env: Mapping[str, str], now: datetime) -> PlanFacts:
    """The facts the dry run shows beside the plan (spec M1 2, M8, M9), for every source resolved, running or
    closed. Reads only."""
    config = config_root(env)
    root = plan.caller.root
    directory = build_directory(config, env, now, state_of=process_state, caller=plan.caller)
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
    return PlanFacts(sources, mine.note if mine is not None else None,
                     read_mode(root) == AUTONOMOUS or away_of(root, now).away, _script_path(config),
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
            f'5. Then: {run} go']


def _tabs(plan: MergePlan, facts: PlanFacts) -> list[str]:
    lines: list[str] = []
    for source in facts.sources:
        if source.status is not None:
            lines.append(TAB.format(name=source.name, status=source.status))
        if source.handoff is None:
            lines.append(NO_HANDOFF.format(name=source.name))
        elif source.handoff_old:
            lines.append(OLD_HANDOFF.format(name=source.name))
    if facts.reopens and plan.tabs:
        lines.append(PAUSE_REOPEN.format(names=', '.join(who.name for who in plan.tabs)))
    return lines


def render_plan(plan: MergePlan, facts: PlanFacts) -> list[str]:
    """The dry run (spec M1 1-8): readiness, tabs, database, role, files, prompts, first window, snapshot and plan
    id; its last line LAST_LINE."""
    def block(header: str, body: list[str]) -> list[str]:
        return [header, *(f'  {line}' for line in body)] if body else [header, NONE]

    names = _names(plan)
    lines = [REFUSED, *(f'  {refusal}' for refusal in plan.refusals)] if plan.refusals else [READY]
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
    lines += block('files:', [*_diff(plan), *plan.files.mentions])
    lines += block('prompts:', plan.files.prompts)
    window = [ADVICE.format(new=plan.new_name or plan.target_name), CONTINUE,
              *(SIZES.format(name=source.name, transcript=_kb(source.transcript_bytes),
                             handoff=_kb(source.handoff_bytes)) for source in facts.sources)]
    lines += block('first window:', window) + ['  first prompt:', *(f'    {line}' for line in first_prompt(plan, facts))]
    lines += [SNAPSHOT.format(folder=facts.backup, target=plan.target_id), f'plan {plan.plan_id}',
              LAST_LINE.format(plan=plan.plan_id)]
    return lines


def run_merge(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`merge`: fold closed sessions into the calling one. Dry run by default: prints the plan, exit 0 when nothing
    refuses, else 1 (the refusals printed, none raised). --apply (task 9) and --check (task 10): not built yet."""
    if args.apply or args.check:
        print(NOT_BUILT.format(flag='--apply' if args.apply else '--check'))
        return 2
    caller = _session_caller(root, env, writes=False)
    plan = plan_merge(caller, env, now, list(args.sources), args.name, args.note, args.space)
    print('\n'.join(render_plan(plan, read_facts(plan, env, now))))
    return 1 if plan.refusals else 0
