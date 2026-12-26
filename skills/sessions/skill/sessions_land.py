"""land: the command `sessions.py land` (landing-gate spec G5, j208): the usage checks per mode, the exit table, and
`--open` (a batch's record), `--agents` (its lanes' agent ids), `--accept` (main's foreign changes, ruling Q3),
`--close` (the batch's end), `--status`, `--snapshot`; `land <plan> <task>` runs sessions_land_run.land_lane, `--branch`
sessions_land_branch.land_branch (a Pi session's commit, j353 T6). Record
writes run under the landing lock; --status and --snapshot take none and never write.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sessions_base import Refusal
from sessions_batch import _plan_order, _Stop, check_plan
from sessions_files import once_saved
from sessions_land_state import (AGENT_NAME, AGENT_NAME_MOST, NL, BatchRecord, LandError, Lane, batch_line, common_dir,
                                 land_lock, landing_line, lane_branch, lane_tree, main_tree, no_pending, on_batch_ref,
                                 plan_key, read_record, run_git, snapshot, this_batch, write_record)
from sessions_land_run import land_lane, land_power, lane_rules, runner_path
from sessions_worktrees import AGENT_PREFIX

LAND_USAGE = NL.join([
    'Usage: sessions.py land --open <plan.md> <n>',
    '       sessions.py land --agents <plan.md> <n> <task id>=<agent id> ...',
    '       sessions.py land <plan.md> <task id> [--tests on|off]',
    '       sessions.py land --accept <plan.md> <n>',
    '       sessions.py land --close <plan.md> <n> [--given-up <task id>]...',
    '       sessions.py land --snapshot <plan.md> <n>',
    '       sessions.py land --status',
    '       sessions.py land --branch <pi/role|j<N>|worktree-agent-id> --commit <sha> [--protected-ok] [--ok d<N>] '
    '[--tests on|off]'])
MODES = ('open', 'agents', 'accept', 'close', 'snapshot', 'status')
NUMBER = re.compile('[0-9]+')


def add_land_parser(commands: argparse._SubParsersAction) -> None:
    """`land`'s subparser (moved out of sessions.py: past its soft size, review M12)."""
    landing = commands.add_parser('land', help="land a batch's lanes on main one by one, tests per --tests: --open, "
                                               '--agents, <plan> <task>, --accept, --close; --snapshot, --status; '
                                               "--branch: a Pi session's or a worktree branch's commit")
    modes = landing.add_mutually_exclusive_group()
    for flag, what in (('open', 'store the batch record: <plan> <n>'), ('agents', 'name lane agents: <task>=<id> ...'),
                       ('accept', 'take main as it is now'), ('close', 'remove the record'),
                       ('snapshot', "print main's snapshot hex"), ('status', 'print the open batch')):
        modes.add_argument('--' + flag, action='store_true', help=what)
    landing.add_argument('plan', nargs='?', help='the plan file (markdown)')
    landing.add_argument('item', nargs='?', help='the batch number <n>, or the task id')
    landing.add_argument('pairs', nargs='*', help='with --agents: <task id>=<agent id>')
    landing.add_argument('--given-up', action='append', dest='given_up', default=[], metavar='TASK',
                         help='with --close: a lane given up, not landed')
    landing.add_argument('--branch', help="land pi/<role>, j<N>[-slug] or worktree-agent-<id> up to --commit (no batch open)")
    landing.add_argument('--commit', help='with --branch: the full sha of the last commit to land')
    landing.add_argument('--protected-ok', action='store_true', dest='protected_ok',
                         help='with --branch: protected paths allowed, after the owner said yes to each '
                              "(autonomous project: or the coordinator's recorded OK, where its decision allows)")
    landing.add_argument('--ok', help='with a worktree branch: the decided id (d<N>) the coordinator logged for it')
    landing.add_argument('--allow', nargs=3, metavar=('BRANCH', 'SHA', 'HASH'),
                         help="VS Code's alone: the user's press answers a landing's question")
    landing.add_argument('--no', action='store_true', help='with --allow: the user said no')
    landing.add_argument('--pressed', action='store_true', help="with --allow: the user's press started this")
    landing.add_argument('--tests', choices=('on', 'off'),
                         help='with <plan> <task> or --branch: run the tests at landing or not (default: on for pi/ '
                              'branches, else off: the push batch runs the full tier)')


