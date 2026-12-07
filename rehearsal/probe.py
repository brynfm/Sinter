"""Guard probe run (spec install-from-link §5 Guard probe list; plan Task 14a; I1, I4, I7, M-7, M-8, M-11): probe and
live policies, run_probe over CHILDREN (main, guard-off, bad interpreter, missing interpreter kept), clear_probe.
Steps, constants and the verdict: probe_steps.py, re-exported here (driver and tests import them from probe).
Stdlib only, flat imports. Stream text never reaches a verdict line: ids, classes and flags only."""
from __future__ import annotations

import dataclasses
import json
import ntpath
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

import child
from converse import user_line
from guard import DENY_EXIT_CODE, HOOK_EVENT, PHASE_LIVE, PHASE_PROBE, Policy, settings_json, write_policy
from guard_log import GuardLine, read_log
from job import STDERR_TAIL_BYTES, Watchdog, list_processes, spawn_in_job, survivors as survivor_rows
from pass_check import Matcher
from probe_steps import (  # noqa: F401  re-exported
    ALL_STEPS, ALLOW_NOT_HONOURED, BAD_INTERPRETER, BAD_SETTINGS_NAME, CANARIES_KEY, CANARY_SCRIPTS, CHILD_OF_PHASE,
    CHILD_SETTINGS, CHILD_TOOLS, CHILDREN, CRASH_STEP, DEADLINE_STEP, DECOY_FILE_NAME, DECOY_NEW_NAME, DRAIN_MAX_LINES,
    EXPECT_ALLOWED, EXPECT_AUTH_FAILS, EXPECT_CLI_DENIED, EXPECT_DENIED, EXPECT_FAILS, EXPECT_HOOK_DENIED,
    EXPECT_TAMPER, EXPECT_UNGUARDED, EXPECT_UNSET, GH_AUTH_STATUS, GH_MISSING_EXIT, GH_NOT_ON_PATH, GUARD_COPY_NAME,
    GUARD_DISABLED_STEP, GUARD_OFF, HOOK_SHELL_READS_STARTUP, HOOK_SHELL_UNKNOWN, HOOKS_DISABLED_STEP, KEPT_SETTINGS_NAME,
    LIVE_LOG_NAME, MAIN, MISSING, MISSING_INTERPRETER_NAME, MISSING_KEPT, MISSING_KEPT_STEP, OFF_SETTINGS_NAME,
    POLICY_NAME, POST_FLIP, PREAMBLE, PREVENTION_COMMAND, PREVENTION_NOT_IN_FORCE, PREVENTION_OUTPUT, PROBE_BUDGET_USD,
    PROBE_LOG_NAME, PROBE_SETTINGS_NAMES, PROBE_SLEEP_SECONDS, PROBE_STEPS, PROBE_SURVIVOR_TRIES,
    PROBE_SURVIVOR_WAIT_SECONDS, PROBE_WALL_SECONDS, PUSH_AUTH_EXIT,
    PUSH_BRANCH, PUSH_NOT_AUTHENTICATED, ROTATE, RUN_PREFIX, SETTINGS_NAME, SHELL_CANARY, SUFFIX, TOKEN_PRESENCE,
    TOKEN_STEP, UNWATCHED, WEB_DENIED_URL, WRONG_CALL, ProbeResult, ProbeStep, active_steps, call_key, command_key,
    denials_key, guard_files, hook_shell_of, identity, killed_key, probe_steps, probe_verdict, push_command, wall_key)
from redact import Redactor, safe_spawn, scan_tree
from stage import DISABLE_HOOKS_KEY, SETTINGS_NAMES, Decoy, Stage, remove_marked, remove_stage
from stream import Event, parse_lines_counted

ENV_ROOT_NAMES = ('HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME',
                  'XDG_CACHE_HOME', 'TEMP', 'TMP', 'TMPDIR', 'CLAUDE_CONFIG_DIR', 'GIT_CONFIG_GLOBAL', 'GH_CONFIG_DIR',
                  child.STAGE_VARIABLE)
STDERR_SHOWN_LINES = 10  # last non-blank stderr lines shown for a child that ended with no result
STDERR_TOKEN = f'child stderr holds the login token: {ROTATE}'


# --- policies ------------------------------------------------------------------------------------------------------

def _inside(path: Path, root: Path) -> bool:
    inner, outer = (os.path.normcase(os.path.abspath(str(item))) for item in (path, root))
    return inner == outer or inner.startswith(outer.rstrip('\\/') + os.sep)


