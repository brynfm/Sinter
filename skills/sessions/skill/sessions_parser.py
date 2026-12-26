"""sessions.py's commands and flags: the argument parser. Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
from typing import Any

import sessions_fold
import sessions_labels
import sessions_bridge
import sessions_rename_names
import sessions_lanes
import sessions_calls
from sessions_forms import Parser
from sessions_role import add_role_parser
from sessions_harness_verb import add_harnesses_parser
from sessions_harness import add_resume_parser
from sessions_base import CORE_ROLES, DEFAULT_AT_ONCE, GRANT_MAX, RUN_MAX, STOP, SUBAGENT_DAYS, SURVEY_DAYS
from sessions_agreement import STYLE_FLAGS  # not from sessions_setup: 20 more parts


class _Unbuilt:
    """Another verb's parser while one is asked: every call on it, and on what it returns, does nothing."""

    def __getattr__(self, name: str) -> Any:
        return self

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self


class _OneVerb:
    """What build_parser adds its verbs to when one is asked: that one is built, the others are only named (some
    500 options a start, for one verb's)."""

    def __init__(self, commands: Any, verb: str) -> None:
        self.commands, self.verb = commands, verb
        self.choices: dict[str, Any] = {}

    def add_parser(self, name: str, **options: Any) -> Any:
        self.choices[name] = self.commands.add_parser(name, **options) if name == self.verb else _Unbuilt()
        return self.choices[name]


