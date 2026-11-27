"""land: the command `sessions.py land` (landing-gate spec G5, j208): the usage checks per mode, the exit table, and
`--open` (a batch's record), `--agents` (its lanes' agent ids), `--status`, `--snapshot`. Record writes run under the
landing lock; --status and --snapshot take none and never write.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sessions_base import Refusal
from sessions_batch import _plan_order, _Stop, check_plan
from sessions_land_state import (AGENT_NAME, AGENT_NAME_MOST, NL, BatchRecord, LandError, Lane, batch_line, common_dir,
                                 land_lock, landing_line, lane_branch, lane_tree, main_tree, plan_key, read_record,
                                 run_git, snapshot, this_batch, write_record)
from sessions_lanes import load_lane_rules
from sessions_worktrees import AGENT_PREFIX

LAND_USAGE = NL.join([
    'Usage: sessions.py land --open <plan.md> <n>',
    '       sessions.py land --agents <plan.md> <n> <task id>=<agent id> ...',
    '       sessions.py land <plan.md> <task id>',
    '       sessions.py land --accept <plan.md> <n>',
    '       sessions.py land --close <plan.md> <n> [--given-up <task id>]...',
    '       sessions.py land --snapshot <plan.md> <n>',
    '       sessions.py land --status'])
MODES = ('open', 'agents', 'accept', 'close', 'snapshot', 'status')
UNBUILT = ('accept', 'close', 'lane')  # until T3b (--accept, --close) and T4c (land <plan> <task>)
NUMBER = re.compile('[0-9]+')


def run_land(folder: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    """`land`: check the words for the mode, then run it in the main tree. Prints one result or one refusal; exit per
    the plan's table: 0 ok, 1 refused, 2 usage or environment, 75 hold."""
    mode = next((name for name in MODES if getattr(args, name)), 'lane')
    number = _usage(mode, args)
    if number is None:
        print(LAND_USAGE)
        return 2
    if mode in UNBUILT:
        print(f'{"land <plan> <task>" if mode == "lane" else "land --" + mode}: not built yet.')
        return 2
    try:
        main = main_tree(folder)
        if mode == 'status':
            print(status_text(main))
            return 0
        plan = Path(args.plan)
        plan = (plan if plan.is_absolute() else folder / plan).resolve()  # else read against cwd; printed resolved
        if mode == 'open':
            print(open_batch(main, plan, number, now))
        elif mode == 'agents':
            print(set_agents(main, plan, number, list(args.pairs), now))
        else:
            print(snapshot_text(main, plan, number))
        return 0
    except LandError as error:
        print(str(error))
        return error.code
    except (_Stop, Refusal) as error:
        print(str(error))
        return 2


def _usage(mode: str, args: argparse.Namespace) -> int | None:
    """The batch number the words give (0 where the form has none); None = words the mode does not take."""
    pairs, given_up = list(args.pairs), list(args.given_up)
    if mode == 'status':
        return 0 if args.plan is None and args.item is None and not pairs and not given_up else None
    if args.plan is None or args.item is None:
        return None
    if bool(pairs) != (mode == 'agents') or (given_up and mode != 'close'):
        return None
    if mode == 'lane':
        return 0
    if not NUMBER.fullmatch(args.item) or int(args.item) < 1:
        return None
    return int(args.item)


def open_batch(main: Path, plan: Path, number: int, now: datetime) -> str:
    """`--open`: prove batch `number` (B1-B5 with derived rows) and store its record; the Batch line. The same batch
    already open -> its stored line."""
    common = common_dir(main)
    with land_lock(common, f'land --open {plan} {number}', now):
        checked = check_plan(main, plan)
        if checked.parse_refusals:  # a refused mark has no batch to look up: its refusal says why
            raise LandError(1, NL.join([*checked.parse_refusals, *checked.problems.get(number, [])]))
        batch = next((batch for batch in checked.batches if batch.number == number), None)
        if batch is None:
            raise LandError(2, f'Batch {number} is not in the plan {plan}.')
        record = read_record(common)  # before B1-B5: a landed Create is tracked now, yet the batch is the one open
        if record is not None:
            same = {lane.task for lane in record.lanes} == set(batch.members)
            if (record.plan, record.number) == (plan_key(plan), number) and same:
                return batch_line(record)
            raise LandError(1, f'Batch {record.number} of {record.plan} is open: sessions.py land --status; close it '
                               'first.')
        if checked.problems[number]:
            raise LandError(1, NL.join(checked.problems[number]))
        if checked.test_paths is None:
            raise LandError(1, 'Lanes need a test map: .claude/tests.json is absent.')
        members = list(_plan_order(batch, checked.tasks).members)  # B3 passed: each member has a heading
        symbolic = run_git(main, 'symbolic-ref', '-q', 'HEAD')
        ref = symbolic.stdout.decode('utf-8', errors='replace').strip()
        if symbolic.returncode != 0 or not ref:
            raise LandError(2, 'Main is detached: a batch opens on a branch.')
        head = _git_line(main, 'rev-parse', '--verify', 'HEAD')
        tasks = {task.id: task for task in checked.tasks}
        lanes = [Lane(member, None, sorted({span.path for span in tasks[member].files}), 'open', None, [])
                 for member in members]
        record = BatchRecord(plan_key(plan), number, ref, head, head, snapshot(main, plan, number, checked.rules),
                             lanes)
        write_record(common, record)
        return batch_line(record)