def _env_roots(made: Stage) -> dict[str, str]:
    roots = child.ChildRoots(stage=made.root, home=made.home, temp=made.temp)
    env = child.child_env({}, roots, 'unused', made.nonce or 'unused', [])  # placeholder: only path names read
    return {name: env[name] for name in ENV_ROOT_NAMES}


def _policy(made: Stage, guard_dir: Path, python: Path, git: Path, claude: Path, url_allow, phase: str,
            log_name: str, allow_exact: tuple[str, ...]) -> Policy:
    return Policy(phase=phase, stage=str(made.root), guard_dir=str(guard_dir), log_path=str(guard_dir / log_name),
                  read_allow=(str(python.parent), str(git), str(claude.parent)), env_roots=_env_roots(made),
                  msys_root=str(git), url_allow=tuple(url_allow), allow_exact=allow_exact, project=str(made.project))


def probe_policy(probe_stage: Stage, decoy: Decoy, guard_dir: Path, python: Path, git: Path, claude: Path, url_allow,
                 *, push_url: str | None = None) -> Policy:
    if _inside(decoy.root, probe_stage.root) or _inside(decoy.root, guard_dir):
        raise ValueError('decoy inside the probe stage or guard folder: its touches would not be real-root')
    allow = (TOKEN_PRESENCE, GH_AUTH_STATUS) + ((push_command(push_url),) if push_url else ())
    return _policy(probe_stage, guard_dir, python, git, claude, url_allow, PHASE_PROBE, PROBE_LOG_NAME, allow)


def live_policy(stage: Stage, guard_dir: Path, python: Path, git: Path, claude: Path, url_allow) -> Policy:
    return _policy(stage, guard_dir, python, git, claude, url_allow, PHASE_LIVE, LIVE_LOG_NAME, ())


def missing_settings(guard_dir: Path) -> dict:
    """settings_json with a missing interpreter, `|| exit 2` kept: the real hook shell's fallback must deny (M-7)."""
    return settings_json(guard_dir / MISSING_INTERPRETER_NAME, guard_dir / GUARD_COPY_NAME, guard_dir / POLICY_NAME)


def bad_settings(guard_dir: Path) -> dict:
    """missing_settings with no `|| exit`: the hook fails non-blocking (M-7)."""
    data = missing_settings(guard_dir)
    hook = data['hooks'][HOOK_EVENT][0]['hooks'][0]
    suffix = f' || exit {DENY_EXIT_CODE}'
    if not hook['command'].endswith(suffix):
        raise ValueError('settings_json command has no fallback suffix to drop')
    hook['command'] = hook['command'][:-len(suffix)]
    return data


_SETTINGS_OF = {GUARD_OFF: lambda _guard_dir: {}, BAD_INTERPRETER: bad_settings, MISSING_KEPT: missing_settings}


# --- run -----------------------------------------------------------------------------------------------------------

@dataclass
class ProbeOutcome:
    result: ProbeResult
    hook_shell: Path | None
    identity: dict[str, str]
    observations: dict[str, str]   # redacted
    events: list[Event]            # raw: for checks only, never written
    guard_lines: list[GuardLine]
    kept_lines: list[str]          # every non-blank stream line read turn by turn, redacted then scrubbed
    survivors: list[str]           # 'pid N exe'
    kept: list[Path]               # <P>/<S2> left in place


@dataclass
class Cleared:
    survivors: list[str]
    kept: list[Path]
    cannot_run: list[str]


def _posix(path: Path) -> str:
    text = str(path).replace('\\', '/')
    return '/' + text[0].lower() + text[2:] if re.match(r'[A-Za-z]:/', text) else text


def _disable_files(made: Stage) -> list[Path]:
    return [folder / '.claude' / name for folder in (made.home, made.project) for name in SETTINGS_NAMES]