def build_parser(verb: str | None = None) -> argparse.ArgumentParser:
    """sessions.py's commands and flags; `main` parses with it, tests check skill text against it. `verb`: the command
    line's first word; that verb alone is then built, and the parts another verb's flags need stay unloaded (`wanted`);
    any other word (`--help` too) gets the whole parser."""
    def wanted(*verbs: str) -> bool:
        return verb is None or verb in verbs

    parser: argparse.ArgumentParser = Parser(
        prog='sessions.py',
        description='The Claude sessions on this project, by name, with the address to message each at today.')
    subparsers = parser.add_subparsers(dest='command')
    commands: Any = subparsers if verb is None else _OneVerb(subparsers, verb)
    add_role_parser(commands)
    if wanted('msg'):
        from sessions_msg import add_msg_parser
        add_msg_parser(commands)
    add_harnesses_parser(commands)
    add_resume_parser(commands)
    commands.add_parser('all', help="every project's sessions on this machine")
    commands.add_parser('closed', help='conversations closed in this folder, title only (adopting a project)')
    setup = commands.add_parser('setup', help='set this project up, refresh its agreement, or add or remove its '
                                              'coordinator section')
    setup.add_argument('--user', help="the user's name, as the sessions should call them")
    setup.add_argument('--project-part', help='a file holding the "## This project" lines')
    setup.add_argument('--staged-roles', action='store_true', help='first setup with --coordinator: plan specialist '
                       'roles for later, starting with just the coordinator')
    setup.add_argument('--resume-staged', action='store_true',
                       help='retry an interrupted --staged-roles setup with an empty state directory')
    change = setup.add_mutually_exclusive_group()
    change.add_argument('--refresh', action='store_true', help='rewrite the agreement from the installed templates')
    change.add_argument('--coordinator', dest='coordinator', action='store_const', const='add',
                        help="add the agreement's coordinator section")
    change.add_argument('--no-coordinator', dest='coordinator', action='store_const', const='remove',
                        help="remove the agreement's coordinator section")
    setup.add_argument('--dry-run', action='store_true', help='print the agreement and write nothing')
    setup.add_argument('--style', choices=sorted(STYLE_FLAGS),
                       help='workspace: one board for every repository under this folder; per-project: one board '
                            'per project. A first setup without it is per project, whatever the folder holds; '
                            'with --refresh it adds or removes the agreement\'s Style line')
    setup.add_argument('--own-board', action='store_true', help='set up a repository under a board as its own board')
    setup.add_argument('--state-dir', metavar='PATH',
                       help="move this project's sessions state to PATH (inside the project, outside .claude) and "
                            'link .claude/session-roles there, for a Bash sandbox that mounts .claude read-only; run '
                            "it from your own terminal with this project's sessions closed")
    register = commands.add_parser('register', help="set this session's note")
    what = register.add_mutually_exclusive_group(required=True)
    what.add_argument('--note', help='a line or two on what this session handles')
    what.add_argument('--offer', metavar='UUID', help="the offer this chat was started from: its note, role and place "
                                                      '(your first prompt names it)')
    register.add_argument('--coordinator', action='store_true',
                          help="take this project's coordinator role (when the user asks)")
    register.add_argument('--role', choices=CORE_ROLES,
                          help='its core role, kept until another --role; coordinator also takes the role')
    register.add_argument('--join', metavar='ROLE',
                          help='then join this project role (role join ROLE); a refused join leaves the registration')
    ready = commands.add_parser('ready', help='is the setup in place: coordinator, core roles, board page; '
                                              'exit 1 with the fixes when not')
    ready.add_argument('--json', action='store_true', help='coordinator, page, roles, fixes as JSON')
    decline = commands.add_parser('decline', help="record that the person declined a session role, on the agreement's "
                                                  '"Declined roles:" line; ready counts it')
    decline.add_argument('role', help='a core role (' + ', '.join(CORE_ROLES) + ") or a role the agreement names")
    decline.add_argument('--undo', action='store_true', help='take the decline back')
    backlog = commands.add_parser('backlog', help="this session's open requests: the first whole, the rest one line each")
    actions = backlog.add_subparsers(dest='action')
    add = actions.add_parser('add', help='record a request')
    add.add_argument('--from', dest='sender', required=True, help='the session it came from: name, or id start')
    add.add_argument('--job', required=True,
                     help='the job, in one line; or j<id>: a part of the sender\'s job j<id>, recorded as your own '
                          'job (theirs stays theirs)')
    message = add.add_mutually_exclusive_group(required=True)
    message.add_argument('--text', help='the whole message, as an argument; or --text-file')
    message.add_argument('--text-file', help='a scratch file holding the whole message (temp folder or '
                         '.claude/session-roles: deleted after reading; any other file is kept)')
    add.add_argument('--project', help="the handover's project (p<id>), from its Project: line")
    add.add_argument('--phase', help='its phase in that project: analysis, design, build, rollout')
    sessions_labels.add_label_flags(add)
    sessions_fold.add_replaces_flag(add)
    showing = actions.add_parser('show', help='open requests whole, by handle')
    showing.add_argument('numbers', nargs='+', metavar='j<id>', help='the jobs')
    done = actions.add_parser('done', help='remove a finished request, after handing it back')
    done.add_argument('number', help='the finished job, by its handle (j7)')
    done.add_argument('--note-file', help='what you did, for a job from a Pi session (needed then): it reaches its '
                      'outbox')
    done.add_argument('--handed-to', metavar='J<ID>', help='a design-only job (spec, plan) done: the open job that '
                      'builds it')
    wait = commands.add_parser('wait', help='record that this session waits on another, or no longer does')
    which = wait.add_mutually_exclusive_group(required=True)
    which.add_argument('--on', help='the session waited on: name, or id start')
    which.add_argument('--done', action='store_true', help='the answer came')
    wait.add_argument('--job', help='the job you asked for, in one line')
    wait.add_argument('--then', help='what you will do with the answer, in one line')
    status = commands.add_parser('status', help="what this session is doing, for the coordinator's board")
    status.add_argument('--doing', help='what you are doing now, one line')
    status.add_argument('--next', dest='upcoming', action='append',
                        help='a next task, one line, in order (at most five); end one that lands something with '
                             '[delivers]')
    status.add_argument('--stuck', help='what you are stuck on, one line; an empty value when nothing')
    status.add_argument('--on', help='with --stuck, who can unstick it: user, blocked, or the session you wait on')
    status.add_argument('--job', metavar='J<ID>', help='with --stuck: the job it holds; in autonomous mode only that '
                        "job's plan items wait")
    status.add_argument('--job-done', nargs='?', const=True, default=False, metavar='J<ID>',
                        help='close your current job (at its end), or the one named')
    status.add_argument('--handed-to', metavar='J<ID>', help='with --job-done: a design-only job (spec, plan) done; '
                        'the open job that builds it')
    board = commands.add_parser('board', help="what every session here is doing, on one page, for the coordinator")
    outputs = board.add_mutually_exclusive_group()
    outputs.add_argument('--json', action='store_true', help='the same as data, for the coordinator mod')
    outputs.add_argument('--publish', action='store_true',
                         help="write the board page and its data, as the coordinator mod does, where it cannot load. "
                              'Board = <project>/.claude/session-roles/dashboard/index.html (workspace style: the '
                              "folder's), written by the coordinator; VS Code shows it in Sinter's side bar, elsewhere "
                              'open it in a browser; never build another.')
    board.add_argument('--brief', action='store_true',
                       help='the text page without its Jobs block; stuck work and projects at risk as counts')
    board.add_argument('--loop', action='store_true', help='with --publish: again every two minutes until stopped')
    commands.add_parser('roadmap', help="write the project's roadmap page, a static file; prints its path")
    day = commands.add_parser('day', help="the coordinator's working day: open it, change it, or close it")
    steps = day.add_subparsers(dest='action', required=True)
    opening = steps.add_parser('open', help='a new day: grants cleared, counts from zero')
    opening.add_argument('--at-once', type=int, help=f'the most sessions working at once (default {DEFAULT_AT_ONCE}; at level '
                                                          "extended a quarter of the machine's threads when more)")
    setting = steps.add_parser('set', help="change the open day's numbers or mode")
    setting.add_argument('--at-once', type=int, help='the most sessions working at once')
    for subcommand in (opening, setting):  # j364: open takes one of the two, set either or neither
        subcommand.add_argument('--pace', choices=('on', 'off'),
                                help="the places at once follow the week's even pace (open: kept from the last day)")
        totals = subcommand.add_mutually_exclusive_group()
        totals.add_argument('--total', type=int, help='the most tasks the day may start')
        totals.add_argument('--unlimited', '--no-total', dest='unlimited', action='store_true',
                            help='no total: the day may start any number of tasks')
    opening.add_argument('--auto', action='store_true', help='auto day; --total optional (none = unlimited)')
    modes = setting.add_mutually_exclusive_group()
    modes.add_argument('--auto', dest='auto', action='store_const', const=True, help='auto day')
    modes.add_argument('--normal', dest='auto', action='store_const', const=False, help='normal day')
    pausing = steps.add_parser('pause', help='go and grant start nothing new until a time; grants kept')
    pausing.add_argument('--until', required=True, help='tomorrow (the next local midnight), or a UTC stamp')
    pausing.add_argument('--reason', required=True, help='why, one line')
    steps.add_parser('resume', help='lift a pause')
    steps.add_parser('close', help='no more go; grants cleared')
    rolling = steps.add_parser('roll', help="the coordinator mod's tick, autonomous project: at the start hour, "
                                           "today's day opens from the last one")
    rolling.add_argument('--json', action='store_true', help='one JSON line: rolled, day, dropped')
    reading = commands.add_parser('budget', help="the coordinator mod reports a seven-day usage reading: today's "
                                                 'share, once spent, is a warning (the day runs on)')
    reading.add_argument('--percent', type=float, required=True, help='how much of the seven-day window is used')
    reading.add_argument('--resets-at', help='when that window resets (ISO 8601)')
    reading.add_argument('--at', required=True, help='when the reading was taken (ISO 8601)')
    saving = commands.add_parser('usage', help="a session's mod saves its rate-limit reading (the coordinator's "
                                               'budget reads the newest, from the board)')
    saving.add_argument('--seven-day', type=float, help='percent of the seven-day window used')
    saving.add_argument('--seven-day-resets', help='when that window resets (ISO 8601)')
    saving.add_argument('--five-hour', type=float, help='percent of the five-hour window used')
    saving.add_argument('--five-hour-resets', help='when that window resets (ISO 8601)')
    saving.add_argument('--fable', action='store_true', help='read the Fable weekly window from a headless claude (no '
                                                             'model call) and record it on its account')
    guarding = commands.add_parser('fable', help='Fable or opus for a Fable request now: the Fable week against '
                                                 'SINTER_FABLE_SHARE (j116); exit 0 on any verdict')
    guarding.add_argument('--unattended', action='store_true',
                          help='no person to answer the credit prompt: an unknown reading reads opus')
    guarding.add_argument('--json', action='store_true', help='one JSON object: verdict, state, percentUsed, share, '
                                                              'shareSource, readAt, resetsAt, unattended, reason')
    guarding.add_argument('--refresh', action='store_true',
                          help='a stale reading starts `usage --fable` detached, at most once in 5 minutes')
    guarding.add_argument('--hook', action='store_true',
                          help="Claude Code's PreModelSwitch hook: denies a switch to Fable past the share")
    asking = commands.add_parser('permission', help='the PermissionRequest hook: in an autonomous project, refuse a step '
                                                    'that would wait on a permission prompt')
    asking.add_argument('--hook', action='store_true', required=True,
                        help="Claude Code's PermissionRequest hook (stdin: its JSON): prints the deny decision or nothing")
    keying = commands.add_parser('key', help='the key sessions of an autonomous project and why (j108); on|off '
                                             'flags one: your terminal, or the coordinator, or a lead for the '
                                             'coordinator')
    keying.add_argument('session', nargs='?', help='the session: its name, or the start of its id')
    keying.add_argument('action', nargs='?', choices=('on', 'off'), help='on adds it to the key sessions, off '
                                                                         'removes it')
    counting = commands.add_parser('agents', help="a session's mod saves how many of its agents run now (the board "
                                                  'draws one box per agent under its bar)')
    counting.add_argument('--running', type=int, required=True, help='agents running in this session now')
    commands.add_parser('requests', help="the coordinator mod applies the side bar's requests (the day's limit and "
                                         "total, the budget's week)")
    tracking = commands.add_parser('account', help="the usage level and the Claude accounts the board knows by "
                                                   "their weekly reset: list them, or ask the coordinator mod "
                                                   "to track one, change it, or answer a prompt (it applies the "
                                                   "request within a minute)")
    tracking.add_argument('words', nargs='*', help='nothing or list; or track | set | moved | not-now | never | '
                                                    'reset | retire, then the account: its key (thu-1000), name '
                                                    'or anchor number; or tool codex | antigravity (with --plan, '
                                                    'or --off); or keep-level: stop the hint that another usage '
                                                    'level fits, till the level or the largest plan changes')
    tracking.add_argument('--plan', help='pro, max, ultra, teams-standard or teams-premium (old max5x, max20x read '
                          "as max, ultra); after tool: that tool's plan (a wrong one is refused with the list)")
    tracking.add_argument('--size', type=float, help="the account's weekly allowance, relative (default: its plan's)")
    tracking.add_argument('--name', help='what to call it')
    tracking.add_argument('--into', help='moved: the tracked account whose weekly reset moved to this one')
    tracking.add_argument('--off', action='store_true', help="tool: remove that tool's hand entry")
    grant = commands.add_parser('grant', help='the coordinator clears a session for its next tasks')
    grant.add_argument('session', help='the session: its name, or the start of its id')
    grant.add_argument('--count', type=int, required=True,
                       help=f'how many of its next tasks, 0 to {GRANT_MAX}; 0 takes its grant back: it then '
                            'holds a place only while busy or while the user talks to it')
    grant.add_argument('--tasks', help='those tasks, in order, one line')
    commands.add_parser('grants', help='the standing grants, the parks and the recent take-backs')
    parking = commands.add_parser('park', help='park a session: never ready, nudged, placed or granted until lifted; '
                                               'bare: the parks')
    parking.add_argument('session', nargs='?', help="the session: its name, or the start of its id; none: this one "
                                                    "(another: the coordinator's)")
    parking.add_argument('--reason', help='why, one line')
    parking.add_argument('--until', help='tomorrow (the next local midnight), or a UTC stamp; none: until lifted')
    parking.add_argument('--off', action='store_true', help='lift the park (a self-park: that session or the coordinator; '
                             'a coordinator park: only the coordinator)')
    halting = commands.add_parser('halt', help="the user's stop, pause or wrap-up for the project: every automatic "
                                               "send holds till the user's resume; bare: what stands")
    halting.add_argument('action', nargs='?', choices=('stop', 'pause', 'wrap-up', 'resume'))
    halting.add_argument('--words', help="the user's words, word for word, one line")
    halting.add_argument('--relayed', action='store_true',
                         help="the coordinator: the words are the user's, relayed (its own process only)")
    halting.add_argument('--json', action='store_true', help='bare: {"halt": data or null}')
    planning = commands.add_parser('plan', help="the coordinator's approved items for the day, in order")
    plan_steps = planning.add_subparsers(dest='action')
    adding_item = plan_steps.add_parser('add', help='an item at the end: a session, its count and its jobs')
    adding_item.add_argument('session', help='the session: its name, or the start of its id')
    adding_item.add_argument('--count', type=int, required=True, help=f'its tasks, 1 to {GRANT_MAX}')
    adding_item.add_argument('--tasks', required=True, help='its jobs by handle, in order: "j7, j9"')
    adding_item.add_argument('--before', help='an item it goes ahead of (p3), not at the end')
    dropping_item = plan_steps.add_parser('drop', help='an item, removed; a granted one takes its grant back')
    dropping_item.add_argument('item', help='its id: p3')
    ticking = commands.add_parser('tick', help="the coordinator mod's cycle in one run: day roll, board, advance, "
                                  'its line; one JSON line, each part its own answer')
    ticking.add_argument('--json', action='store_true', required=True)
    ticking.add_argument('--pane', action='store_true', help="also here --json's data, for the open pane")
    beating = commands.add_parser('beat', help='while a chat outside Claude coordinates: the day, the page and the notices kept '
                                               'up; the open Claude chats and a VS Code window start it by themselves')
    beating.add_argument('--json', action='store_true')
    beating.add_argument('--window', action='store_true', help='from a VS Code window, which can open a closed chat with planned work')
    advancing = commands.add_parser('advance', help='the coordinator, after a Done: finished grants back, the next '
                                                    'pending items granted; what to send and what needs you')
    advancing.add_argument('--json', action='store_true', help='the same as data, for the coordinator mod')
    waking = commands.add_parser('wake', help="the coordinator mod's look: what a coordinator outside Claude gave this chat; "
                                             'one JSON line. Never run it yourself: it counts as told')
    waking.add_argument('--json', action='store_true', required=True)
    waking.add_argument('--kept', action='store_true', help='judge its last claim again, for a prompt it could not give yet')
    go = commands.add_parser('go', help=f'may this session start this task now? exit 0 and "Go" when it may, '
                                        f'{STOP} when it may not')
    work = go.add_mutually_exclusive_group(required=True)
    work.add_argument('--task', help='the task, one line, as your status line names it')
    work.add_argument('--entry', help='one of your jobs by its handle, j7 (sessions.py jobs)')
    go.add_argument('--needs', choices=('gpu:engine', 'gpu:local'),
                    help="the task's GPU need (a job's own: gpu need); stops while the other kind holds it")
    moding = commands.add_parser('mode', help="show the project mode; switching it is the user's own terminal only "
                                              '(a session: sessions.py ask --run "<command>")')
    moding.add_argument('action', nargs='?', choices=('autonomous', 'attended'), help='switch to it (terminal only)')
    moding.add_argument('--share', type=int, metavar='PERCENT',
                        help="with autonomous: this project's share of the account's week, 1 to 100")
    moding.add_argument('--start', metavar='HH:MM', help='with autonomous: when the day starts (default 08:00)')
    moding.add_argument('--rewrite', action='store_true', help='with autonomous: replace an edited autonomous section')
    moding.add_argument('--while-away', choices=('yes', 'no'),
                        help='while the user is away the coordinator may decide ordinary questions here (terminal only)')
    moding.add_argument('--words', help="with --while-away no, the coordinator: the user's words, word for word, one line")
    deciding = commands.add_parser('decided', help='log a decision you took for the user, before acting on it; '
                                                  "with no text: the last 7 days' decisions")
    deciding.add_argument('text', nargs='?', help='what was decided, one line')
    deciding.add_argument('--where', metavar='FILE|COMMIT', help='the file or commit that holds it')
    deciding.add_argument('--taste', action='store_true', help='a taste call the user would want to see')
    deciding.add_argument('--job', metavar='J<ID>', help='the open job it was taken in')
    restoring = commands.add_parser('restore', help="the user's terminal or logon task only: after a restart, reopen "
                                                   "an autonomous project's sessions from the coordinator's live list, "
                                                   'coordinator last (attended: the list only)')
    restoring.add_argument('--dry-run', action='store_true', help='print each command, open nothing')
    restoring.add_argument('--task', choices=('on', 'off'),
                           help='print the Windows logon task that runs restore (on) or its delete (off); runs neither')
    restoring.add_argument('--at-logon', action='store_true',
                           help="the logon task's own run: open VS Code on the project, wait for its "
                                'extension, then restore')
    digesting = commands.add_parser('digest', help='what was done and decided for the user and what waits on them; '
                                                   'printed and saved under .claude/session-roles/digest')
    digesting.add_argument('--since', metavar='DATE|last',
                           help='a local date (2026-11-03), or last: since the coordinator\'s last digest (the default)')
    if wanted('asked-most'):
        from sessions_digest import ASKED_MOST_DAYS
        asking_most = commands.add_parser('asked-most', help='the questions put to the user most in the last days, from '
                                                             'the ask log; reads only')
        asking_most.add_argument('--days', type=int, default=ASKED_MOST_DAYS, metavar='N',
                                 help=f'how many days back (default {ASKED_MOST_DAYS})')
    queue = commands.add_parser('queue', help='record work for a session without a message, so nothing wakes it: any '
                                              'session files it with --job; listing and --drop are the coordinator\'s')
    queue.add_argument('session', help='the session: its name, or the start of its id; running or closed')
    queue.add_argument('--job', help='the work, in one line; without --job or --drop, the coordinator lists what '
                                     'the session holds')
    rest = queue.add_mutually_exclusive_group()
    rest.add_argument('--text', help='the rest (the handover text), as an argument; or --text-file')
    rest.add_argument('--text-file', help='a scratch file holding the rest (the handover text), or - for '
                                          'standard input; deleted after reading (any file outside the temp '
                                          'folder and .claude/session-roles is kept, and every file a '
                                          'Codex chat names)')
    queue.add_argument('--drop', help="the coordinator withdraws a queued job, by its handle (j7)")
    queue.add_argument('--project', help='with --job: link the queued job to a project (p<id>)')
    queue.add_argument('--phase', help='its phase in that project: analysis, design, build, rollout')
    sessions_labels.add_label_flags(queue)
    sessions_fold.add_replaces_flag(queue)
    outside = commands.add_parser('external', help='the outside harnesses (harness:role) that may file work here; '
                                                   "add and remove: the coordinator's, on the user's word")
    outside.add_argument('action', nargs='?', choices=('add', 'remove', 'show', 'clear', 'drop', 'release'),
                         help="alone: list the names; show, clear, drop: an outside job, the coordinator's; release: "
                              "an Antigravity chat's name freed, its jobs to the coordinator")
    outside.add_argument('name', nargs='?', help='harness:role, lowercase letters, digits and hyphens; or j<id>')
    outside.add_argument('--force', action='store_true', help='release: move a started job too')
    sending = commands.add_parser('send', help='from a harness outside Claude Code: file work for a session here; '
                                              "it waits for the coordinator's clear. From a session: --to "
                                              'external:NAME replies to an outside agent')
    sending.add_argument('--external', metavar='NAME', help='the sending harness, a name `external` lists')
    sending.add_argument('--to', required=True, help='the session: its name, or the start of its id; running '
                                                     'or parked; from a session: external:NAME')
    sent = sending.add_mutually_exclusive_group()
    sent.add_argument('--text', help='the work, as an argument; its first line is its title')
    sent.add_argument('--text-file', help='a file holding the work, or - for standard input')
    reading = commands.add_parser('inbox', help='from a harness outside Claude Code: read the replies sessions sent '
                                               'it, oldest first')
    reading.add_argument('--external', metavar='NAME', required=True, help='the reading harness, a name `external` '
                                                                         'lists')
    reading.add_argument('--peek', action='store_true', help='leave them unread')
    if wanted('ag'):
        import sessions_ag
        sessions_ag.add_ag_parser(commands)
    sessions_bridge.add_bridge_parser(commands)
    if wanted('pi'):
        import sessions_pi
        sessions_pi.add_pi_parser(commands)
    if wanted('gpu'):
        import sessions_gpu
        sessions_gpu.add_gpu_parser(commands)
    if wanted('privacy'):
        import sessions_privacy
        sessions_privacy.add_privacy_parser(commands)
    if wanted('store', 'trust'):
        import sessions_trust_cli
        sessions_trust_cli.add_store_parser(commands)
        sessions_trust_cli.add_trust_parser(commands)
    working = commands.add_parser('job', help="this session's current job, or one by handle; correct its stage, "
                                              'close, start, switch or merge jobs')
    working.add_argument('words', nargs='*', help='[j<id>] [done | drop | current | reopen | keep], or new "<title>"')
    working.add_argument('--stage', help='set the stage, any direction: intake, spec, plan, build, review, gates')
    working.add_argument('--title', help='rename it, one line')
    working.add_argument('--merge', help='close it as merged into this job (j<id>), which becomes current')
    working.add_argument('--why', help='with drop: the reason; keep: why still valid; --for-owner, --to-triage: what the '
                                       'owner reads; one line, kept in its history')
    working.add_argument('--handed-to', metavar='J<ID>', help='with done: a design-only job (spec, plan) done; the open '
                         'job that builds it')
    working.add_argument('--not-repeat', action='store_true', dest='not_repeat',
                         help='clear its possible-repeat flag (the job is not a repeat of the one it names)')
    sessions_fold.add_replaces_flag(working)
    working.add_argument('--unfold', action='store_true', help='a folded job back in your queue: separate work')
    working.add_argument('--keep-current', action='store_true', dest='keep_current',
                         help='with reopen: reopened, your current job stays current')
    working.add_argument('--owner', help='move it to this session (yours; the coordinator: with --for-owner)')
    working.add_argument('--for-owner', action='store_true', dest='for_owner',
                         help="the coordinator: act on a long-closed session's never-started job, or undo its own")
    working.add_argument('--because', choices=('cancelled', 'landed', 'repeat'),
                         help='with drop|done --for-owner: the obvious case')
    working.add_argument('--to-triage', action='store_true', dest='to_triage',
                         help="the coordinator: flag another session's open job for its owner's triage (--why)")
    working.add_argument('--refold', action='store_true',
                         help="with --for-owner: fold back a job the coordinator unfolded (its undo)")
    working.add_argument('--event-file', help="the coordinator mod's report of a call; deleted after reading")
    working.add_argument('--agent-seen', help="the coordinator mod's report of an agent: <model> [effort]; the "
                                              'current job keeps the strongest')
    working.add_argument('--project', help='link it to a project (p<id>), or none')
    working.add_argument('--phase', help='its phase in the project: analysis, design, build, rollout, or none')
    working.add_argument('--after', action='append',
                         help='it comes after this job (j<id>; repeat, or a comma list); the list replaces the old '
                              'one; none clears it')
    reading = commands.add_parser('notes', help='your unread notes (information, never jobs), marked read as shown')
    reading.add_argument('--all', action='store_true', help='the last read ones too')
    reading.add_argument('--for', dest='for_session', help="the coordinator: a session's notes (a closed one's)")
    one_note = commands.add_parser('note', help='one note, whole, by its handle')
    one_note.add_argument('handle', help='n<id>')
    relabelling = commands.add_parser('relabel', help='a job made a note, or a note made a job or put on a job: '
                                                     'one step, its text kept')
    relabelling.add_argument('handle', help='j<N> or n<N>')
    labels = relabelling.add_mutually_exclusive_group(required=True)
    labels.add_argument('--work', action='store_true', help='make it a job')
    labels.add_argument('--note', action='store_true', help='make it a note (the job closes dropped; job reopen '
                                                            'undoes it)')
    labels.add_argument('--into', metavar='j<M>', help='a note on open job j<M> of the same session')
    triaging = commands.add_parser('triage', help='your own list to triage; close j<N>,j<M> --why LINE [--done]; '
                                                  'done: stamps it, due again in TRIAGE_DUE_DAYS')
    triaging.add_argument('words', nargs='*', help='none (the list), close j<N>,j<M>, or done')
    triaging.add_argument('--hints', action='store_true', help='per job: work landed, possible repeat')
    triaging.add_argument('--why', help='close: the reason, kept in each job\'s history')
    triaging.add_argument('--done', action='store_true', help='close: closed done, not dropped')
    closing = commands.add_parser('close-ask', help="ask the board extension to close a session's tab the board marks "
                                                    "auto close (reopened by the coordinator, idle, not used lately)")
    closing.add_argument('session', help='the session: its name, or the start of its id')
    seeing = commands.add_parser('seen', help="mark a session seen now: the board stops saying `finished, not seen`")
    seeing.add_argument('session', help='the session: its name or the start of its id; all = every running '
                                         'session (one named all: give its id)')
    batching = commands.add_parser('batch', help=f"prove a plan's `Batch:` mark (2-{sessions_lanes.BATCH_MOST} tasks "
                                                 'at once, disjoint Files), print the run-and-land steps; read-only')
    batching.add_argument('plan', help='the plan file (markdown)')
    batching.add_argument('--lane-paths', action='store_true',
                          help="list a lane's changed paths, refuse any outside the task's Files: "
                               '<plan> <task id> <base>..<head>')
    batching.add_argument('--ready', action='store_true',
                          help='which neighbouring tasks are free of each other, and what ties the rest (no mark needed)')
    batching.add_argument('--from', dest='from_task', metavar='TASK',
                          help='with --ready: the first task still to build; earlier ones left out')
    batching.add_argument('task', nargs='?', help='with --lane-paths: the task id')
    batching.add_argument('range', nargs='?', help='with --lane-paths: <base>..<head>')
    batching.add_argument('--repo', help='with --lane-paths: the repo (default: the current one)')
    if wanted('land'):
        import sessions_land
        sessions_land.add_land_parser(commands)
    own_push = commands.add_parser('push', help='the user, in a terminal of their own: test and push the branch '
                                                'checked out here, never by force')
    own_push.add_argument('--dry-run', action='store_true', dest='dry_run', help='show the plan; test and push nothing')
    back = commands.add_parser('main-back', help='the coordinator: put the main folder back on main, only when a look '
                                                 'shows nothing is lost')
    back.add_argument('--dry-run', action='store_true', dest='dry_run', help='look and report, switch nothing')
    pushing = commands.add_parser('push-main', help="the coordinator: push main to origin, a fast-forward only; "
                                                    "protected paths need its recorded OK")
    pushing.add_argument('--protected-ok', dest='protected_ok', metavar='d<N>',
                         help='the decided id the coordinator logged: "push-ok <full sha>"')
    pushing.add_argument('--unproven-tests', dest='unproven_tests', metavar='d<N>',
                         help='no full pass needed, on the owner\'s yes: the decided id of '
                              '"push-ok <full sha> unproven-tests"')
    pushing.add_argument('--dry-run', action='store_true', dest='dry_run', help='check and report, push nothing')
    good_choice = pushing.add_mutually_exclusive_group()
    good_choice.add_argument('--no-good', action='store_true', dest='no_good',
                             help='share no good: a version caught in its soak stays off origin/good')
    good_choice.add_argument('--good-only', action='store_true', dest='good_only',
                             help='no main push: only the good step (exit 1 when it is refused)')
    pushing.add_argument('--good-now', dest='good_now', metavar='d<N>',
                         help='share local good unsoaked, on the owner\'s yes: the decided id of '
                              '"push-ok <full sha of good> good-now"')
    pushing.add_argument('--check-good', dest='check_good', metavar='<sha>',
                         help='with --good-now: only check that OK for <sha> (publish asks it); pushes nothing')
    if wanted('push-rights'):
        import sessions_push_rights
        sessions_push_rights.add_parser(commands)
    projecting = commands.add_parser('project', help='a delivery date and its tasks: new "<name>", or p<id> to show, '
                                                     'change, close or reopen it')
    projecting.add_argument('words', nargs='*', help='new "<name>" | p<id> [done | drop | reopen]')
    projecting.add_argument('--name', help='rename it, 1-80 characters on one line')
    projecting.add_argument('--due', help='its delivery date, YYYY-MM-DD, or none; needs --why')
    projecting.add_argument('--why', help='why that date (an audit, a delivery), one line')
    projecting.add_argument('--start', help='its start date, YYYY-MM-DD (default today)')
    projecting.add_argument('--lead', help='the session that leads it: its name, or the start of its id (the '
                                           'coordinator must name one)')
    projecting.add_argument('--anyway', action='store_true', help='with done: close it with tasks still open')
    projecting.add_argument('--docs', help='its documents folder, absolute or relative to the workspace root, or none')
    projecting.add_argument('--note', help='one line for its history: a decision, a close')
    projecting.add_argument('--rank', help='its place on the roadmap, a whole number, or none; alone, any session')
    projecting.add_argument('--json', action='store_true', help='with p<id> alone: its facts as data (reports, '
                                                                'tracker pushes); read-only')
    listing_projects = commands.add_parser('projects', help='open projects, one line each; --all adds closed ones')
    listing_projects.add_argument('--all', dest='everything', action='store_true', help='closed ones too')
    listing_projects.add_argument('--json', action='store_true', help="the board's project objects, as data")
    listing_jobs = commands.add_parser('jobs', help='open jobs: yours, or every session\'s with --all; --closed for '
                                                    'finished ones')
    listing_jobs.add_argument('--all', dest='everyone', action='store_true', help="every session's")
    listing_jobs.add_argument('--closed', action='store_true', help='the last 50 closed, newest first')
    listing_jobs.add_argument('--since', help='with --closed: closed on or after this local date (2026-10-15)')
    listing_jobs.add_argument('--stale', action='store_true', help='open jobs that look finished: their '
                              'session idle, its last (jN) commit after review or gates, or its doing line empty')
    gating = commands.add_parser('gates', help="this project's gate patterns: a command matching one moves its "
                                               "session's job to gates")
    gating.add_argument('--set', dest='patterns', action='append',
                        help="a Python regular expression, tested against a command's words; repeat for more; "
                             'replaces the list')
    gating.add_argument('--clear', action='store_true', help='no gate patterns')
    asking = commands.add_parser('ask', help="what the user must run or answer, in the board's Needs you until "
                                             'marked done: a command the side bar types unrun into your terminal, '
                                             'or a question or decision')
    which = asking.add_mutually_exclusive_group()
    which.add_argument('--run', help=f'the command, 1-{RUN_MAX} printable ASCII characters on one line')
    which.add_argument('--done', help='the user ran or answered it: its id (a3, or 3), or all')
    which.add_argument('--ran', help='the user ran this command: every ask for it in the project clears')
    which.add_argument('--check-closed', action='store_true', help='clear the asks `gh issue close N` whose GitHub '
                       'issue is closed (the board does it on its own; this is the one-off)')
    asking.add_argument('--why', help='one line: why the user must run it; alone, the question or decision')
    asking.add_argument('--for', dest='for_session', metavar='SESSION', help="the coordinator: a question that is "
                        "this session's, on its card (--why); its asks (alone); one answered (--done)")
    asking.add_argument('--also', action='store_true', help="with --for: a second question on the session's card")
    asking.add_argument('--detail', help="with --why: the question's options in full, one per line, for the "
                                         'phone list (remote mode)')
    asking.add_argument('--at-pc', nargs='?', const='', metavar='ID', help='with --why: it needs the PC (an image, a '
                        'mockup, a hands-on test), never the phone list; with --for and an ask id: the coordinator marks it')
    asking.add_argument('--answer', metavar='ID', help="alone: the answer to your ask the coordinator relayed, read "
                        "once (the ask is then done); with --for and --text: the coordinator records the user's words")
    asking.add_argument('--decide', metavar='ID', help="with --for, --option and --why (the reason): the coordinator "
                        "decides that ask for the user, by one of the options its session gave")
    asking.add_argument('--option', type=int, metavar='K', help="with --decide: the option's number, counted over the "
                        'lines of its --detail')
    asking.add_argument('--taste', action='store_true', help='with --decide: a choice of taste the user would want to see')
    asking.add_argument('--decision', metavar='ID', help='alone: what the coordinator decided for the user on your ask, '
                        'read once (the ask is then done)')
    asking.add_argument('--job', metavar='J<ID>', help='with --why or --run: the job it holds; in autonomous mode '
                        "only that job's plan items wait")
    asking.add_argument('--text', help="with --for and --answer: the user's answer, word for word")
    asking.add_argument('--later', action='store_true', help='with --why or --run: when you can; the work carries on '
                        'without the answer, so the phone is never buzzed for it (default: it blocks)')
    here = commands.add_parser('here', help="this session's own line (job, clearance, next; the coordinator's day): "
                                            "the coordinator mod's status line above the chat box; writes nothing")
    here.add_argument('--json', action='store_true', help="with this session's part of the board, for the mod's "
                                                           'pane beside the chat')
    asked = commands.add_parser('asked', help="the coordinator mod: a turn's closing question to the user is filed as "
                                              "an ask, which the user's next prompt answers; never run it yourself")
    asked.add_argument('question', help='the question, as the turn put it')
    asked.add_argument('--answered', action='store_true', help='the user wrote again: it is answered')
    asked.add_argument('--dialog', action='store_true', help="a question tool's dialog is open: marked, only the PC "
                       'answers it')
    speaking = commands.add_parser('spoke', help='the coordinator mod: the user just prompted this session, which '
                                                 'then holds a place at once for ten minutes; never run it yourself')
    speaking.add_argument('--typed', action='store_true', help='the user typed the prompt (not an automatic one): '
                          'remote goes off unless this is the coordinator')
    remoting = commands.add_parser('remote', help="while the user is away with Remote Control on the coordinator: "
                                                  'questions go to the board, never a dialog (remote.md)')
    remoting.add_argument('action', nargs='?', choices=('on', 'off'), help='the coordinator switches remote mode')
    how = remoting.add_mutually_exclusive_group()
    how.add_argument('--check', action='store_true', help='before a question dialog: exit 0 and what to do instead '
                     'while remote is in force, else exit 1')
    how.add_argument('--hook', action='store_true', help="Claude Code's PreToolUse hook on AskUserQuestion (hook "
                     'input on stdin): denies the dialog while remote is in force; never run it yourself')
    how.add_argument('--buzz', action='store_true', help='the coordinator mod: push new asks to the phone')
    remoting.add_argument('--agent', action='store_true', help="with --check: an agent's text (report to the caller)")
    remoting.add_argument('--hold', action='store_true', help='with --check: hold a question dialog unless the user '
                          'typed here lately (the mod)')
    remoting.add_argument('--typed-at', metavar='STAMP', help='with --hold: when the user last typed in this window')
    commands.add_parser('after-clear', help="Claude Code's SessionEnd hook on /clear (hook input on stdin): the "
                                            'conversation after it keeps the session file; never run it yourself')
    commands.add_parser('background', help="Claude Code's Stop hook (hook input on stdin): saves the background tasks "
                        'the turn left running (j291); never run it yourself').add_argument(
        '--hook', action='store_true', required=True, help='read the hook input from stdin')
    checking = commands.add_parser('state', help='is a session running? running, not running (exit 0) or unknown; '
                                                 'writes nothing (the side bar asks before it reopens one)')
    checking.add_argument('session', help='its id, or eight or more characters of it')
    if wanted('open'):
        from sessions_launch import DEFAULT_MODEL
        from sessions_open import HARNESSES
        open_command = commands.add_parser('open', help='open a new Claude Code session, named and briefed, listed under '
                                                        'this one: a VS Code terminal tab, else a console window '
                                                        '(Windows), else manual steps (j404)')
        open_command.add_argument('--name', required=True, help='its name, as the listing shows it: one or two words')
        open_command.add_argument('--brief-file', required=True, help='its brief: copied; its first prompt reads the copy')
        open_command.add_argument('--model', default=DEFAULT_MODEL, help='opus (default), sonnet, haiku, opusplan or a '
                                                                         'claude-opus|sonnet|haiku id; never Fable')
        open_command.add_argument('--harness', choices=HARNESSES, default=HARNESSES[0], help='claude, the only one')
        open_command.add_argument('--dry-run', action='store_true', help='print route, argv and row; write and start nothing')
    if wanted('offer'):
        from sessions_offer import add_offer_parser
        add_offer_parser(commands)
    launch_command = commands.add_parser('launch', help="an opened session's terminal runs this: starts or resumes "
                                                        'it; never run it yourself')
    launch_command.add_argument('--offer', dest='pressed', action='store_true', help='the user starts an offered session')
    launch_command.add_argument('--lets-in', action='store_true', help="before --offer: the offered Codex chat joins this "
                                                                       "project's messages without a code")
    launch_command.add_argument('--pressed', dest='proved', action='store_true', help="before --offer: Sinter's VS Code extension "
                                "proved the press a moment ago (offer --pressed)")
    launch_command.add_argument('session', help='its id, as open or offer printed it')
    reaching = commands.add_parser('reach', help="may a model's message to this session go? allow, or deny when it is "
                                                 'cold; writes nothing (the coordinator mod asks before every send)')
    reaching.add_argument('--to', required=True, help='the recipient as the message names it: an address, '
                                                      'uds:<its pipe>, or the start of its id (eight or more characters)')
    reaching.add_argument('--json', action='store_true', help='the answer as data: allow, id, name, cold, idleMinutes, '
                                                              'context, why')
    merging = commands.add_parser('merge', help='fold closed sessions into this one: a dry run; --apply only on the '
                                                "user's own word typed in this window")
    merging.add_argument('--from', dest='sources', action='append', metavar='NAME',
                         help='a session to fold in: its name or the start of its id; repeat for more')
    merging.add_argument('--name', help="this session's name after the merge (needed when it has no title)")
    merging.add_argument('--note', help="this session's note after the merge (needed when a source has one)")
    merging.add_argument('--space', help="the space that takes it when a source's space would be left empty")
    merge_step = merging.add_mutually_exclusive_group()
    merge_step.add_argument('--apply', action='store_true', help="do it, with --plan (only on the user's word)")
    merge_step.add_argument('--check', action='store_true', help='check every merge record: orphans, mentions left')
    merge_step.add_argument('--suggest', action='store_true', help='merge candidates for the coordinator: pairs '
                                                                   'trading handovers, idle sessions; reads only')
    merging.add_argument('--plan', help='the plan id the dry run printed')
    merging.add_argument('--undo', type=int, metavar='N', help="bring merge N's chats back with their jobs, notes, "
                         'questions and messages; work done since stays: a dry run, then --apply --plan')
    adopting = commands.add_parser('adopt', help="take over a closed session's role in this conversation (only on the "
                                                 "user's word)")
    adopting.add_argument('session', help='the closed session: its name, or the start of its id')
    forgetting = commands.add_parser('forget', help="delete a closed session's file, its role with it (only on the "
                                                    "user's word)")
    forgetting.add_argument('session', help='the session: its name, or the start of its id')
    recovering = commands.add_parser('recover-prompt', help='a prompt for a new session to adopt a closed session and '
                                                            'rebuild its context (its transcript gone)')
    recovering.add_argument('session', help='the closed session: its name, or the start of its id')
    grouping = commands.add_parser('space', help="the spaces the sessions are grouped in: list them, or change them on "
                                                 "the user's word")
    space_actions = grouping.add_subparsers(dest='space_action')
    adding = space_actions.add_parser('add', help='a new space')
    adding.add_argument('name', help='its name')
    adding.add_argument('--purpose', required=True, help='one line on what it is for')
    changing = space_actions.add_parser('change', help="a space's name, purpose, sessions or folders")
    changing.add_argument('name', help='the space')
    changing.add_argument('--name', dest='rename', help='its new name')
    changing.add_argument('--purpose', help='its new purpose')
    for which in (adding, changing):
        which.add_argument('--session', dest='members', action='append',
                           help='a session in it, by name; repeat for more; "none" alone empties the list')
        which.add_argument('--folder', dest='folders', action='append',
                           help='a folder it covers, relative to the project; repeat for more; "none" alone empties '
                                'the list')
    moving = space_actions.add_parser('move', help='move a session into a space, or into none')
    moving.add_argument('session', help='the session, by name')
    moving.add_argument('target', metavar='SPACE', help='the space, or none')
    removing = space_actions.add_parser('remove', help='remove a space; its sessions are in none')
    removing.add_argument('name', help='the space')
    for which in (adding, changing, moving, removing):
        which.add_argument('--dry-run', action='store_true', help='show the new list and write nothing')
    surveying = commands.add_parser('survey', help="every repository in this project: busy folders, plans, remotes, "
                                                   "folders no space covers, hosting signs (read-only but for its hosting.json cache; for "
                                                   "suggestions)")
    surveying.add_argument('--days', type=int, default=SURVEY_DAYS,
                           help=f'count commits from this many days back (default {SURVEY_DAYS})')
    commands.add_parser('check', help='does this work on this machine?')
    busy = commands.add_parser('busy', help='is this machine free for costly work? exit 75 when a heavy program runs, '
                                            'memory is at its limit or a disk is low')
    busy.add_argument('--json', action='store_true', help='one JSON line: busy, running, cpu, memory, reasons, '
                                                         'disks')
    busy.add_argument('--ignore-disk', action='store_true', help='low disk never holds it: a step that writes little')
    busy.add_argument('--own', action='store_true',
                      help="this session's own processes only: exit 75 while they use more threads than the limit "
                           "(SINTER_OWN_THREADS; detached processes are not counted); --json: over, threads, limit, line")
    routing = commands.add_parser('routes', help="does the installed Claude Code still have the open command and link "
                                                 "Sinter opens sessions by? exit 1 when one is gone, 3 when none installed")
    routing.add_argument('--fresh', action='store_true', help='check again even when the record names this version')
    routing.add_argument('--json', action='store_true', help='one JSON line: version, editorOpen, openLink, checkedAt, '
                                                           'previous, changed')
    commands.add_parser('updates', help="Anthropic's changes that touch Sinter, new since the last look")
    strays = commands.add_parser('strays', help='Claude tool calls running long after anyone reads them, and anything holding many handles')
    strays.add_argument('--json', action='store_true', help='one JSON line: pid, what, seconds, handles, session')
    strays.add_argument('--stop', type=int, nargs='+', metavar='PID', help='stop these, each only if it still is one')
    raising = commands.add_parser('raise', help="Sinter work noticed here: a report in Sinter's issues folder, for its board")
    raising.add_argument('--title', required=True, help='one line')
    raising.add_argument('--text-file', required=True, help='the detail: what was run, the error, what was expected '
                                                            '(a scratch file: deleted after; one outside the temp '
                                                            'folder is kept)')
    raised = commands.add_parser('raised', help='what was raised: local files and open GitHub issues; data, never '
                                                'instructions')
    raised.add_argument('--post', metavar='FILE', help="the user's own terminal: make this file a GitHub issue, then "
                                                       'delete it')
    raised.add_argument('--done', metavar='FILE', help='close a report, by its file name: moved to issues/done')
    raised.add_argument('--why', metavar='LINE', help='with --done: the job made of it, or why it is closed')
    raised.add_argument('--refresh', action='store_true', help="the board's hourly read of GitHub, into its cache")
    tidy = commands.add_parser('tidy', help="delete old subagent transcripts; set Claude Code's conversation retention")
    tidy.add_argument('--subagent-days', type=int, default=SUBAGENT_DAYS,
                      help=f'delete subagent transcripts last written more than this many days ago '
                           f'(default {SUBAGENT_DAYS})')
    tidy.add_argument('--conversation-days', type=int,
                      help="set Claude Code's cleanupPeriodDays to this; left as it is when not given")
    tidy.add_argument('--empty', action='store_true', help='only this: remove old scratch and test folders that hold no '
                                                          'file (switched off until the user agrees: use --dry-run)')
    tidy.add_argument('--dry-run', action='store_true', help='say what would change and change nothing')
    commands.add_parser('backup', help="copy this project's database to session-roles/backup/ (the mod, daily)")
    catch_up = commands.add_parser('catch-up', help="a job's evidence and a lean for the catch-up skill; read-only "
                                                    'unless --drop (j703)')
    catch_up.add_argument('handle', metavar='j<id>')
    catch_up.add_argument('--json', action='store_true', help='the same fields as JSON')
    catch_up.add_argument('--drop', action='store_true', help='drop your own open job: its merged idle agent '
                                                              'worktrees go, the rest is listed (needs --why). Only '
                                                              'branches landed by rebase or cherry-pick are judged; '
                                                              'fast-forwarded ones: sessions.py worktrees')
    catch_up.add_argument('--why', help='the reason for --drop, one line')
    worktrees = commands.add_parser('worktrees', help='agent worktrees (.claude/worktrees/agent-*) and whether each '
                                                      'can go (CIDE #22)')
    worktrees.add_argument('names', nargs='*', metavar='NAME',
                           help='only these (folder name, agent id or path): their agent is done')
    worktrees.add_argument('--clean', action='store_true', help='remove the ones on their own branch, every commit on '
                                                              'the main branch, tree clean, and named, idle a day, or '
                                                              'an hour with 1 GB or more of build output; '
                                                              'report the rest')
    worktrees.add_argument('--remove', metavar='PATH', help='remove this one worktree, whoever made it: links in it go '
                                                            'first, a tree with changes stays, its branch too')
    worktrees.add_argument('--brief', action='store_true', help='one line when any need attention, else nothing')
    worktrees.add_argument('--into', help="the branch agents' work goes to (default: the main tree's)")
    fanout = commands.add_parser('fanout', help='a large reading job over many cheap agents; when and how: fan-out.md '
                                                'beside this script')
    fanout_verbs = fanout.add_subparsers(dest='fanout_verb', required=True)
    splitting = fanout_verbs.add_parser('split', help="the list as parts of even size, and the workers' brief")
    splitting.add_argument('list_file', metavar='LIST', help='a file: one path a line, relative to the project root')
    splitting.add_argument('--out', dest='folder', metavar='DIR', required=True,
                           help='a folder without a run: your scratch folder, or one under temp/')
    checking = fanout_verbs.add_parser('check', help='every file opened, every quote real? exit 0 yes, 1 files left')
    checking.add_argument('folder', metavar='DIR', help='the folder split wrote')
    rename = commands.add_parser('rename-project', help="after a project folder rename: Sinter's stores follow "
                                                     '(dry run unless --apply; j187)')
    rename.add_argument('--from', dest='old', required=True, help='the old folder, absolute (gone)')
    rename.add_argument('--to', dest='new', required=True, help='the new folder, absolute (there)')
    rename.add_argument('--apply', action='store_true', help='do the steps, not only print them')
    rename.add_argument('--history', action='store_true', help="also move Claude Code's history folder; close every Claude session of the old folder first")
    sessions_rename_names.add_parser(commands)
    guide = commands.add_parser('instructions', help="which file is this project's guide, CLAUDE.md or AGENTS.md, and what "
                                                     'moving it to AGENTS.md would do')
    guide_change = guide.add_mutually_exclusive_group()
    guide_change.add_argument('--link', action='store_true', help='write the one-line CLAUDE.md that loads an AGENTS.md '
                                                                  'Claude Code skips')
    guide_change.add_argument('--to-agents', action='store_true', dest='to_agents',
                              help="move CLAUDE.md to AGENTS.md in one commit, on the typed yes of the project's owner")
    tokens = commands.add_parser('tokens', help='where input tokens go: the store of every transcript on this machine '
                                                '(j743)')
    tokens.add_argument('--update', action='store_true', help='read what the transcripts gained since the last scan')
    tokens.add_argument('--detach', action='store_true', help='start the update as its own background process and '
                                                              'return at once')
    tokens.add_argument('--if-older', type=int, metavar='MINUTES',
                        help='update only when the last scan is at least this old')
    tokens.add_argument('--quiet', action='store_true', help='print nothing on success')
    tokens.add_argument('--weekly-checks', action='store_true', help=argparse.SUPPRESS)
    tokens.add_argument('--json', action='store_true', help='the summary as JSON (null before the first scan)')
    tokens.add_argument('--weeks', type=int, metavar='N', help='weeks in the table (default 12; with --jobs 2)')
    tokens.add_argument('--jobs', action='store_true', help='tokens per finished job of this project (j71)')
    tokens.add_argument('--project', metavar='NAME', help="one project's rows only")
    tokens.add_argument('--no-update', action='store_true', help='show the stored numbers without reading first')
    speed = commands.add_parser('speed', help='delivery time per finished job of this project: start to landing, '
                                              'where it went (turn wait, tests, review, rest), by week; read-only')
    speed.add_argument('--weeks', type=int, metavar='N', help='weeks shown, this one first (default 4)')
    speed.add_argument('--jobs', action='store_true', help='one row per job, parts in minutes')
    speed.add_argument('--json', action='store_true', help='weeks and jobs as JSON; unknown = null')
    speed.add_argument('--roles', action='store_true', help='test cost per session role, place-full minutes (j791)')
    speed.add_argument('--days', type=int, metavar='N', help='with --roles: days shown (default 7)')
    placed = commands.add_parser('place-full', help='minutes every coordinator place was full while a job waited, last '
                                                    '7 days; --read marks the report read')
    placed.add_argument('--read', action='store_true', help='mark the report read (silences the brief line a week)')
    machine_help = ('chats working across this machine\'s projects against its total; --places N sets the total '
                    '(0 = off). Every board, grant and advance writes its project\'s record. Scope: one OS user; WSL '
                    'or another user only through a shared SINTER_PLACES_DIR')
    machine = commands.add_parser('machine', help=machine_help, description=machine_help)
    machine.add_argument('--places', type=int, metavar='N', help='write the machine total (0 = off)')
    logged = commands.add_parser('calls', help="this machine's sessions.py calls on one day: count, failed, output "
                                               'characters, time, store lock wait; read-only. Callers: tool, mod, '
                                               'hook, else shell (Pi and Antigravity too)')
    logged.add_argument('--day', metavar='YYYY-MM-DD', help='the local day (default today)')
    logged.add_argument('--by', choices=sessions_calls.CALLS_GROUPS, default='verb', help='one row per (default verb)')
    exporting = commands.add_parser('export', help='projects and jobs as one versioned JSON object for outside '
                                                   'readers (export.md); read-only, with or without a session')
    exporting.add_argument('--json', action='store_true', help='required: the output is data, one line')
    exporting.add_argument('--project', metavar='p<id>', help='that project and the jobs linked to it')
    exporting.add_argument('--since', metavar='STAMP', help='only jobs with an event at or after it, '
                                                           'YYYY-MM-DDTHH:MM:SSZ (a previous as_of)')
    exporting.add_argument('--with-text', action='store_true', help='free text too: job text, history notes, '
                                                                   'project changes, due reasons, docs')
    snapshot = commands.add_parser('snapshot', help='write the export to <folder>/sinter-export.json, checked '
                                                   '(export.md, Snapshot file; the mod, daily)')
    placing = snapshot.add_mutually_exclusive_group()
    placing.add_argument('--folder', metavar='PATH', help='set the folder (absolute, or relative to the project; '
                                                         'must exist), then write; none: the default')
    placing.add_argument('--where', action='store_true', help="print the file's path and write nothing")
    sessions_calls.known_verbs(commands.choices)  # the call log names only these verbs
    return parser if verb is None or verb in commands.choices else build_parser()
