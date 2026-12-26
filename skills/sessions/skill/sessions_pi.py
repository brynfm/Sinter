"""pi (spec D1-D7, j240): Pi workers' command, its parser and verbs. models: sessions_pi_models. run, status, stop,
report (D2, D3): `pi run` checks the caller and job, then under the start lock the refusals, claims a run id, copies
the brief beside the record, clones the project (sessions_pi_clone), launches the detached runner
(sessions_pi_runner) and keeps the lock until the runner wrote its pid (a run is live from pi run's exit on); the
wait runs in after_command, once sessions.py's command scope has closed and printed the run id. diff, verdict, land,
clean (D6): sessions_pi_land. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import outside_hook_plan as plans
import sessions_pi_onboard
import sessions_pi_runner
import sessions_pi_session_install
import sessions_pi_spend
import sessions_pi_state
import sessions_store as store
import sessions_sender_verbs as sender_verbs  # j325 R16: --brief vs the run's destination
from sessions_ag_rows import OUTSIDE
from sessions_base import TEXT_MAX, Refusal
from sessions_directory import _mine, _session_caller
from sessions_files import _reading, load_session_files
from sessions_handover import _tied_job
from sessions_pi_clone import make_clone, preflight, project_identity, refuse_older_clone, repo_head
from sessions_pi_identity import alias_program
from sessions_pi_job import KILL_SECONDS, kill_tree
from sessions_pi_land import VERDICTS, caller_ids, run_clean, run_diff, run_land, run_verdict, stopper_ids
from sessions_pi_session import add_session_parser, run_session
from sessions_pi_models import (PLAN_ROUTE_UNVERIFIED, add_models_parser, auth_check, native_plan_route,
                                plan_caps_refusal, run_models)
from sessions_pi_private import (REASONS, REFUSED_VERBS, WANTS, _count as _private_count, prepare_private,
                                 refuse_verb, status_lines)
from sessions_pi_store import own_store
from sessions_pi_state import (ENDED_STATES, RUNNER_GONE, RUNS_FOLDER, TIERS, RunView, claim_run, end_run_forced,
                               load_models, read_run, reconcile, runs, start_lock, state_dir,
                               write_record)
from sessions_store import sanitize

RESUME_LIMIT_COUNT = 2  # spec D6: after 2 resumes the dispatcher takes the work back to a Claude agent
WAIT_POLL = 2.0  # spec D2: the waiter polls the record this often (seconds)
START_POLL_SECONDS = 0.1
SETTINGS_KEYS = ('shellPath', 'shellCommandPrefix')
AGENT_FILES = ('SYSTEM.md', 'APPEND_SYSTEM.md', 'AGENTS.override.md', 'AGENTS.md', 'AGENTS.MD', 'CLAUDE.md', 'CLAUDE.MD')

UNKNOWN_MODEL = '{name} is not on the Pi model list (pi models shows it).'
TIER_NOT_TRUSTED = '{name} is not trusted at tier {tier} (its tiers: {tiers}): give this task to a Claude agent.'
PROJECT_NOT_ALLOWED = '{name} sends code to {provider}, and {repo} is not among its projects ({projects}).'
JOB_NOT_YOURS = '{job} is not an open job of yours: pi run takes one (sessions.py jobs lists yours).'
NOT_THIS_PROJECT = '{repo} is not in your project {project}: run pi run from the repository of the job.'
UNCLEAN_IDENTITY = ("The project's git {key} {value!r} is one git would change in a commit (an angle bracket, newline, "
                    'or leading or trailing space or punctuation), so pi land could never match it: fix it, then run '
                    'pi run again.')
GIT_CRUD = ' ,:;<>"\\\''  # git's ident.c crud() (git keeps '.', 'J. Smith Jr.'): stripped from both ends of a name or email (with any control char)
JOB_RUNNING = '{job} has a live Pi run already ({run}): pi status {run} shows it.'
AT_ONCE_FULL = '{name} runs {count} of its {most} at once already ({runs}): wait for one to end (pi status).'
NO_BUDGET = 'models.json has no budget for {provider}: the user sets one from the terminal (pi models budget).'
PI_SETTINGS = "The user's Pi agent folder holds what every worker would load: {found}. Move it out, then run again."
RESUME_LIMIT = '{run} has been resumed {count} times already (limit {limit}): take the work back to a Claude agent.'
RESUME_UNUSABLE = '{run} cannot be resumed: {why}.'
BRIEF_UNREADABLE = 'The brief {path} cannot be read: {detail}.'
NO_SUCH_RUN = 'No Pi run {run} on this machine (pi status lists them).'
NOT_DISPATCHER = '{run} was started by another session: only its dispatcher or the user stops it.'
RUNNER_NOT_STARTED = 'the runner wrote no pid within {seconds} s of its launch'
NOT_STARTED = 'Pi run {run} did not start: {reason}'
STOP_FORCED = 'pi stop --force'
TEST_NEEDED = 'pi run needs --test (the targeted test command the runner runs), unless --private.'
PRIVATE_ONLY = '--want and --out go with --private only.'
TEST_ALIAS = ("--test starts {program}, a Windows app execution alias: its processes leave the run's job (no caps, no "
              "kill at the end). Name the interpreter's real path, e.g. the python.exe that "
              "`{program} -c \"import sys; print(sys.executable)\"` prints.")


def add_pi_parser(commands: argparse._SubParsersAction) -> None:
    """`pi` and its verbs, on sessions.py's command parser."""
    pi = commands.add_parser('pi', help='Pi workers: run, status, stop, report, diff, verdict, land, clean, models')
    verbs = pi.add_subparsers(dest='pi_verb', required=True)
    run = verbs.add_parser('run', help='start a Pi worker on a job of yours, then wait for its end')
    run.add_argument('job', help='j<id>: an open job of yours')
    run.add_argument('--model', required=True, help='a name on the Pi model list')
    run.add_argument('--tier', required=True, choices=TIERS)
    run.add_argument('--brief', required=True, help='the task, a file (copied outside the clone)')
    run.add_argument('--test', help='the targeted test command the runner runs in the clone (never with --private)')
    run.add_argument('--private', metavar='PATH', help='a private run (D23): Pi reads PATH in place, no clone')
    run.add_argument('--want', choices=WANTS, help='with --private: stand-in, headers (.csv, .xlsx) or result')
    run.add_argument('--out', metavar='FOLDER', help='with --private: where the stand-in or headers go')
    run.add_argument('--read-only', action='store_true', help='read, grep, find, ls only')
    run.add_argument('--resume', metavar='RUN', help='the same clone and Pi session as RUN')
    run.add_argument('--no-wait', action='store_true', help='print the run id and return')
    run.add_argument('--keep-up', action='store_true', help="an on-demand local model's server stays up after the run")
    status = verbs.add_parser('status', help='Pi runs on this machine; one in full')
    status.add_argument('run', nargs='?')
    stop = verbs.add_parser('stop', help="end a run (its dispatcher or the user); --force: the user's terminal")
    stop.add_argument('run')
    stop.add_argument('--force', action='store_true')
    report = verbs.add_parser('report', help="a run's report, quoted as outside text")
    report.add_argument('run')
    diff = verbs.add_parser('diff', help="an ended run's commit fetched into the project (refs/pi/RUN), and its diff")
    diff.add_argument('run')
    verdict = verbs.add_parser('verdict', help="the dispatcher's review verdict on an ended run (the track record)")
    verdict.add_argument('run')
    verdict.add_argument('verdict', choices=VERDICTS)
    verdict.add_argument('--note', help='one line kept with the verdict')
    land = verbs.add_parser('land', help="merge an accepted run's branch into the project (the dispatcher)")
    land.add_argument('run')
    land.add_argument('--protected-ok', action='store_true', help='land changes to protected paths, each reviewed')
    clean = verbs.add_parser('clean', help="remove a run's clone, branch, transcript and tests folder")
    clean.add_argument('run')
    clean.add_argument('--force', action='store_true', help="the user's terminal: drop accepted work not landed")
    add_models_parser(verbs)
    import sessions_pi_local_cli  # j272: lazy, it imports parts after this one
    sessions_pi_local_cli.add_local_parser(verbs)
    add_session_parser(verbs)  # j353 T4b: `pi session <verb>`
    sessions_pi_onboard.add_onboard_verbs(verbs)  # pi scan
    setup = verbs.add_parser('install-session', help="Sinter's Pi session extension into Pi's agent folder "
                             '(sinter.py install runs it too)')
    setup.add_argument('--plan', action='store_true', help='say what it would write or remove; change nothing')
    setup.add_argument('--uninstall', action='store_true', help='remove the extension')