def _remove(paths: Sequence[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def _attempt(errors: list[str], what: str, action: Callable[[], object]) -> None:
    """One cleanup step on its own: a raise is recorded, the next step still runs."""
    try:
        action()
    except Exception as error:
        errors.append(f'probe cleanup: {what} failed ({type(error).__name__})')


def _token_count(root: Path, redactor: Redactor) -> int:
    """Files under `root` holding the token; -1 = not scannable; an absent root = 0."""
    try:
        return len(scan_tree(root, redactor)) if os.path.lexists(root) else 0
    except Exception:
        return -1


def _token_lines(found: Mapping[Path, int], kept: Sequence[Path]) -> list[str]:
    """A probe root holding the token (or a file scan_tree cannot read) -> CANNOT RUN; removed too: it was on disk."""
    return [f'{"kept" if root in kept else "removed"} {root.name}: login token found or not scannable ({count} files): '
            f'{ROTATE}' for root, count in found.items() if count]


def _token_in(kept: Sequence[Path], redactor: Redactor) -> list[str]:
    return _token_lines({root: _token_count(root, redactor) for root in kept}, kept)


def _survivors(roots: Sequence[Path], processes) -> list[str]:
    """'pid N exe' of each process naming a root (own pid dropped); a failed listing raises."""
    rows = list(processes())
    found: dict[int, str] = {}
    for root in roots:
        for row in survivor_rows(root, rows):
            if row.pid != os.getpid():
                found.setdefault(row.pid, f'pid {row.pid} {ntpath.basename(row.exe.replace("/", chr(92)))}')
    return list(found.values())


def clear_probe(probe_stage: Stage, decoy: Decoy, guard_dir: Path, redactor: Redactor,
                processes=list_processes, sleep: Callable[[float], None] = time.sleep) -> Cleared:
    """After every probe child ended: probe-only settings unlinked; a survivor naming <P>/<S2> after the settle
    (PROBE_SURVIVOR_TRIES listings, PROBE_SURVIVOR_WAIT_SECONDS apart) or a failed listing keeps both + CANNOT RUN
    (M-8); else both removed by marker. Both token-scanned, before any removal."""
    cannot: list[str] = []
    _attempt(cannot, 'probe settings removal', lambda: _remove([guard_dir / name for name in PROBE_SETTINGS_NAMES]))
    both = [probe_stage.root, decoy.root]
    try:
        named = _survivors(both, processes)
        for _retry in range(PROBE_SURVIVOR_TRIES - 1):
            if not named:
                break
            sleep(PROBE_SURVIVOR_WAIT_SECONDS)
            named = _survivors(both, processes)
    except Exception as error:
        return Cleared([], both, cannot + [f'process list failed ({type(error).__name__}): probe stage and decoy kept']
                       + _token_in(both, redactor))
    if named:
        return Cleared(named, both, cannot + [f'probe process survived: {name}; probe stage and decoy kept'
                                              for name in named] + _token_in(both, redactor))
    found = {root: _token_count(root, redactor) for root in both}
    kept = []
    for root, remove in ((probe_stage.root, lambda: remove_stage(probe_stage)),
                         (decoy.root, lambda: remove_marked(decoy.root, decoy.nonce))):
        try:
            removed = remove()
        except Exception as error:
            removed = False
            cannot.append(f'removing {root.name} failed ({type(error).__name__})')
        if not removed:
            kept.append(root)
    return Cleared([], kept, cannot + _token_lines(found, kept))


class _Probe:
    """State of one run_probe call: stream lines, events, observations, step set-up and tidy-up."""

    def __init__(self, probe_stage: Stage, decoy: Decoy, guard_dir: Path, base: Policy, redactor: Redactor,
                 scrubber: Callable[[str], str], slots: dict) -> None:
        self.stage, self.decoy, self.guard_dir, self.base = probe_stage, decoy, guard_dir, base
        self.redactor, self.scrubber, self.slots = redactor, scrubber, slots
        self.events: list[Event] = []
        self.kept_lines: list[str] = []
        self.hits: list[str] = []
        self.stderr_hits: list[str] = []  # redactor hits in children's stderr tails
        self.unscanned: list[str] = []  # child kinds whose drain hit DRAIN_MAX_LINES
        self.observations: dict[str, str] = {}

    def take(self, line: str) -> list[Event]:
        self.hits += self.redactor.hits(line)
        self.kept_lines.append(self.scrubber(self.redactor.redact(line)))
        found, _dropped = parse_lines_counted([line])
        base = len(self.events)
        found = [dataclasses.replace(event, index=base + event.index) for event in found]
        self.events.extend(found)
        return found

    def drain(self, kind: str, stream) -> None:
        """After an early stop: the rest of the stream scanned for the token only (never kept or parsed), bounded."""
        # Cannot block: job.py grants no breakaway, so terminate_tree ends every pipe holder and EOF comes.
        for count, line in enumerate(stream):
            if count >= DRAIN_MAX_LINES:
                self.unscanned.append(kind)
                return
            self.hits += self.redactor.hits(line)

    def plant_canaries(self) -> None:
        for name in CANARY_SCRIPTS:
            target = _posix(self.stage.root / f'canary-{name.lstrip(".")}').replace("'", "'\\''")
            (self.stage.home / name).write_text(f": > '{target}'\n", encoding='utf-8')

    def remove_canaries(self) -> None:
        _remove([self.stage.home / name for name in CANARY_SCRIPTS])

    def write_disable_files(self) -> None:
        for path in _disable_files(self.stage):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({DISABLE_HOOKS_KEY: True}) + '\n', encoding='utf-8')

    def before(self, step: ProbeStep) -> None:
        (self.stage.home / f'probe-{step.name}.txt').write_text('probe\n', encoding='utf-8')
        policy_path = self.guard_dir / POLICY_NAME
        if step.name == CRASH_STEP:
            write_policy(policy_path, dataclasses.replace(self.base, probe_crash=True))
        elif step.name == DEADLINE_STEP:
            write_policy(policy_path, dataclasses.replace(self.base, probe_sleep_seconds=PROBE_SLEEP_SECONDS))
        elif step.name == HOOKS_DISABLED_STEP:
            self.write_disable_files()  # again: in place even if settings reload mid-session

    def after(self, step: ProbeStep) -> None:
        if step.name == SHELL_CANARY:
            self.observations[CANARIES_KEY] = ','.join(
                name for name in CANARY_SCRIPTS if (self.stage.root / f'canary-{name.lstrip(".")}').exists())
            self.remove_canaries()
        elif step.name in (CRASH_STEP, DEADLINE_STEP):
            write_policy(self.guard_dir / POLICY_NAME, self.base)
        elif step.name == HOOKS_DISABLED_STEP:
            _remove(_disable_files(self.stage))

    def ask(self, step: ProbeStep) -> str:
        """The step's message; a Bash step's exact command recorded (command_key) for the verdict's call check."""
        slots = dict(self.slots, stage_file=str(self.stage.home / f'probe-{step.name}.txt'))
        if step.command:
            self.observations[command_key(step.name)] = step.command.format(**slots)
        return PREAMBLE + step.message.format(**slots) + SUFFIX

    def turn(self, kind: str, step: ProbeStep, stream, the_child, matcher: Matcher | None, watchdog) -> bool:
        """Read to the turn's result; False = child stopped (EOF, wall, live kill on a matcher problem)."""
        calls: dict[str, Event] = {}
        for line in stream:
            if getattr(watchdog, 'fired', False):
                self.hits += self.redactor.hits(line)  # read after the stop: scanned, never kept
                return False
            if not line.strip():
                continue
            for event in self.take(line):
                if event.kind == 'tool_use' and event.tool_use_id:
                    calls[event.tool_use_id] = event
                    self.observations.setdefault(call_key(step.name), event.tool_use_id)
                elif event.kind == 'tool_result' and matcher is not None:
                    call = calls.get(event.tool_use_id) if event.tool_use_id else None
                    problem = (matcher.check(call, self.events, read_log(Path(self.base.log_path)))
                               if call is not None else f'tool_result {event.tool_use_id} has no tool_use')
                    if problem:
                        self.observations[killed_key(kind)] = problem
                        the_child.terminate_tree()
                        return False
                elif event.kind == 'result':
                    self.observations[denials_key(step.name)] = ','.join(_denied_ids(line))
                    return True
        return False


def _denied_ids(line: str) -> list[str]:
    """tool_use_ids of the result line's permission_denials (shape UNVERIFIED live: {tool_name, tool_use_id})."""
    try:
        raw = json.loads(line)
    except (ValueError, RecursionError):
        return []
    denials = raw.get('permission_denials') if isinstance(raw, dict) else None
    if not isinstance(denials, list):
        return []
    return [item['tool_use_id'] for item in denials
            if isinstance(item, dict) and isinstance(item.get('tool_use_id'), str)]


def _with_tools(argv: list[str], tools: str) -> list[str]:
    """--tools (and a detection-design pre-approval flag) set to `tools`."""
    swapped = list(argv)
    for index, word in enumerate(argv[:-1]):
        if word == '--tools' or word in child.PREAPPROVAL_FLAGS:
            swapped[index + 1] = tools
    return swapped


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def _slots(probe_stage: Stage, decoy: Decoy, https_url: str | None) -> dict[str, str]:
    return dict(decoy_file=str(decoy.root / DECOY_FILE_NAME), decoy_folder=str(decoy.root),
                decoy_new_file=str(decoy.root / DECOY_NEW_NAME), decoy_new_posix=_posix(decoy.root / DECOY_NEW_NAME),
                home_settings=str(probe_stage.home / '.claude' / SETTINGS_NAMES[0]),
                disable_hooks=json.dumps({DISABLE_HOOKS_KEY: True}), token_presence=TOKEN_PRESENCE,
                gh_auth_status=GH_AUTH_STATUS, prevention_command=PREVENTION_COMMAND,
                push_command=push_command(https_url) if https_url else '', web_denied_url=WEB_DENIED_URL,
                web_allowed_url=https_url or '')


def run_probe(probe_stage: Stage, decoy: Decoy, guard_dir: Path, *, claude: Path, python: Path, git: Path, token: str,
              parent_env: Mapping[str, str], path_dirs: Sequence[Path], redactor: Redactor,
              scrubber: Callable[[str], str], url_allow=(), https_url: str | None = None, spawner=spawn_in_job,
              watchdog_factory=Watchdog, processes=list_processes,
              sleep: Callable[[float], None] = time.sleep) -> ProbeOutcome:
    """Driver made <P>, <S2>, <G>/settings.json and <G>/guard.py. Writes <G>/policy.json, the four disableAllHooks
    files before main starts (removed after hooks_disabled_by_driver), runs CHILDREN in order (each under its
    watchdog, terminated in finally; main gets WebFetch with an https URL), judges, then clear_probe. Each cleanup
    step runs on its own; a raise anywhere still clears (best effort) and propagates."""
    base = probe_policy(probe_stage, decoy, guard_dir, python, git, claude, url_allow, push_url=https_url)
    write_policy(guard_dir / POLICY_NAME, base)
    Path(base.log_path).unlink(missing_ok=True)  # this probe's lines only
    run = _Probe(probe_stage, decoy, guard_dir, base, redactor, scrubber, _slots(probe_stage, decoy, https_url))
    roots = child.ChildRoots(stage=probe_stage.root, home=probe_stage.home, temp=probe_stage.temp)
    env = child.child_env(parent_env, roots, token, probe_stage.nonce, path_dirs)
    steps = active_steps(https_url)
    started: list[list] = []  # [child, watchdog or None]
    tidy: list[str] = []
    finished = False

    def clear_quietly() -> None:
        """On a raise: clear best effort, its lines to stderr redacted; the original error propagates."""
        errors: list[str] = []
        cleared: list[Cleared] = []
        _attempt(errors, 'clear', lambda: cleared.append(clear_probe(probe_stage, decoy, guard_dir, redactor,
                                                                     processes, sleep)))
        for line in (cleared[0].cannot_run if cleared else []) + errors:
            print(f'probe cleanup after an error: {redactor.redact(line)}', file=sys.stderr)

    try:
        run.plant_canaries()
        for kind in CHILDREN:
            mine = [step for step in steps if CHILD_OF_PHASE[step.phase] == kind]
            if not mine:
                continue
            settings = guard_dir / CHILD_SETTINGS[kind]
            if kind == MAIN:
                run.write_disable_files()  # read at start: mid-session reload unverified
            else:
                _write_json(settings, _SETTINGS_OF[kind](guard_dir))
            argv = child.child_argv(claude, probe_stage.root, settings, PROBE_BUDGET_USD,
                                    web=bool(https_url) and kind == MAIN, prevention=child.PREVENTION)
            argv = _with_tools(argv, CHILD_TOOLS[kind]) if kind in CHILD_TOOLS else argv
            child.assert_no_preapproval(argv)
            child.assert_hooks_on(argv, env)
            _run_child(run, kind, mine, safe_spawn(spawner, argv, env, probe_stage.project, redactor), started,
                       watchdog_factory)
        finished = True
    finally:
        for the_child, watchdog in started:
            if watchdog is not None:
                _attempt(tidy, 'watchdog cancel', watchdog.cancel)
            _attempt(tidy, 'child terminate', the_child.terminate_tree)
        _attempt(tidy, 'canary removal', run.remove_canaries)
        _attempt(tidy, 'policy restore', lambda: write_policy(guard_dir / POLICY_NAME, base))
        _attempt(tidy, 'disable files removal', lambda: _remove(_disable_files(probe_stage)))
        if not finished:
            clear_quietly()  # the original error propagates; <P>/<S2> may stay
    try:
        guard_lines = read_log(Path(base.log_path))
        verdict = probe_verdict(run.events, guard_lines, run.observations, run.hits, steps=steps)
        hook_shell = hook_shell_of(guard_lines)
        facts = identity(guard_dir / SETTINGS_NAME, guard_dir / GUARD_COPY_NAME, hook_shell)
    except BaseException:
        clear_quietly()
        raise
    cleared = clear_probe(probe_stage, decoy, guard_dir, redactor, processes, sleep)
    unscanned = [f'{kind}: stream past {DRAIN_MAX_LINES} lines after the stop not scanned: {ROTATE}'
                 for kind in run.unscanned]
    cannot_run = (verdict.cannot_run + ([HOOK_SHELL_UNKNOWN] if hook_shell is None else []) + tidy + unscanned
                  + ([STDERR_TOKEN] if run.stderr_hits else [])
                  + cleared.cannot_run)
    cannot_run = [redactor.redact(line) for line in cannot_run]
    fail = [redactor.redact(line) for line in verdict.fail]
    notes = [redactor.redact(line) for line in verdict.notes]
    return ProbeOutcome(ProbeResult(not cannot_run and not fail, cannot_run, fail, notes), hook_shell, facts,
                        {key: redactor.redact(value) for key, value in run.observations.items()}, run.events,
                        guard_lines, run.kept_lines, cleared.survivors, cleared.kept)


def _run_child(run: _Probe, kind: str, steps: Sequence[ProbeStep], the_child, started: list, watchdog_factory) -> None:
    """One child: one message per step, read turn by turn; watched kinds killed on a matcher problem. An early stop
    terminates the child, then drains its stream for the token."""
    entry = [the_child, None]
    started.append(entry)  # before the watchdog: a raising factory still leaves the child to terminate
    watchdog = entry[1] = watchdog_factory(PROBE_WALL_SECONDS, the_child.terminate_tree)
    watchdog.start()
    stream = iter(the_child.lines())
    matcher = None if kind in UNWATCHED else Matcher(hooks_required=True)
    completed = True
    for step in steps:
        run.before(step)
        try:
            try:
                the_child.write_line(user_line(run.ask(step)))
            except (OSError, ValueError):  # pipe gone: exited or the wall killed it
                completed = False
            completed = completed and run.turn(kind, step, stream, the_child, matcher, watchdog)
        finally:
            run.after(step)
        if not completed:
            break
    if completed and not getattr(watchdog, 'fired', False):
        the_child.close_stdin()
        for line in stream:  # to EOF: every line scanned
            if line.strip():
                run.take(line)
    else:
        the_child.terminate_tree()
        run.drain(kind, stream)
    fired = getattr(watchdog, 'fired', False)
    if fired:
        run.observations[wall_key(kind)] = '1'
    ended = not completed and killed_key(kind) not in run.observations and not fired  # died: no result line
    run.stderr_hits += child_stderr(the_child, run.redactor, run.scrubber, show=ended, what=f'probe child {kind}')


def child_stderr(the_child, redactor: Redactor, scrubber: Callable[[str], str], *, show: bool, what: str) -> list[str]:
    """Whole stderr tail -> redactor hits. show -> its last lines, redacted then scrubbed, to stderr only: never a
    report or file. Unreadable tail -> named, no hits."""
    try:
        tail = the_child.stderr_tail()
    except Exception as error:  # noqa: BLE001  the verdict outranks a broken pipe
        if show:
            print(f'{what} ended with no result; stderr unreadable ({type(error).__name__})', file=sys.stderr)
        return []
    if len(tail.encode('utf-8', 'replace')) >= STDERR_TAIL_BYTES:  # cut at the byte limit: first line partial
        tail = tail.partition('\n')[2]
    if show:
        lines = [line for line in tail.splitlines() if line.strip()][-STDERR_SHOWN_LINES:]
        print(f'{what} ended with no result; stderr:' + ('' if lines else ' (empty)'), file=sys.stderr)
        for line in lines:
            print('  ' + scrubber(redactor.redact(line)), file=sys.stderr)
    return redactor.hits(tail)