def set_agents(main: Path, plan: Path, number: int, pairs: list[str], now: datetime) -> str:
    """`--agents`: each `<task>=<agent id>` names the agent whose worktree builds that lane; a partial set is allowed.
    Writes only on a change; the agents line."""
    common = common_dir(main)
    with land_lock(common, f'land --agents {plan} {number}', now):
        record = this_batch(common, plan, number)
        given = _pairs(record, pairs)
        changed = False
        for lane in record.lanes:
            agent = given.get(lane.task)
            if agent is None or lane.agent == agent:
                continue
            if lane.agent is not None:
                raise LandError(1, f'Task {lane.task} already has agent {lane.agent}.')
            branch = lane_branch(agent)
            if run_git(main, 'rev-parse', '--verify', '--quiet', 'refs/heads/' + branch).returncode != 0:
                raise LandError(1, f'No branch {branch}: no worktree for this agent (web and chat surfaces make none: '
                                   'run the batch in order).')
            if lane_tree(main, agent) is None:
                raise LandError(1, f'Branch {branch} has no worktree listed.')
        for lane in record.lanes:
            if lane.task in given and lane.agent is None:
                lane.agent = given[lane.task]
                changed = True
        if changed:
            write_record(common, record)
        return batch_line(record) + ''.join(f'; Task {lane.task} -> agent {lane.agent or "none"}'
                                            for lane in record.lanes)


def _pairs(record: BatchRecord, pairs: list[str]) -> dict[str, str]:
    """task -> agent id from the words; a malformed pair, a bad id, an unknown task, a task twice or one id for two
    tasks (given or already set) -> LandError 2."""
    tasks = [lane.task for lane in record.lanes]
    given: dict[str, str] = {}
    for pair in pairs:
        task, equals, agent = pair.partition('=')
        if not equals or not task or not agent or '=' in agent:
            raise LandError(2, f'{pair}: a pair reads <task id>=<agent id>.')
        if not AGENT_NAME.fullmatch(AGENT_PREFIX + agent) or '..' in agent:
            raise LandError(2, f'{pair}: an agent id is 1-{AGENT_NAME_MOST - len(AGENT_PREFIX)} letters, digits, dots, '
                               'dashes or underscores, without ".." (its folder name rule).')
        if task not in tasks:
            raise LandError(2, f'{pair}: Task {task} is not in Batch {record.number} ({", ".join(tasks)}).')
        if task in given:
            raise LandError(2, f'{pair}: Task {task} named twice.')
        given[task] = agent
    for task, agent in given.items():
        others = [other for other, id_ in given.items() if id_ == agent and other != task]
        others += [lane.task for lane in record.lanes if lane.agent == agent and lane.task != task]
        if others:
            raise LandError(2, f'Agent {agent} named for Task {task} and Task {others[0]}: one agent per lane.')
    return given


def _git_line(main: Path, *args: str) -> str:
    ran = run_git(main, *args)
    answer = ran.stdout.decode('utf-8', errors='replace').strip()
    if ran.returncode != 0 or not answer:
        raise LandError(2, f'git {" ".join(args)} failed in {main}: '
                           f'{ran.stderr.decode("utf-8", errors="replace").strip()}')
    return answer


def status_text(main: Path) -> str:
    """`--status`, read-only: the open batch, each lane's agent, state, landings and pending landing."""
    record = read_record(common_dir(main))
    if record is None:
        return 'No open batch.'
    lines = [f'Batch {record.number} of {record.plan}: ref {record.ref}; base {record.base}; head {record.head}; '
             f'snapshot {record.snapshot}']
    for lane in record.lanes:
        pending = '' if lane.pending is None else f'; pending {lane.pending.land_base}..{lane.pending.head}'
        lines.append(f'Task {lane.task}: agent {lane.agent or "none"}; {lane.state}; {len(lane.landings)} landings'
                     + pending)
        lines.extend('  ' + landing_line(lane.task, landing) for landing in lane.landings)
    return NL.join(lines)


def snapshot_text(main: Path, plan: Path, number: int) -> str:
    """`--snapshot`: spec G4's hex for batch `number`'s excludes; no record needed, no lock, no write."""
    try:
        rules = load_lane_rules(main)
    except ValueError as error:
        raise LandError(2, f'.claude/lane-rules.json: {error}') from None
    return snapshot(main, plan, number, rules)