def run_land(folder: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    """`land`: check the words for the mode, then run it in the main tree. Prints one result or one refusal; exit per
    the plan's table: 0 ok, 1 refused, 2 usage or environment, 3 tests could not prove it, 75 hold."""
    mode = next((name for name in MODES if getattr(args, name)), 'lane')
    if args.branch is not None or args.commit is not None or args.protected_ok or args.ok is not None:  # land --branch (j353 T6)
        mode = 'branch' if mode == 'lane' else 'mixed'  # mixed: no form takes both
    if args.allow is not None or args.no or args.pressed:
        import sessions_land_press as land_press  # call time: it sits above this part
        if args.allow is None or mode != 'lane' or args.plan is not None or args.tests is not None or args.given_up:
            print(land_press.FORM)
            return 2
        return land_press.run_pressed(folder, args, env, now)
    number = _usage(mode, args)
    if number is None:
        print(LAND_USAGE)
        return 2
    try:
        main = main_tree(folder)
        if mode in ('lane', 'branch'):
            land_power(main, env, args.branch)  # spec D7: at entry; each route checks again right before its merge
        if mode == 'status':
            print(status_text(main))
            return 0
        if mode == 'branch':
            import sessions_land_branch as branch_land  # call time, both: they sit above this part
            import sessions_land_press as land_press
            once_saved(lambda: land_press.close_over(main, now))  # after the landing, however it ends
            print(NL.join(branch_land.land_branch(main, args.branch, args.commit, env, now, args.protected_ok,
                                                  ok=args.ok, tests=args.tests)))
            for line in branch_land.worktree_lines(main, args.branch, args.commit, env):  # j548: the lock released
                print(line)
            _behind_hint(main, env)
            return 0
        plan = Path(args.plan)
        plan = (plan if plan.is_absolute() else folder / plan).resolve()  # else read against cwd; printed resolved
        if mode == 'open':
            print(open_batch(main, plan, number, now))
        elif mode == 'agents':
            print(set_agents(main, plan, number, list(args.pairs), now))
        elif mode == 'accept':
            print(accept(main, plan, number, now))
        elif mode == 'close':
            print(close_batch(main, plan, number, list(args.given_up), now))
        elif mode == 'snapshot':
            print(snapshot_text(main, plan, number))
        else:
            print(NL.join(land_lane(main, plan, args.item, env, now, tests=args.tests)))
            _behind_hint(main, env)
        return 0
    except LandError as error:
        print(str(error))
        return error.code
    except (_Stop, Refusal) as error:
        print(str(error))
        return 2


def _behind_hint(main: Path, env: Mapping[str, str]) -> None:
    """After a landing in a project with a test map: the one line that tests it after the fact."""
    if not (main / '.claude' / 'tests.json').is_file():
        return
    runner = runner_path(env)
    command = f'python "{runner}" behind' if runner else 'testing.py behind'
    print(f'Next, as a background shell task (it reports back when it ends): {command}')


def _usage(mode: str, args: argparse.Namespace) -> int | None:
    """The batch number the words give (0 where the form has none); None = words the mode does not take."""
    pairs, given_up = list(args.pairs), list(args.given_up)
    if args.tests is not None and mode not in ('lane', 'branch'):
        return None
    if mode in ('status', 'branch'):
        words = args.plan is None and args.item is None and not pairs and not given_up
        return 0 if words and (mode == 'status' or (args.branch is not None and args.commit is not None)) else None
    if mode == 'mixed':
        return None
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


def accept(main: Path, plan: Path, number: int, now: datetime) -> str:
    """`--accept` (ruling Q3): main moved or changed outside landings, and the controller names why in its ledger; the
    record takes main's head and snapshot. Stops for the owner when main is off the batch's branch, no longer holds the
    recorded head (reset or rewritten) or shares a commit with a lane's branch; a pending landing first needs its
    rerun."""
    common = common_dir(main)
    with land_lock(common, f'land --accept {plan} {number}', now):
        record = this_batch(common, plan, number)
        on_batch_ref(main, record)
        if not _is_ancestor(main, record.head, 'HEAD'):
            raise LandError(1, f'Main was reset or rewritten: {record.head} is not an ancestor of HEAD: stop for the '
                               'owner.')
        no_pending(main, plan, record)
        head = _git_line(main, 'rev-parse', '--verify', 'HEAD')
        hex_now = snapshot(main, plan, number, lane_rules(main))
        if (head, hex_now) == (record.head, record.snapshot):
            return f'Batch {number}: nothing to accept.'
        if head != record.head:
            moved = _git_lines(main, 'rev-list', f'{record.head}..HEAD')  # newest first
            for lane in record.lanes:
                tip = _branch_tip(main, lane)
                if tip is None:
                    continue
                theirs = set(_git_lines(main, 'rev-list', f'{record.head}..{tip}'))
                shared = next((sha for sha in moved if sha in theirs), None)
                if shared is not None:  # a cherry-pick has another sha: not seen (spec G5)
                    raise LandError(1, f"Task {lane.task}'s branch and main share {shared} since the batch head (a "
                                       'hand merge, or main merged into the lane): stop for the owner.')
        line = f'Batch {number}: accepted main {record.head} -> {head}; snapshot {record.snapshot} -> {hex_now}'
        record.head, record.snapshot = head, hex_now
        write_record(common, record)
        return line


def close_batch(main: Path, plan: Path, number: int, given_up: list[str], now: datetime) -> str:
    """`--close`: remove the record when each lane is landed (last landing's head on the batch's ref, branch still at
    it), named by --given-up, or has its branch gone (said per lane; its last landing, if any, still on the ref). A
    lane never given an agent never ran: it needs --given-up. Main off the batch's ref stops for the owner. State
    `given-up` is never read: nothing writes it (close removes the record), so the words alone decide."""
    common = common_dir(main)
    with land_lock(common, f'land --close {plan} {number}', now):
        record = this_batch(common, plan, number)
        tasks = [lane.task for lane in record.lanes]
        for task in given_up:
            if task not in tasks:
                raise LandError(2, f'--given-up {task}: Task {task} is not in Batch {number} ({", ".join(tasks)}).')
        on_batch_ref(main, record)
        no_pending(main, plan, record)
        landed = abandoned = 0
        gone: list[str] = []
        for lane in record.lanes:
            if lane.task in given_up:
                abandoned += 1
                continue
            if lane.agent is None and not lane.landings:
                raise LandError(1, f'Task {lane.task} never landed: land it or --given-up {lane.task}.')
            tip = _branch_tip(main, lane)
            if lane.landings and not _is_ancestor(main, lane.landings[-1].head, record.ref):
                raise LandError(1, f"Task {lane.task}'s landing {lane.landings[-1].head} is not on main: stop (git "
                                   'log).')
            if tip is None:  # gone: its landings (if any) are on the ref, checked above
                branch = lane_branch(lane.agent) if lane.agent is not None else '(no agent)'
                gone.append(f'Task {lane.task}: branch {branch} gone; '
                            f'{len(lane.landings)} landings.')
                continue
            if not lane.landings:
                raise LandError(1, f'Task {lane.task} never landed: land it or --given-up {lane.task}.')
            if tip != lane.landings[-1].head:
                raise LandError(1, f"Task {lane.task}'s branch moved past its landing: land it again or --given-up "
                                   f'{lane.task}.')
            landed += 1
        write_record(common, None)
        return NL.join([f'Batch {number} closed: {landed} landed, {abandoned} given up.', *gone])


def _is_ancestor(main: Path, commit: str, of: str) -> bool:
    """`merge-base --is-ancestor`: 0 = is, 1 = is not; any other exit (128: an unknown sha) is git's error -> 2."""
    ran = run_git(main, 'merge-base', '--is-ancestor', commit, of)
    if ran.returncode not in (0, 1):
        raise LandError(2, f'git merge-base --is-ancestor {commit} {of} failed in {main}: '
                           f'{ran.stderr.decode("utf-8", errors="replace").strip()}')
    return ran.returncode == 0


def _branch_tip(main: Path, lane: Lane) -> str | None:
    """The sha the lane's branch points at; None when it has no agent or the branch is gone."""
    if lane.agent is None:
        return None
    ran = run_git(main, 'rev-parse', '--verify', '--quiet', 'refs/heads/' + lane_branch(lane.agent))
    tip = ran.stdout.decode('utf-8', errors='replace').strip()
    return tip if ran.returncode == 0 and tip else None


def _git_lines(main: Path, *args: str) -> list[str]:
    ran = run_git(main, *args)
    if ran.returncode != 0:
        raise LandError(2, f'git {" ".join(args)} failed in {main}: '
                           f'{ran.stderr.decode("utf-8", errors="replace").strip()}')
    return ran.stdout.decode('utf-8', errors='replace').split()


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
    return snapshot(main, plan, number, lane_rules(main))