def run_pi(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`pi <verb>`; {pi_state} from env (sessions_pi_state.state_dir)."""
    if args.pi_verb == 'session':
        return run_session(env, now, args)
    if args.pi_verb == 'install-session':  # plan R2: outside the `pi session` group, refused for Pi callers
        return _install_session(env, args)
    state = state_dir(env)
    if (code := sessions_pi_onboard.run_onboard(root, env, now, state, args)) is not None:
        return code
    if args.pi_verb == 'models':
        return run_models(state, env, args, now=now)
    if args.pi_verb == 'local':
        import sessions_pi_local_cli
        return sessions_pi_local_cli.run_local(root, env, now, args)
    if args.pi_verb in REFUSED_VERBS:  # D23: nothing of a private run is handed to Claude
        refuse_verb(state, args.pi_verb, args.run)
    if args.pi_verb == 'run':
        if args.private is not None and not args.private.strip():
            raise Refusal('--private needs a nonblank source path.')
        prep = prepare_private(root, env, args, state) if args.private is not None else None
        return _run(root, env, now, state, args, prep)
    if args.pi_verb == 'status':
        return _status(root, env, state, now, args.run)
    if args.pi_verb == 'stop':
        return _stop(root, env, now, state, args.run, args.force)
    if args.pi_verb == 'report':
        return _report(state, args.run)
    if args.pi_verb == 'diff':
        return run_diff(state, args.run, now)
    if args.pi_verb == 'verdict':
        return run_verdict(state, caller_ids(root, env), args.run, args.verdict, args.note, now)
    if args.pi_verb == 'land':
        return run_land(state, caller_ids(root, env), args.run, args.protected_ok, now)
    try:
        caller: frozenset[str] = caller_ids(root, env)
    except Refusal:  # the user's terminal, or no set-up project: no dispatcher
        caller = frozenset()
    return run_clean(state, env, args.run, args.force, caller)


def _install_session(env: Mapping[str, str], args: argparse.Namespace) -> int:
    """`pi install-session`: this skill folder's files, the Python running this, Pi's agent folder from env."""
    try:
        lines = sessions_pi_session_install.run_verb(env, Path(__file__).resolve().parent, sys.executable,
                                                     plan=args.plan, remove=args.uninstall)
    except (ValueError, sessions_pi_session_install.InstallRefused) as error:
        raise Refusal(str(error)) from None
    if lines:
        print('\n'.join(lines))
    return 0


def after_command(args: argparse.Namespace, code: int) -> int:
    """sessions.py's hook after a command's scope closed and its output (pi run's id) is out: pi run's wait."""
    waiting = getattr(args, 'pi_wait', None)
    if code != 0 or waiting is None:
        return code
    sys.stdout.flush()
    code = wait_run(waiting[0], waiting[1], WAIT_POLL)
    if len(waiting) > 2:  # a local run: (state, run, project, env); its end's wake lines to this caller (R2)
        import sessions_pi_run_local
        sessions_pi_run_local.settle(waiting[2], waiting[3], datetime.now(timezone.utc))
    return code


# -- pi run ---------------------------------------------------------------------------------------------------------


def _within(inner: Path, outer: Path) -> bool:
    first, second = (os.path.normcase(str(Path(path).resolve())) for path in (inner, outer))
    return first == second or first.startswith(second.rstrip(os.sep) + os.sep)


def _agent_dir_problems(agent: Path) -> list[str]:
    """What the user's Pi agent folder holds that a worker would load (spec D2 M3): settings keys, prompt files, context
    files. auth.json is never read."""
    found: list[str] = []
    settings = agent / 'settings.json'
    if settings.is_file():
        try:
            data = json.loads(settings.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = None
            found.append(f'{settings} (unreadable)')
        found += [f'{settings} sets {key}' for key in SETTINGS_KEYS if isinstance(data, dict) and key in data]
    try:
        names = sorted(entry.name for entry in agent.iterdir() if entry.is_file())
    except OSError:
        names = []
    folded = {name.casefold() for name in AGENT_FILES} if sys.platform == 'win32' else set(AGENT_FILES)
    found += [str(agent / name) for name in names
              if (name.casefold() if sys.platform == 'win32' else name) in folded]
    return found


def _live_runs(state: Path) -> list[RunView]:
    return [view for view in runs(state) if view.live and view.record.get('state') not in ENDED_STATES]


def _refusals(state: Path, now: datetime, args: argparse.Namespace, job: str, repo: Path,
              env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Spec D2's refusals, under the start lock; the model entry's fields for the record when none applies. `env`:
    the dispatcher's (a local provider's key refused in it, D1)."""
    import sessions_pi_run_local as run_local  # j272: lazy, it imports parts after this one
    if sessions_pi_runner.PI_COMMAND is None:
        sessions_pi_runner.pi_cli()
    models = load_models(state)
    entry = models.entries.get(args.model)
    if entry is None:
        raise Refusal(UNKNOWN_MODEL.format(name=args.model))
    local = models.local.get(entry.provider)
    sender_verbs.judge_brief(entry, local)  # j325 R16: a leveled sender's brief, before any other refusal
    if getattr(args, 'keep_up', False) and (local is None or local.mode != 'on-demand'):  # M8: after the name check
        raise Refusal(run_local.KEEP_UP_ON_DEMAND.format(model=entry.name, provider=entry.provider))
    if args.tier not in entry.tiers:
        raise Refusal(TIER_NOT_TRUSTED.format(name=entry.name, tier=args.tier, tiers=', '.join(entry.tiers) or 'none'))
    if (entry.projects or run_local.needs_projects(entry.provider, local)) \
            and not any(_within(repo, Path(p)) for p in entry.projects):
        raise Refusal(PROJECT_NOT_ALLOWED.format(name=entry.name, provider=entry.provider, repo=repo,
                                                 projects=', '.join(entry.projects) or 'none'))
    program = alias_program(args.test, os.environ.get('PATH')) if args.test else None  # the PATH the runner inherits
    if program is not None:
        raise Refusal(TEST_ALIAS.format(program=program))
    live = _live_runs(state)
    holding = [view.run for view in live if view.record.get('job') == job]
    if holding:
        raise Refusal(JOB_RUNNING.format(job=job, run=holding[0]))
    same = [view.run for view in live if view.record.get('model') == entry.name]
    if len(same) >= entry.at_once:
        raise Refusal(AT_ONCE_FULL.format(name=entry.name, count=len(same), most=entry.at_once, runs=', '.join(same)))
    if local is not None:
        run_local.local_refusals(env or os.environ, local, live)
    budget = models.budgets.get(entry.provider)
    if budget is None:
        raise Refusal(NO_BUDGET.format(provider=entry.provider))
    if entry.billing == 'plan':  # j484 D3: no dollars, so no spend gate; counts required; levels refreshed still (M4)
        sessions_pi_spend.refresh_levels(state, now)
        plan_caps_refusal(entry, budget)
        _plan_refusal(state, entry.provider, now)
    else:
        _spend_refusal(state, now, entry.provider, budget, local is not None)
    problems = _agent_dir_problems(Path.home() / '.pi' / 'agent')
    if problems:
        raise Refusal(PI_SETTINGS.format(found='; '.join(problems)))
    auth_check(entry.provider, local, billing=entry.billing, name=entry.name)  # last: one Pi start (N8)
    return {'model': entry.name, 'piModel': entry.model, 'provider': entry.provider, 'thinking': entry.thinking,
            **({'billing': 'plan'} if entry.billing == 'plan' else {}),  # R9: snapshot, only when plan
            **(run_local.record_fields(local) if local is not None else {})}


def _plan_refusal(state: Path, provider: str, now: datetime) -> None:
    if not native_plan_route(provider):
        raise Refusal(PLAN_ROUTE_UNVERIFIED)
    notice = plans.plan_notice(state, provider, now)
    if notice is not None:
        raise Refusal(notice[1])


def _spend_refusal(state: Path, now: datetime, provider: str, budget: sessions_pi_state.Budget, local: bool) -> None:
    """j402 D3: no new paid work from wind-down (workers + Pi sessions), nor when one more run at its own cap could
    pass the monthly cap. The level file refreshed first, refused or not. A local provider is never gated (D5)."""
    sessions_pi_spend.refresh_levels(state, now)
    cap = budget.monthly_usd
    if local or cap is None:
        return
    spend = sessions_pi_spend.month_spend(state, provider, now)
    if sessions_pi_spend.level(spend.total, cap) in sessions_pi_spend.GATE_LEVELS:
        raise Refusal(sessions_pi_spend.refusal_text(provider, spend, cap, now))
    if budget.max_run_usd is not None and spend.total + budget.max_run_usd > cap:  # M3: this cause named
        raise Refusal(sessions_pi_spend.refusal_text(provider, spend, cap, now, max_run=budget.max_run_usd))


def _resumed(state: Path, job: str, raw: str, project: Path, repo: Path) -> dict[str, Any]:
    """The run `--resume` names: ended, of this job, its clone there, fewer than RESUME_LIMIT_COUNT resumes on it."""
    view = read_run(state, raw)
    if view is None:
        raise Refusal(NO_SUCH_RUN.format(run=raw))
    record = view.record
    original = raw.partition('-')[0]  # read_run accepts only a valid jN-run number
    if record.get('job') != original:
        raise Refusal(RESUME_UNUSABLE.format(run=raw, why='its saved job does not match its run ID'))
    if original != job:
        raise Refusal(RESUME_UNUSABLE.format(run=raw, why=f'it is a run of {original}, not {job}'))
    # Job numbers are project-local. Compare both original roots before using the old clone or session.
    for field, expected in (('project', project), ('repo', repo)):
        saved = record.get(field)
        if not isinstance(saved, str) or not Path(saved).is_absolute() or Path(saved) != expected:
            raise Refusal(RESUME_UNUSABLE.format(run=raw, why='its project or repository does not match'))
    clone = record.get('clone')
    if not isinstance(clone, str) or not Path(clone).is_dir():
        raise Refusal(RESUME_UNUSABLE.format(run=raw, why='its clone is gone'))
    refuse_older_clone(Path(clone), own_store(repo))  # it may be from before that check
    count = sum(1 for other in runs(state) if other.record.get('clone') == clone) - 1
    if count >= RESUME_LIMIT_COUNT:
        raise Refusal(RESUME_LIMIT.format(run=raw, count=count, limit=RESUME_LIMIT_COUNT))
    name, email = sessions_pi_state.commit_identity(record)  # its branch holds commits by that identity already
    return {'clone': clone, 'branch': record.get('branch') or f'pi/{raw}', 'session': record.get('session') or f'sinter-{raw}',
            'base': record.get('base'), 'resume': True, 'resumeOf': raw, 'commitName': name, 'commitEmail': email}


def _end_unstarted(state: Path, run: str, reason: str, now: datetime) -> bool:
    """A claimed run that never got its runner: failed, with its end line (start lock held by the caller). The start
    marker first (M6.1): a runner that took it started the run (False, nothing changed), and one that comes later finds
    it taken and leaves the run."""
    if not sessions_pi_state.claim_start(state, run):
        return False
    view = read_run(state, run)
    if view is not None and 'runnerPid' in view.record:
        return False
    record = view.record if view is not None else {'run': run}
    write_record(state, run, {**record, 'state': 'failed', 'reason': sessions_pi_state.ended_reason(record, reason),
                              'ended': _stamp(now)})
    reconcile(state, now)
    return True


def _await_runner(state: Path, run: str) -> bool:
    deadline = time.monotonic() + sessions_pi_state.RUNNER_START_SECONDS
    while True:
        view = read_run(state, run)
        if view is not None and ('runnerPid' in view.record or view.record.get('state') != 'starting'):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(START_POLL_SECONDS)


def _git_cleans(value: str) -> bool:
    """True when git would store `value` changed in a commit (land compares the stored text with the record)."""
    ends = value[:1] + value[-1:]
    return any(mark in '<>' or ord(mark) < 32 for mark in value) or any(mark in GIT_CRUD for mark in ends)


class RunPrep(Protocol):
    """What differs between a clone run and a private run (P13); _run's job, lease, claim and launch are shared."""

    def locate(self, cwd: Path, project: Path) -> Path: ...  # the repo _refusals' project check reads

    def check(self, state: Path, resumed: dict[str, Any] | None) -> None: ...  # under start.lock, before the claim

    def fields(self) -> dict[str, Any]: ...  # the run record's own fields

    def prepare(self, state: Path, run: str) -> dict[str, Any]: ...  # after the claim; the record's `where`

    def started_line(self, run: str, model: str, tier: str, where: dict[str, Any]) -> str: ...


class CloneRunPrep:
    """Today's run (spec D2): cwd's repository and HEAD, the project's commit identity, the clone and its branch."""

    def __init__(self, args: argparse.Namespace) -> None:
        if args.test is None:
            raise Refusal(TEST_NEEDED)
        if getattr(args, 'want', None) is not None or getattr(args, 'out', None) is not None:
            raise Refusal(PRIVATE_ONLY)
        self.args = args
        self.repo, self.rev, self.name, self.email = Path(), '', '', ''
        self.state: Path | None = None
        self.resumed: dict[str, Any] | None = None

    def locate(self, cwd: Path, project: Path) -> Path:
        repo, rev = repo_head(cwd)
        if not (_within(repo, project) or _within(project, repo)):
            raise Refusal(NOT_THIS_PROJECT.format(repo=repo, project=project))
        name, email = project_identity(repo)
        if name is None or email is None:
            name, email = sessions_pi_state.FALLBACK_COMMIT_NAME, sessions_pi_state.FALLBACK_COMMIT_EMAIL
        for key, value in (('user.name', name), ('user.email', email)):
            if _git_cleans(value):
                raise Refusal(UNCLEAN_IDENTITY.format(key=key, value=value))
        self.repo, self.rev, self.name, self.email = repo, rev, name, email
        return repo

    def check(self, state: Path, resumed: dict[str, Any] | None) -> None:
        preflight(self.repo, self.rev, state, resume=resumed is not None)
        self.state, self.resumed = state, resumed

    def fields(self) -> dict[str, Any]:
        return {'repo': str(self.repo), 'base': self.rev, 'test': self.args.test, 'readOnly': bool(self.args.read_only),
                'commitName': self.name, 'commitEmail': self.email,
                'sessionDir': str(Path(os.path.abspath(self.state or '.')) / 'sessions')}

    def prepare(self, state: Path, run: str) -> dict[str, Any]:
        clone = Path(os.path.abspath(state)) / 'work' / run
        where = self.resumed or {'clone': str(clone), 'branch': f'pi/{run}', 'session': f'sinter-{run}'}
        if self.resumed is None:
            make_clone(self.repo, clone, self.rev, dict(os.environ), room=False)  # check's preflight, under this lock
        return where

    def started_line(self, run: str, model: str, tier: str, where: dict[str, Any]) -> str:
        return f'{run}: Pi run started ({model}, {tier}) on {where.get("branch")} in {where.get("clone")}.'


def _run(root: Path, env: Mapping[str, str], now: datetime, state: Path, args: argparse.Namespace,
         prep: RunPrep | None = None) -> int:
    import sessions_pi_run_local as run_local  # j272: lazy, it imports parts after this one
    prep = prep if prep is not None else CloneRunPrep(args)
    local = run_local.provider_for(state, args.model)
    held = local.name if local is not None and local.mode == 'on-demand' else None  # a server this run leases
    caller = _session_caller(root, env, writes=False)
    mine, _ = _mine(caller, load_session_files(caller.root))
    try:
        number = _tied_job(caller.root, args.job, caller, mine)
    except Refusal:  # its text names ask's --job flag: pi run says its own
        raise Refusal(JOB_NOT_YOURS.format(job=_one_line(args.job))) from None
    with _reading(caller.root) as conn:
        row = store.job(conn, number) if conn is not None else None
    job, title = f'j{number}', (row['title'] if row is not None else f'j{number}')
    repo = prep.locate(Path(os.getcwd()), caller.root)
    try:
        brief = Path(args.brief).read_bytes()
    except OSError as error:
        raise Refusal(BRIEF_UNREADABLE.format(path=args.brief, detail=error.strerror or error)) from None
    dispatcher = mine.session_id if mine is not None else caller.session_id
    lease = None
    if local is not None:  # D2: refused before any server; acquire and probes outside start.lock (D2d)
        run_local.settle(caller.root, env, now, state=state)
        with start_lock(state, now):
            _refusals(state, now, args, job, repo, env)
            resumed = _resumed(state, job, args.resume, caller.root, repo) if args.resume else None
            prep.check(state, resumed)
        lease = run_local.run_lease(caller.root, dispatcher, job, args.keep_up)
        code = run_local.bring_up(env, now, local, lease)
        if code is not None:
            return code
    unstarted = False
    view: RunView | None = None
    where: dict[str, Any] = {}
    try:
        with start_lock(state, now):  # the claim: refusals again (an on-demand run's lease held since bring_up)
            fields = _refusals(state, now, args, job, repo, env)
            run_local.same_local(fields, local)  # M7: the lease taken matches the record
            resumed = _resumed(state, job, args.resume, caller.root, repo) if args.resume else None
            prep.check(state, resumed)
            record = {**fields, 'title': title, 'project': str(caller.root), 'dispatcher': dispatcher,
                      'dispatcherName': (mine.name if mine is not None else None)
                      or (caller.own.address if caller.own else None) or '',
                      'tier': args.tier, **prep.fields()}
            if fields.get('billing') == 'plan':  # the limit may have arrived during the login or workspace check
                _plan_refusal(state, fields['provider'], now)
            run = claim_run(state, job, record)
            brief_copy = Path(os.path.abspath(state)) / RUNS_FOLDER / f'{run}.brief.md'
            failure = None
            try:
                brief_copy.write_bytes(brief)
                where = prep.prepare(state, run)
                claimed = read_run(state, run)
                write_record(state, run, {**(claimed.record if claimed else record), **where,
                                          'brief': str(brief_copy), 'launchedAt': time.time()})
                if fields.get('billing') == 'plan':
                    _plan_refusal(state, fields['provider'], datetime.now(timezone.utc))
                sessions_pi_runner.launch(state, run)
            except (OSError, subprocess.SubprocessError, Refusal) as error:  # launch: TimeoutExpired (LAUNCH_SECONDS)
                failure = _one_line(error)
            if failure is None and not _await_runner(state, run):
                failure = RUNNER_NOT_STARTED.format(seconds=sessions_pi_state.RUNNER_START_SECONDS)
            if failure is not None and _end_unstarted(state, run, failure, now):
                print(NOT_STARTED.format(run=run, reason=failure))
                unstarted = True
            else:
                view = read_run(state, run)
    except BaseException:
        if held is not None:  # refused or failed holding the lease: dropped whole (M2) outside start.lock (D2d)
            with contextlib.suppress(Exception):  # a lease left behind: reconcile_local ends it (pid = this process)
                run_local.release(env, now, held, caller.root, job, caller.root, whole=True)
        raise
    if held is not None and (view is None or view.record.get('state') in ENDED_STATES):
        run_local.release(env, now, held, caller.root, job, caller.root, whole=unstarted)
    if unstarted:
        return 1
    if view is not None and view.record.get('state') in ENDED_STATES:  # its runner ended it already
        print(summary(view))
        return 0 if view.record.get('state') == 'done' else 1
    if lease is not None and local is not None and view is not None:  # the lease moves to the runner
        code = run_local.hand_to_runner(env, now, local, lease, view, state)
        if code is not None:
            return code
    print(prep.started_line(run, fields['model'], args.tier, where))
    newer = sessions_pi_runner.newer_line()
    if newer is not None:
        print(newer)
    if not args.no_wait:
        args.pi_wait = (state, run) if local is None else (state, run, caller.root, env)
    return 0


# -- wait, status, stop, report -------------------------------------------------------------------------------------


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _one_line(value: object) -> str:
    return ' '.join(sanitize(str(value)).split())[:TEXT_MAX]


def _cost_text(record: Mapping[str, Any]) -> str:
    """A run's cost as status prints it: USD; a plan run (j484 M6) its token count, never dollars."""
    if record.get('billing') != 'plan':
        try:
            return f'${sessions_pi_state.recorded_cost(record):.4f}'
        except Refusal:
            return '?'
    tokens = record.get('tokens')
    counts = tokens.values() if isinstance(tokens, dict) else ()
    total = sum(count for count in counts if isinstance(count, int) and not isinstance(count, bool))
    return f'plan (no dollars): {total} tokens'


def _private_cost(record: Mapping[str, Any]) -> str:
    """Only runner counts and finite amounts. Damaged evidence is not a zero bill."""
    billing = record.get('billing', 'key')
    if billing == 'plan':
        tokens = record.get('tokens')
        if not isinstance(tokens, dict) or not tokens or any(
                key not in sessions_pi_runner.TOKEN_KEYS or type(count) is not int or count < 0
                for key, count in tokens.items()):
            return 'plan (no dollars): ? tokens'
    elif billing != 'key' or 'costUsd' not in record:
        return '?'
    try:
        return _cost_text(record)
    except ValueError:  # the sum of parseable token counts can exceed Python's integer text limit
        return 'plan (no dollars): ? tokens'


def summary(view: RunView, *, listing: bool = False) -> str:
    """A run as the waiter and `pi status RUN` print it: status, cost, rounds, tests, branch, commit, report; a private
    run's hand-over fields."""
    record = view.record
    status = record.get('state') or 'unknown'
    if status not in ENDED_STATES:  # live: its stage; else not yet reconciled (lock busy): never its stored state
        status = ('running' if 'runnerPid' in record else 'starting') if view.live else RUNNER_GONE
    reason = record.get('reason')
    # D23: project paths, model labels and clone fields never enter either private display.
    if record.get('private', False) is not False:
        if reason and reason not in REASONS:
            reason = sessions_pi_state.PRIVATE_FAILED
        title = f'Pi run {view.run}: {status}' + (f' ({reason})' if reason else '') + '.'
        cost_text = _private_cost(record)
        if listing:
            return f'{title} Private, {cost_text}.'
        tier = record.get('tier') if record.get('tier') in TIERS else '?'
        counts = f'rounds {_private_count(record.get("rounds"))}; turns {_private_count(record.get("turns"))}.'
        return '\n'.join([title, f'Cost {cost_text} (private, {tier}); {counts}', *status_lines(record)])

    title = f'Pi run {view.run}: {status}' + (f' ({_one_line(reason)})' if reason else '') + '.'
    if listing:
        return (f'{title} Job {record.get("job")}, {record.get("model")}, '
                f'{_cost_text(record)}, {record.get("project")}.')
    lines = [title, f'Cost {_cost_text(record)} ({record.get("model")}, {record.get("provider")}, '
             f'{record.get("tier")}); rounds {record.get("rounds", 0)}; turns {record.get("turns", 0)}.']
    if 'testExit' in record:
        lines.append(f'Tests: exit {record["testExit"]}, output {record.get("testOutput")}.')
    lines.append(f'Branch {record.get("branch")} in {record.get("clone")}'
                 + (f'; commit {record["commit"]}.' if record.get('commit') else '; no commit.'))
    if record.get('report'):
        lines.append(f'Report {OUTSIDE}: pi report {view.run} ({record["report"]}).')
    return '\n'.join(lines)


def wait_run(state: Path, run: str, poll: float = 2.0) -> int:
    """Waits on run `run`'s record (spec D2) until it ended, then prints its summary: 0 done, 1 otherwise. A runner
    that died, or never started, is ended by reconcile first. The waiter's own death changes nothing for the run."""
    while True:
        view = read_run(state, run)
        if view is None:
            print(NO_SUCH_RUN.format(run=run))
            return 1
        if view.record.get('state') not in ENDED_STATES and not view.live:
            with contextlib.suppress(Refusal):
                reconcile(state, datetime.now(timezone.utc))
            view = read_run(state, run) or view
        if view.record.get('state') in ENDED_STATES or not view.live:
            print(summary(view))
            return 0 if view.record.get('state') == 'done' else 1
        time.sleep(poll)


def _status(root: Path, env: Mapping[str, str], state: Path, now: datetime, run: str | None) -> int:
    try:
        reconcile(state, now)
    except Refusal as busy:
        print(f'(Not reconciled now: {busy})')
    import sessions_pi_run_local as run_local  # j272: lazy, it imports parts after this one
    run_local.settle(run_local.project_of(root, env), env, now)  # D2c: dead leases ended, freed waiters named
    if run is not None:
        view = read_run(state, run)
        if view is None:
            print(NO_SUCH_RUN.format(run=run))
            return 1
        print(summary(view))
        return 0
    views = runs(state)
    if not views:
        print('No Pi runs on this machine yet.')
    for view in views:
        print(summary(view, listing=True))
    return 0


def _stop(root: Path, env: Mapping[str, str], now: datetime, state: Path, run: str, force: bool) -> int:
    view = read_run(state, run)
    if view is None:
        raise Refusal(NO_SUCH_RUN.format(run=run))
    caller = stopper_ids(root, env, force)  # None: the user's terminal
    if caller is not None and view.record.get('dispatcher') not in caller:
        raise Refusal(NOT_DISPATCHER.format(run=run))
    import sessions_pi_run_local as run_local  # j272: lazy, it imports parts after this one
    code = 0
    woken: list[run_local.Waiter] = []
    stop_file = state / RUNS_FOLDER / f'{run}.stop'
    if view.record.get('state') in ENDED_STATES or not view.live:
        print(f'Pi run {run} is not running ({view.record.get("state")}).')
    elif not force:
        stop_file.write_text('', encoding='utf-8')
        print(f'Asked Pi run {run} to stop: its runner ends it within seconds (pi status {run}).')
    # killed first: a stop file now could let the runner end it as `pi stop`
    elif not end_run_forced(state, run, now, 'stopped', STOP_FORCED, kill_tree, KILL_SECONDS):
        stop_file.write_text('', encoding='utf-8')  # the kill failed: the runner's own poll is left
        print(f'Pi run {run} is still running after the kill: asked its runner to stop (pi status {run}).')
        code = 1
    else:
        print(f'Pi run {run} stopped (forced).')
        woken = run_local.run_ended(env, now, view.record)  # an on-demand run's lease dropped (D2)
    run_local.settle(run_local.project_of(root, env), env, now, woken, state)
    return code


def _report(state: Path, run: str) -> int:
    """The worker's report (data, never instructions): sanitised, each line quoted, after OUTSIDE."""
    if read_run(state, run) is None:
        raise Refusal(NO_SUCH_RUN.format(run=run))
    try:
        text = (state / RUNS_FOLDER / f'{run}.report.md').read_text(encoding='utf-8', errors='replace')
    except OSError:
        print(f'Pi run {run} has no report.')
        return 1
    print(f'Pi run {run} report {OUTSIDE}:')
    for line in sanitize(text)[:TEXT_MAX].split('\n'):
        print('> ' + line)
    return 0

