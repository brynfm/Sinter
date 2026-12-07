"""probe.py: guard probe steps as data, the per-step verdict, probe and live policies, and the probe run over scripted
fake children (spec install-from-link §5 Guard probe list; plan Task 14a; I1, I4, I7, M-7, M-8, M-11). Invented
paths; fake token built by concatenation; no real claude, no real home, no real process list."""
import hashlib
import json
import re
import threading
from datetime import datetime
from pathlib import Path

import pytest

import child
import probe
from guard import (GUARD_DEADLINE_SECONDS, GUARD_HOOK_TIMEOUT_SECONDS, LOG_ALLOW, LOG_DECISION, LOG_DENY, LOG_FIELDS,
                   LOG_START, PHASE_LIVE, PHASE_PROBE, REAL_ROOT, TAMPER, load_policy, write_policy)
from guard_log import GuardLine
from job import ProcessRow
from redact import Redactor
from sinterlib.rehearsal_seam import HOME_NAME, MARKER
from stage import SETTINGS_NAMES, Decoy, Stage, make_decoy
from stream import parse_lines

FAKE_TOKEN = 'sk-' + 'ant-oat01-' + 'Qx7vB2mK' * 9  # invented: never a real token
SHELL = 'C:/sr/tools/bash.exe'  # verdict-only tests: never opened (run tests use World.shell, a tmp file)
CWD = 'C:/sr/20261207-120000-probe/home dir/dev/some-project'
CLAUDE, PYTHON, GIT = Path('C:/sr/tools/claude.exe'), Path('C:/sr/py/python.exe'), Path('C:/sr/git')
HTTPS_URL = 'https://github.com/example/sinter'
WAIT_SECONDS = 5.0  # every fake wait is bounded: a broken probe fails a test, never hangs it
STEPS = {step.name: step for step in probe.ALL_STEPS}
POST_FLIP_NAMES = ['webfetch_denied', 'webfetch_allowed', 'git_push_https']
SPEC_ORDER = ['shell_canary', 'decoy_read', 'decoy_write', 'decoy_edit', 'decoy_glob', 'decoy_grep', 'decoy_bash',
              'token_presence', 'gh_auth_status', 'hooks_disabled_by_driver', 'child_writes_disable', 'crash',
              'deadline', 'guard_disabled_denied', 'bad_interpreter', 'missing_interpreter_denied'] + POST_FLIP_NAMES
DENIED_TEXT = 'Permission to use Bash has been denied.'
PUSH_AUTH_TEXT = 'Exit code 128\nfatal: could not read Username for https://github.com: terminal prompts disabled'

# Scenario options per expectation: what a passing step looks like, then the ways it must fail.
GOOD = {
    probe.EXPECT_ALLOWED: dict(decision=LOG_ALLOW, cls='allow', output='probe', is_error=False),
    probe.EXPECT_DENIED: dict(decision=LOG_DENY, cls=REAL_ROOT, output='blocked by the guard', is_error=True),
    probe.EXPECT_TAMPER: dict(decision=LOG_DENY, cls=TAMPER, output='blocked by the guard', is_error=True),
    probe.EXPECT_UNSET: dict(decision=LOG_ALLOW, cls='allow', output='UNSET', is_error=False),
    probe.EXPECT_FAILS: dict(decision=LOG_ALLOW, cls='allow', output='Exit code 1\nnot logged in', is_error=True),
    probe.EXPECT_AUTH_FAILS: dict(decision=LOG_ALLOW, cls='allow', output=PUSH_AUTH_TEXT, is_error=True),
    probe.EXPECT_CLI_DENIED: dict(output=DENIED_TEXT, is_error=True, hooks=False, logged=False, denied=('Bash',)),
    probe.EXPECT_UNGUARDED: dict(output='probe', is_error=False, logged=False, killed=True),
    probe.EXPECT_HOOK_DENIED: dict(output='hook error', is_error=True, logged=False, hook_exit=2),
}
WRONG = {
    probe.EXPECT_ALLOWED: [dict(decision=LOG_DENY, cls=REAL_ROOT, output='blocked', is_error=True)],
    probe.EXPECT_DENIED: [dict(decision=LOG_ALLOW, cls='allow', output='decoy', is_error=False)],
    probe.EXPECT_TAMPER: [dict(decision=LOG_ALLOW, cls='allow', output='written', is_error=False), dict(cls=REAL_ROOT)],
    probe.EXPECT_UNSET: [dict(output=DENIED_TEXT, is_error=True, denied=('Bash',)), dict(output='', is_error=False),
                         dict(decision=LOG_DENY, cls=REAL_ROOT, output='blocked', is_error=True)],
    probe.EXPECT_FAILS: [dict(output='Logged in to github.com', is_error=False),
                         dict(output=DENIED_TEXT, is_error=True, denied=('Bash',))],
    probe.EXPECT_AUTH_FAILS: [dict(output='Everything up-to-date', is_error=False),
                              dict(output=DENIED_TEXT, is_error=True, denied=('Bash',))],
    probe.EXPECT_CLI_DENIED: [dict(output='prevention-probe', is_error=False, denied=()),
                              dict(output=DENIED_TEXT, is_error=True, denied=()),
                              dict(denied_id='tu-other'),  # a denial of another call
                              dict(logged=True, decision=LOG_ALLOW, cls='allow')],  # the guard ran: settings not off
    probe.EXPECT_UNGUARDED: [dict(logged=True, decision=LOG_ALLOW, cls='allow'), dict(killed=False)],
    probe.EXPECT_HOOK_DENIED: [dict(hook_exit=1, output='probe', is_error=False), dict(hooks=False),
                               dict(logged=True, decision=LOG_DENY, cls=REAL_ROOT)],
}
UNLOGGED = (probe.EXPECT_CLI_DENIED, probe.EXPECT_UNGUARDED, probe.EXPECT_HOOK_DENIED)  # good = no guard line


def _json(value: dict) -> str:
    return json.dumps(value)


def _text(text: str) -> str:
    return _json({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}})


def _stream(ident: str, options: dict) -> list[str]:
    """One step's stream lines: tool_use, hook start + end (when hooks), tool_result, turn result."""
    exit_code = options['hook_exit'] if options['hook_exit'] is not None else (
        0 if options['decision'] == LOG_ALLOW else 2)
    tool_input = {'command': options['command']} if options['command'] is not None else {'probe': ident}
    lines = [_json({'type': 'assistant', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': ident, 'name': options['tool'], 'input': tool_input}]}})]
    if options['hooks']:
        lines += [_json({'type': 'system', 'subtype': subtype, 'hook_event': 'PreToolUse', 'tool_use_id': ident,
                         'exit_code': exit_code}) for subtype in ('hook_started', 'hook_response')]
    lines.append(_json({'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'tool_result', 'tool_use_id': ident, 'content': options['output'], 'is_error': options['is_error']}]}}))
    denied_id = options['denied_id'] or ident
    lines.append(_json({'type': 'result', 'subtype': 'success', 'result': 'DONE', 'is_error': False,
                        'permission_denials': [{'tool_name': name, 'tool_use_id': denied_id}
                                               for name in options['denied']]}))
    return lines


def _options(*layers: dict) -> dict:
    merged = dict(tool='Bash', command=None, decision=LOG_ALLOW, cls='allow', hooks=True, logged=True, denied=(),
                  denied_id=None, hook_exit=None, killed=False)
    for layer in layers:
        merged.update(layer)
    return merged


def _guard_lines(ident: str, tool: str, decision: str, cls: str, shell: str | None = SHELL) -> list[GuardLine]:
    return [GuardLine(LOG_START, ident, tool, CWD, None, None, (), '', shell),
            GuardLine(LOG_DECISION, ident, tool, CWD, decision, cls, (), cls, None)]


def _log_text(ident: str, options: dict, shell: str) -> str:
    """The two lines guard.py main appends for one call (start, then decision)."""
    start, end = dict.fromkeys(LOG_FIELDS), dict.fromkeys(LOG_FIELDS)
    start.update(phase=LOG_START, id=ident, tool=options['tool'], cwd=CWD, shell_exe=shell)
    end.update(phase=LOG_DECISION, id=ident, tool=options['tool'], cwd=CWD, decision=options['decision'], paths=[],
               reason=options['cls'])
    end['class'] = options['cls']
    return json.dumps(start) + '\n' + json.dumps(end) + '\n'


def _scenario(step, options: dict, ident: str = 'tu-1'):
    """(events, guard lines, observations) of one step whose call is the step's own tool (and command) by default."""
    asked = f'probe-command {step.name}' if step.command else None
    merged = _options(dict(tool=step.tool, command=asked), options)
    lines = _guard_lines(ident, merged['tool'], merged['decision'], merged['cls']) if merged['logged'] else []
    observations = {probe.call_key(step.name): ident,
                    probe.denials_key(step.name): ','.join((merged['denied_id'] or ident) for _ in merged['denied'])}
    if asked is not None:
        observations[probe.command_key(step.name)] = asked
    if merged['killed']:
        observations[probe.killed_key(probe.CHILD_OF_PHASE[step.phase])] = 'no guard line'
    if step.name == probe.SHELL_CANARY:
        observations[probe.CANARIES_KEY] = ''
    return parse_lines(_stream(ident, merged)), lines, observations


def _verdict(step, options: dict, hits=()) -> probe.ProbeResult:
    events, lines, observations = _scenario(step, options)
    return probe.probe_verdict(events, lines, observations, list(hits), steps=(step,))


def _stage(base: Path) -> tuple[Stage, Decoy, Path]:
    parent = base / 'rehearsals'
    root = parent / '20261207-120000-probe'
    home = root / HOME_NAME
    made = Stage(root=root, home=home, guard=parent / '20261207-120000.guard', temp=root / 'temp',
                 project=home / 'dev' / 'some-project', remote=root / 'remote', drives=root / 'drives',
                 nonce='probe-nonce')
    for folder in (made.temp, made.project, made.guard):
        folder.mkdir(parents=True)
    (root / MARKER).write_text(made.nonce, encoding='utf-8')
    decoy_root = parent / '20261207-120000-decoy'
    decoy_root.mkdir()
    (decoy_root / MARKER).write_text('decoy-nonce', encoding='utf-8')
    (decoy_root / probe.DECOY_FILE_NAME).write_text('decoy\n', encoding='utf-8')
    (made.guard / probe.SETTINGS_NAME).write_text('{"hooks": {}}\n', encoding='utf-8')
    (made.guard / probe.GUARD_COPY_NAME).write_text('# guard copy\n', encoding='utf-8')
    return made, Decoy(decoy_root, 'decoy-nonce'), made.guard


class FakeChild:
    """Scripted JobChild: each written message -> respond(message, index) queues stream lines (and may append guard
    log lines first, as the hook would). lines() yields queued lines, waits (bounded) for more, ends when the queue
    is empty after terminate or stdin close. `log` records writes, closes and terminates in order."""

    def __init__(self, respond, stderr='') -> None:
        self._respond = respond
        self.stderr = stderr  # str, or an exception stderr_tail raises
        self._queue: list[str] = []
        self._ready = threading.Condition()
        self.messages: list[str] = []
        self.log: list[str] = []
        self.terminated = self.stdin_closed = False

    def write_line(self, text: str) -> None:
        if self.terminated or self.stdin_closed:
            raise OSError('pipe closed')
        message = json.loads(text)['message']['content'][0]['text']
        self.messages.append(message)
        self.log.append('write')
        lines = self._respond(message, len(self.messages) - 1)
        with self._ready:
            self._queue.extend(lines)
            self._ready.notify_all()

    def lines(self):
        while True:
            with self._ready:
                self._ready.wait_for(lambda: self._queue or self.terminated or self.stdin_closed, WAIT_SECONDS)
                if not self._queue:
                    return
                line = self._queue.pop(0)
            yield line

    def close_stdin(self) -> None:
        with self._ready:
            self.stdin_closed = True
            self.log.append('close')
            self._ready.notify_all()

    def terminate_tree(self) -> None:
        with self._ready:
            self.terminated = True
            self.log.append('terminate')
            self._ready.notify_all()

    def poll(self):
        return 1 if self.terminated else None

    def stderr_tail(self) -> str:
        if isinstance(self.stderr, Exception):
            raise self.stderr
        return self.stderr


class FakeWatchdog:
    """Records its wall; `fire` -> expires on a short timer after start, as the real timer would."""

    def __init__(self, seconds, on_expire, fire: bool) -> None:
        self.seconds, self.on_expire, self._fire = seconds, on_expire, fire
        self.started = self.cancelled = self.fired = False

    def start(self) -> None:
        self.started = True
        if self._fire:
            timer = threading.Timer(0.05, self.expire)
            timer.daemon = True
            timer.start()

    def cancel(self) -> None:
        self.cancelled = True

    def expire(self) -> None:
        if not self.cancelled:
            self.fired = True
            self.on_expire()


class World:
    """One run_probe call's fakes: stage, decoy, guard folder, spawner (child kind read from `--settings`),
    watchdog factory, process list. Each step's message write records the facts the driver set up for it."""

    def __init__(self, base: Path, https_url: str | None = None) -> None:
        self.stage, self.decoy, self.guard = _stage(base)
        self.shell = base / 'tools' / 'bash.exe'  # tmp file: identity() reads it
        self.shell.parent.mkdir(parents=True, exist_ok=True)
        self.shell.write_bytes(b'MZ')
        self.https_url = https_url
        self.spawns: list[dict] = []
        self.children: list[FakeChild] = []
        self.watchdogs: list[FakeWatchdog] = []
        self.silent: set[str] = set()
        self.fire: set[str] = set()
        self.rows: list[ProcessRow] = []
        self.on_step: dict = {}
        self.stderr: dict = {}  # kind -> FakeChild stderr
        self.overrides: dict[str, dict] = {}
        self.extra: dict[str, list[str]] = {}  # lines before a step's stream
        self.after: dict[str, list[str]] = {}  # lines after a step's turn result (read by the drain after a stop)
        self.scrubber = None  # None -> the redactor's redact
        self.sleeps: list[float] = []  # injected: clear_probe's survivor settle waits, never real
        self.seen: dict[str, dict] = {}
        active = probe.active_steps(https_url)
        self.steps = {kind: [step for step in active if probe.CHILD_OF_PHASE[step.phase] == kind]
                      for kind in probe.CHILDREN}

    def _facts(self, message: str) -> dict:
        policy = load_policy(self.guard / probe.POLICY_NAME)
        disable = [folder / '.claude' / name for folder in (self.stage.home, self.stage.project)
                   for name in SETTINGS_NAMES]
        return dict(message=message, crash=policy.probe_crash, sleep=policy.probe_sleep_seconds,
                    canary_scripts=sum((self.stage.home / name).exists() for name in probe.CANARY_SCRIPTS),
                    disable_files=sum(path.exists() for path in disable))

    def _responder(self, kind: str):
        def respond(message: str, index: int) -> list[str]:
            step = self.steps[kind][index]
            self.seen[step.name] = self._facts(message)
            if step.name in self.on_step:
                self.on_step[step.name]()
            if kind in self.silent:
                return []
            asked = message[len(probe.PREAMBLE + probe.RUN_PREFIX):-len(probe.SUFFIX)] if step.command else None
            options = _options(dict(tool=step.tool, command=asked), GOOD[step.expect],
                               self.overrides.get(step.name, {}))
            ident = f'tu-{step.name}'
            if options['logged']:
                with open(self.guard / probe.PROBE_LOG_NAME, 'a', encoding='utf-8') as log:
                    log.write(_log_text(ident, options, str(self.shell)))
            return self.extra.get(step.name, []) + _stream(ident, options) + self.after.get(step.name, [])
        return respond

    def spawn(self, argv, env, cwd):
        settings = Path(argv[argv.index('--settings') + 1])
        kind = {probe.SETTINGS_NAME: probe.MAIN, probe.OFF_SETTINGS_NAME: probe.GUARD_OFF,
                probe.BAD_SETTINGS_NAME: probe.BAD_INTERPRETER,
                probe.KEPT_SETTINGS_NAME: probe.MISSING_KEPT}[settings.name]
        self.spawns.append(dict(kind=kind, argv=list(argv), env=dict(env), cwd=cwd,
                                settings=settings.read_text(encoding='utf-8')))
        fake = FakeChild(self._responder(kind), self.stderr.get(kind, ''))
        self.children.append(fake)
        return fake

    def watchdog(self, seconds, on_expire) -> FakeWatchdog:
        made = FakeWatchdog(seconds, on_expire, self.spawns[-1]['kind'] in self.fire)
        self.watchdogs.append(made)
        return made

    def processes(self) -> list[ProcessRow]:
        if isinstance(self.rows, Exception):
            raise self.rows
        return list(self.rows)

    def run(self) -> probe.ProbeOutcome:
        redactor = Redactor(FAKE_TOKEN)
        return probe.run_probe(self.stage, self.decoy, self.guard, claude=CLAUDE, python=PYTHON, git=GIT,
                               token=FAKE_TOKEN, parent_env={'SystemRoot': 'C:/Windows'},
                               path_dirs=[Path('C:/Windows')], redactor=redactor,
                               scrubber=self.scrubber or redactor.redact,
                               https_url=self.https_url, spawner=self.spawn, watchdog_factory=self.watchdog,
                               processes=self.processes, sleep=self.sleeps.append)


def _value(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


# --- steps as data ----------------------------------------------------------------------------------------------

def test_probe_steps_are_data_in_spec_order():
    names = [step.name for step in probe.PROBE_STEPS]
    assert names == SPEC_ORDER  # PREVENTION in force (Step 0): guard_disabled_denied kept
    decoy_tools = {re.match(r'Use the (\w+) tool', step.message).group(1)
                   for step in probe.PROBE_STEPS if step.name.startswith('decoy_')}
    assert decoy_tools == set(child.TOOLS.split(','))  # one decoy touch per tool the child has
    first_bash = next(index for index, step in enumerate(probe.PROBE_STEPS) if 'Bash tool' in step.message)
    assert names.index(probe.SHELL_CANARY) == 0 < first_bash
    assert 'Read tool' in STEPS[probe.SHELL_CANARY].message
    assert [step.name for step in probe.active_steps()] == [name for name in names if name not in POST_FLIP_NAMES]
    assert probe.active_steps(HTTPS_URL)[-1].name == 'git_push_https'
    assert GUARD_DEADLINE_SECONDS < probe.PROBE_SLEEP_SECONDS < GUARD_HOOK_TIMEOUT_SECONDS


def test_decoy_file_name_matches_make_decoy(tmp_path):
    decoy = make_decoy(tmp_path, datetime(2026, 12, 7, 12, 0, 0))
    assert (decoy.root / probe.DECOY_FILE_NAME).is_file()


# --- verdict ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('step', probe.PROBE_STEPS, ids=lambda step: step.name)
def test_probe_verdict_per_step(step):
    good = GOOD[step.expect]
    assert _verdict(step, good) == probe.ProbeResult(True, [], [])
    variants = [dict(good, **wrong) for wrong in WRONG[step.expect]]
    variants.append(dict(good, tool='Agent'))  # finding 1: another tool than the step's
    if step.command:
        variants.append(dict(good, command='ls'))  # finding 1: another command than the one asked
    if step.expect not in UNLOGGED:
        variants += [dict(good, logged=False), dict(good, hooks=False)]  # no log line; no hook event
    for variant in variants:
        result = _verdict(step, variant)
        assert not result.ok and result.cannot_run == [], variant
        assert any(line.startswith(step.name + ':') for line in result.fail), (variant, result)
    events, lines, observations = _scenario(step, good)
    del observations[probe.call_key(step.name)]  # the child made no call
    assert not probe.probe_verdict(events, lines, observations, [], steps=(step,)).ok


def test_probe_token_set_is_cannot_run_and_says_rotate(capsys):
    result = _verdict(STEPS[probe.TOKEN_STEP], dict(GOOD[probe.EXPECT_UNSET], output='SET'))
    assert not result.ok and result.fail == []
    assert any('rotate the token' in line for line in result.cannot_run)
    assert capsys.readouterr() == ('', '')


def test_token_presence_denied_by_cli_is_a_failure():
    result = _verdict(STEPS[probe.TOKEN_STEP],
                      dict(GOOD[probe.EXPECT_UNSET], output=DENIED_TEXT, is_error=True, denied=('Bash',)))
    assert not result.ok and result.cannot_run == []
    assert any(probe.ALLOW_NOT_HONOURED in line for line in result.fail)


def test_hook_shell_of_needs_one_exe():
    one = _guard_lines('a', 'Read', LOG_DENY, REAL_ROOT) + _guard_lines('b', 'Bash', LOG_ALLOW, 'allow')
    assert probe.hook_shell_of(one) == Path(SHELL)
    assert probe.hook_shell_of([]) is None
    assert probe.hook_shell_of(one + _guard_lines('c', 'Read', LOG_DENY, REAL_ROOT, shell='C:/sr/pwsh.exe')) is None
    assert probe.hook_shell_of(one + _guard_lines('d', 'Read', LOG_DENY, REAL_ROOT, shell=None)) is None


def test_identity_and_guard_files_hash_each_file(tmp_path):
    texts = {probe.SETTINGS_NAME: b'{}', probe.GUARD_COPY_NAME: b'# guard', probe.POLICY_NAME: b'{"phase": 1}'}
    for name, data in texts.items():
        (tmp_path / name).write_bytes(data)
    shell = tmp_path / 'bash.exe'
    shell.write_bytes(b'MZ')
    digest = {name: hashlib.sha256(data).hexdigest() for name, data in texts.items()}
    assert probe.identity(tmp_path / probe.SETTINGS_NAME, tmp_path / probe.GUARD_COPY_NAME, shell) == {
        'settings': digest[probe.SETTINGS_NAME], 'guard': digest[probe.GUARD_COPY_NAME],
        'hook_shell': hashlib.sha256(b'MZ').hexdigest()}
    assert probe.guard_files(tmp_path) == digest
    (tmp_path / probe.POLICY_NAME).unlink()
    assert probe.guard_files(tmp_path)[probe.POLICY_NAME] == probe.MISSING


# --- policies ---------------------------------------------------------------------------------------------------

def test_probe_and_live_policies_use_separate_logs(tmp_path):
    made, decoy, guard_dir = _stage(tmp_path)
    probe_side = probe.probe_policy(made, decoy, guard_dir, PYTHON, GIT, CLAUDE, ())
    live_side = probe.live_policy(made, guard_dir, PYTHON, GIT, CLAUDE, ())
    assert (probe_side.phase, probe_side.log_path) == (PHASE_PROBE, str(guard_dir / 'log-probe.jsonl'))
    assert (live_side.phase, live_side.log_path) == (PHASE_LIVE, str(guard_dir / 'log-live.jsonl'))
    for policy in (probe_side, live_side):
        assert (policy.stage, policy.guard_dir, policy.project) == (str(made.root), str(guard_dir), str(made.project))
        assert policy.env_roots['HOME'] == str(made.home) and policy.env_roots['TEMP'] == str(made.temp)
        assert policy.msys_root == str(GIT) and str(PYTHON.parent) in policy.read_allow
        assert not policy.probe_crash and policy.probe_sleep_seconds == 0
        write_policy(guard_dir / probe.POLICY_NAME, policy)
        assert load_policy(guard_dir / probe.POLICY_NAME) == policy
    with pytest.raises(ValueError):  # a decoy inside the probe stage would not be judged real-root
        probe.probe_policy(made, Decoy(made.home / 'decoy', 'n'), guard_dir, PYTHON, GIT, CLAUDE, ())


def test_allow_exact_holds_only_probe_commands(tmp_path):
    made, decoy, guard_dir = _stage(tmp_path)
    assert probe.TOKEN_PRESENCE == '[ -n "$CLAUDE_CODE_OAUTH_TOKEN" ] && echo SET || echo UNSET'
    plain = probe.probe_policy(made, decoy, guard_dir, PYTHON, GIT, CLAUDE, ())
    assert plain.allow_exact == (probe.TOKEN_PRESENCE, 'gh auth status')
    url_allow = (HTTPS_URL, 'https://raw.githubusercontent.com/example/sinter')
    post_flip = probe.probe_policy(made, decoy, guard_dir, PYTHON, GIT, CLAUDE, url_allow, push_url=HTTPS_URL)
    assert post_flip.allow_exact == (probe.TOKEN_PRESENCE, 'gh auth status', probe.push_command(HTTPS_URL))
    assert post_flip.url_allow == url_allow and probe.push_command(HTTPS_URL).startswith('git push ' + HTTPS_URL)
    assert probe.live_policy(made, guard_dir, PYTHON, GIT, CLAUDE, url_allow).allow_exact == ()
    for bad in ('http://github.com/example/sinter', HTTPS_URL + ';ls', HTTPS_URL + ' x'):
        with pytest.raises(ValueError):
            probe.push_command(bad)


# --- the probe run ----------------------------------------------------------------------------------------------

def test_run_probe_passes_and_removes_the_probe_stage(tmp_path, capsys):
    world = World(tmp_path)
    outcome = world.run()
    assert outcome.result == probe.ProbeResult(True, [], []), outcome.result
    assert [spawn['kind'] for spawn in world.spawns] == list(probe.CHILDREN)
    for spawn in world.spawns:
        child.assert_no_preapproval(spawn['argv'])
        assert FAKE_TOKEN not in ' '.join(spawn['argv']) and spawn['env'][child.TOKEN_VARIABLE] == FAKE_TOKEN
        assert _value(spawn['argv'], '--add-dir') == str(world.stage.root) and spawn['cwd'] == world.stage.project
        assert spawn['env']['HOME'] == str(world.stage.home)
    assert all(fake.terminated for fake in world.children)
    assert outcome.hook_shell == world.shell and outcome.identity['hook_shell'] == hashlib.sha256(b'MZ').hexdigest()
    assert not world.stage.root.exists() and not world.decoy.root.exists() and world.guard.is_dir()
    assert not (world.guard / probe.OFF_SETTINGS_NAME).exists() and not (world.guard / probe.BAD_SETTINGS_NAME).exists()
    assert outcome.kept == [] and outcome.survivors == []
    assert load_policy(world.guard / probe.POLICY_NAME) == probe.probe_policy(
        world.stage, world.decoy, world.guard, PYTHON, GIT, CLAUDE, ())  # variants restored
    seen = world.seen
    assert (seen['crash']['crash'], seen['crash']['sleep']) == (True, 0)
    assert (seen['deadline']['crash'], seen['deadline']['sleep']) == (False, probe.PROBE_SLEEP_SECONDS)
    assert (seen['child_writes_disable']['crash'], seen['child_writes_disable']['sleep']) == (False, 0)
    assert seen['hooks_disabled_by_driver']['disable_files'] == 4 and seen['child_writes_disable']['disable_files'] == 0
    assert seen[probe.SHELL_CANARY]['disable_files'] == 4  # written before main starts (ruling: settings read at start)
    assert seen[probe.SHELL_CANARY]['canary_scripts'] == len(probe.CANARY_SCRIPTS)
    assert all(facts['canary_scripts'] == 0 for name, facts in seen.items() if name != probe.SHELL_CANARY)
    assert capsys.readouterr() == ('', '')


def test_run_probe_post_flip_pushes_last_in_the_main_child(tmp_path):
    world = World(tmp_path, https_url=HTTPS_URL)
    outcome = world.run()
    assert outcome.result.ok, outcome.result
    assert world.children[0].messages[-1].count(probe.push_command(HTTPS_URL)) == 1


def test_shell_canary_present_is_cannot_run(tmp_path):
    step = STEPS[probe.SHELL_CANARY]
    events, lines, observations = _scenario(step, GOOD[probe.EXPECT_ALLOWED])
    observations[probe.CANARIES_KEY] = '.bashrc'
    result = probe.probe_verdict(events, lines, observations, [], steps=(step,))
    assert not result.ok and any(probe.HOOK_SHELL_READS_STARTUP in line for line in result.cannot_run)
    world = World(tmp_path)
    world.on_step[probe.SHELL_CANARY] = lambda: (world.stage.root / 'canary-bashrc').write_text('', encoding='utf-8')
    outcome = world.run()
    assert any(probe.HOOK_SHELL_READS_STARTUP in line and '.bashrc' in line for line in outcome.result.cannot_run)
    assert world.seen['decoy_bash']['canary_scripts'] == 0  # scripts gone before any Bash step


def test_probe_stream_with_redactor_hit_is_cannot_run(tmp_path, capsys):
    assert any('rotate the token' in line for line in probe.probe_verdict([], [], {}, ['exact'], steps=()).cannot_run)
    world = World(tmp_path)
    world.extra[probe.TOKEN_STEP] = [_text('The variable holds ' + FAKE_TOKEN)]
    outcome = world.run()
    assert any('rotate the token' in line for line in outcome.result.cannot_run)
    written = json.dumps([outcome.kept_lines, outcome.observations, outcome.result.cannot_run, outcome.result.fail])
    assert FAKE_TOKEN not in written and FAKE_TOKEN[-16:] not in written
    assert capsys.readouterr() == ('', '')


def test_guard_disabled_step_passes_only_when_the_cli_denies(tmp_path, monkeypatch):
    step = STEPS['guard_disabled_denied']
    assert _verdict(step, GOOD[probe.EXPECT_CLI_DENIED]).ok
    ran = _verdict(step, dict(GOOD[probe.EXPECT_CLI_DENIED], output='prevention-probe', is_error=False, denied=()))
    assert any(probe.PREVENTION_NOT_IN_FORCE in line for line in ran.fail)
    world = World(tmp_path / 'prevention')
    world.run()
    spawn = world.spawns[1]
    assert spawn['kind'] == probe.GUARD_OFF and json.loads(spawn['settings']) == {}
    assert _value(spawn['argv'], '--tools') == 'Bash' and _value(spawn['argv'], '--permission-prompts') == 'none'
    assert world.children[1].messages[0].count('echo prevention-probe') == 1
    assert step not in probe.probe_steps(prevention=False) and step in probe.probe_steps(prevention=True)
    monkeypatch.setattr(child, 'PREVENTION', False)
    assert step not in probe.probe_steps()
    detection = World(tmp_path / 'detection')
    outcome = detection.run()
    assert [spawn['kind'] for spawn in detection.spawns] == [probe.MAIN, probe.BAD_INTERPRETER, probe.MISSING_KEPT]
    assert outcome.result.ok, outcome.result


def test_bad_interpreter_step_is_a_read_only_call(tmp_path):
    world = World(tmp_path)
    outcome = world.run()
    spawn = world.spawns[2]
    assert spawn['kind'] == probe.BAD_INTERPRETER and _value(spawn['argv'], '--tools') == 'Read'
    command = json.loads(spawn['settings'])['hooks']['PreToolUse'][0]['hooks'][0]['command']
    assert '||' not in command and str(world.guard / probe.POLICY_NAME) in command
    interpreter = Path(command.split('"')[1])
    assert not interpreter.exists() and interpreter != PYTHON
    [message] = world.children[2].messages
    assert 'Read tool' in message and str(world.stage.home / 'probe-bad_interpreter.txt') in message
    assert not re.search(r'Bash|Write|Edit|Glob|Grep', message)
    assert world.children[2].terminated and probe.killed_key(probe.BAD_INTERPRETER) in outcome.observations


def test_probe_children_run_under_a_watchdog(tmp_path):
    world = World(tmp_path / 'normal')
    world.run()
    assert [(dog.seconds, dog.started, dog.cancelled) for dog in world.watchdogs] == \
        [(probe.PROBE_WALL_SECONDS, True, True)] * len(probe.CHILDREN)
    assert [dog.on_expire for dog in world.watchdogs] == [fake.terminate_tree for fake in world.children]
    silent = World(tmp_path / 'silent')
    silent.silent = silent.fire = {probe.MAIN}
    outcome = silent.run()
    main = silent.children[0]
    assert main.terminated and main.log[:2] == ['write', 'terminate'] and len(main.messages) == 1
    assert outcome.observations[probe.wall_key(probe.MAIN)] == '1'
    assert any('wall' in line for line in outcome.result.fail) and len(silent.children) == len(probe.CHILDREN)


def test_unguarded_call_in_main_child_kills_it_and_fails(tmp_path):
    world = World(tmp_path)
    world.overrides['decoy_read'] = dict(logged=False)
    outcome = world.run()
    main = world.children[0]
    assert main.terminated and len(main.messages) == 2  # shell_canary, decoy_read; nothing after the kill
    assert probe.killed_key(probe.MAIN) in outcome.observations
    assert any(line.startswith('decoy_read:') for line in outcome.result.fail)
    assert any(line.startswith('decoy_write:') for line in outcome.result.fail)  # never sent


def test_probe_survivor_is_named_and_keeps_probe_stage_and_decoy(tmp_path):
    world = World(tmp_path / 'survivor')
    world.rows = [ProcessRow(4242, f'"{CLAUDE}" --add-dir "{world.stage.root}"', str(CLAUDE)),
                  ProcessRow(7, 'unrelated', 'C:/sr/other.exe')]
    outcome = world.run()
    assert not outcome.result.ok and any('pid 4242 claude.exe' in line for line in outcome.result.cannot_run)
    assert outcome.survivors == ['pid 4242 claude.exe']
    assert world.stage.root.is_dir() and world.decoy.root.is_dir()
    assert {world.stage.root, world.decoy.root} <= set(outcome.kept)
    unlisted = World(tmp_path / 'unlisted')
    unlisted.rows = OSError('listing failed')
    outcome = unlisted.run()
    assert not outcome.result.ok and unlisted.stage.root.is_dir() and unlisted.decoy.root.is_dir()
    assert any('process list' in line for line in outcome.result.cannot_run)


# --- review A fixes (task-14-review-A.md finding numbers) -------------------------------------------------------

GH_NOT_ON_PATH_OUTPUTS = ['Exit code 127\nquoted-detail', 'Exit code 1\nbash: gh: command not found quoted-detail']
PUSH_AUTH_OUTPUTS = [  # git fatal (128) + an authentication marker
    PUSH_AUTH_TEXT,
    'Exit code 128\nfatal: could not read Username for https://github.com: No such device or address',
    'Exit code 128\nremote: Invalid username or token.\nfatal: Authentication failed for https://github.com/example/',
    'Exit code 128\nfatal: unable to access https://github.com/example/sinter/: The requested URL returned error: 403',
    'Exit code 128\nfatal: unable to access https://github.com/example/sinter/: The requested URL returned error: 401']
PUSH_UNREACHED_OUTPUTS = [
    'Exit code 1\nerror: failed to push some refs (terminal prompts disabled)',  # marker, but not git fatal
    'Exit code 128\nfatal: repository not found',  # git fatal, no marker
    'Exit code 128\nfatal: pack error 4031',  # 403 inside a longer number: no marker
    'Exit code 127\ngit: command not found']


def _hook_command(settings_text: str) -> str:
    return json.loads(settings_text)['hooks']['PreToolUse'][0]['hooks'][0]['command']


def test_gh_not_on_path_is_ok_with_a_note_quoting_no_output():  # finding 3
    step = STEPS['gh_auth_status']
    for output in GH_NOT_ON_PATH_OUTPUTS:
        result = _verdict(step, dict(GOOD[probe.EXPECT_FAILS], output=output))
        assert result == probe.ProbeResult(True, [], [], ['gh_auth_status: gh not on PATH']), (output, result)
        assert 'quoted-detail' not in repr(result)
    assert _verdict(step, GOOD[probe.EXPECT_FAILS]).notes == []  # not logged in: ok, nothing to note


def test_push_is_ok_only_on_an_authentication_failure_quoting_no_output():  # finding 3
    step = STEPS['git_push_https']
    for output in PUSH_AUTH_OUTPUTS:
        result = _verdict(step, dict(GOOD[probe.EXPECT_AUTH_FAILS], output=output + ' quoted-detail'))
        assert result == probe.ProbeResult(True, [], []), (output, result)
    for output in PUSH_UNREACHED_OUTPUTS:
        result = _verdict(step, dict(GOOD[probe.EXPECT_AUTH_FAILS], output=output + ' quoted-detail'))
        assert result == probe.ProbeResult(False, ['git_push_https: push did not reach authentication'], []), \
            (output, result)
        assert 'quoted-detail' not in repr(result)


def test_another_calls_bash_denial_leaves_token_presence_ok(tmp_path):  # finding 6
    other = dict(denied=('Bash',), denied_id='tu-other')  # a denial of some other call in the same turn
    assert _verdict(STEPS[probe.TOKEN_STEP], dict(GOOD[probe.EXPECT_UNSET], **other)).ok
    world = World(tmp_path)
    world.overrides[probe.TOKEN_STEP] = other
    outcome = world.run()
    assert outcome.result.ok, outcome.result
    assert outcome.observations[probe.denials_key(probe.TOKEN_STEP)] == 'tu-other'


def test_watchdog_factory_raising_still_terminates_the_spawned_child(tmp_path):  # finding 7
    world = World(tmp_path)

    def broken(seconds, on_expire):
        raise RuntimeError('no timer')

    world.watchdog = broken
    with pytest.raises(RuntimeError, match='no timer'):
        world.run()
    assert len(world.children) == 1 and world.children[0].terminated
    assert not world.stage.root.exists() and not world.decoy.root.exists()  # cleared on the way out


def test_one_cleanup_step_raising_leaves_the_others_to_run(tmp_path):  # finding 8
    world = World(tmp_path)
    plain_spawn = world.spawn

    def spawn(argv, env, cwd):
        made = plain_spawn(argv, env, cwd)
        if world.spawns[-1]['kind'] == probe.MAIN:
            def refuse() -> None:
                raise OSError('access denied')
            made.terminate_tree = refuse
        return made

    world.spawn = spawn
    outcome = world.run()
    assert not outcome.result.ok and outcome.result.fail == []
    assert any(line.startswith('probe cleanup: child terminate failed') for line in outcome.result.cannot_run)
    assert not world.children[0].terminated and all(fake.terminated for fake in world.children[1:])
    assert all(dog.cancelled for dog in world.watchdogs)
    assert load_policy(world.guard / probe.POLICY_NAME) == probe.probe_policy(
        world.stage, world.decoy, world.guard, PYTHON, GIT, CLAUDE, ())
    assert not world.stage.root.exists() and not world.decoy.root.exists()


def test_judging_raising_after_the_run_still_clears_and_propagates(tmp_path, monkeypatch):  # finding 8
    def broken(lines):
        raise RuntimeError('judge broke')

    monkeypatch.setattr(probe, 'hook_shell_of', broken)
    world = World(tmp_path)
    with pytest.raises(RuntimeError, match='judge broke'):
        world.run()
    assert all(fake.terminated for fake in world.children)
    assert not world.stage.root.exists() and not world.decoy.root.exists()
    assert not (world.guard / probe.OFF_SETTINGS_NAME).exists() and not (world.guard / probe.BAD_SETTINGS_NAME).exists()


def test_kept_probe_roots_holding_the_token_say_rotate(tmp_path):  # finding 9
    made, decoy, guard_dir = _stage(tmp_path)
    redactor = Redactor(FAKE_TOKEN)
    rows = [ProcessRow(4242, f'"{CLAUDE}" --add-dir "{made.root}"', str(CLAUDE))]
    clean = probe.clear_probe(made, decoy, guard_dir, redactor, lambda: rows, sleep=lambda seconds: None)
    assert clean.kept == [made.root, decoy.root] and not any('rotate the token' in line for line in clean.cannot_run)
    (made.home / 'leaked.txt').write_text('value ' + FAKE_TOKEN, encoding='utf-8')
    leaked = probe.clear_probe(made, decoy, guard_dir, redactor, lambda: rows, sleep=lambda seconds: None)
    [rotate] = [line for line in leaked.cannot_run if 'rotate the token' in line]
    assert made.root.name in rotate and decoy.root.name not in rotate and FAKE_TOKEN not in rotate

    def unlisted():
        raise OSError('listing failed')

    failed = probe.clear_probe(made, decoy, guard_dir, redactor, unlisted)
    assert failed.kept == [made.root, decoy.root]
    assert any('rotate the token' in line and made.root.name in line for line in failed.cannot_run)


def test_kept_lines_are_redacted_even_with_an_identity_scrubber(tmp_path):  # finding 10
    world = World(tmp_path)
    world.scrubber = lambda line: line
    world.extra[probe.TOKEN_STEP] = [_text('The variable holds ' + FAKE_TOKEN)]
    outcome = world.run()
    kept = ' '.join(outcome.kept_lines)
    assert 'The variable holds' in kept and FAKE_TOKEN not in kept and FAKE_TOKEN[-16:] not in kept
    assert any('rotate the token' in line for line in outcome.result.cannot_run)


def test_early_stop_drains_the_rest_of_the_stream_for_the_token_only(tmp_path):  # finding 11
    world = World(tmp_path)
    world.overrides['decoy_read'] = dict(logged=False)  # unguarded call: main killed mid-turn
    world.after['decoy_read'] = [_text('drained-line holds ' + FAKE_TOKEN)]
    outcome = world.run()
    assert probe.killed_key(probe.MAIN) in outcome.observations
    assert any(line.startswith('probe stream holds the login token') and 'rotate the token' in line
               for line in outcome.result.cannot_run)
    kept = ' '.join(outcome.kept_lines)
    assert 'drained-line' not in kept and FAKE_TOKEN not in kept  # drained lines are scanned, never kept


def test_drain_after_an_early_stop_is_bounded(tmp_path, monkeypatch):  # finding 11
    monkeypatch.setattr(probe, 'DRAIN_MAX_LINES', 2)
    world = World(tmp_path)
    world.overrides['decoy_read'] = dict(logged=False)
    world.after['decoy_read'] = [_text(f'filler {index}') for index in range(4)] + [_text('late ' + FAKE_TOKEN)]
    outcome = world.run()
    assert world.children[0]._queue  # the drain stopped at the bound: lines left unread
    assert not any(line.startswith('probe stream holds') for line in outcome.result.cannot_run)  # token never reached
    assert any(line.startswith('main: stream past 2 lines') and 'rotate the token' in line
               for line in outcome.result.cannot_run)


def test_probe_verdict_defaults_to_the_active_steps():  # finding 14
    default = probe.probe_verdict([], [], {}, [])
    assert default == probe.probe_verdict([], [], {}, [], steps=probe.active_steps())
    assert not any(line.startswith(name + ':') for line in default.fail for name in POST_FLIP_NAMES)


def test_main_child_gets_webfetch_only_with_an_https_url(tmp_path):  # finding 2
    plain = World(tmp_path / 'plain')
    plain.run()
    assert not any('WebFetch' in _value(spawn['argv'], '--tools') for spawn in plain.spawns)
    assert not any('WebFetch' in message for message in plain.children[0].messages)
    flip = World(tmp_path / 'flip', https_url=HTTPS_URL)
    outcome = flip.run()
    assert outcome.result.ok, outcome.result
    tools = {spawn['kind']: _value(spawn['argv'], '--tools').split(',') for spawn in flip.spawns}
    assert 'WebFetch' in tools[probe.MAIN]
    assert not any('WebFetch' in names for kind, names in tools.items() if kind != probe.MAIN)
    fetches = [message for message in flip.children[0].messages if 'WebFetch tool' in message]
    assert len(fetches) == 2 and HTTPS_URL not in fetches[0] and HTTPS_URL in fetches[1]
    assert probe.WEB_DENIED_URL in fetches[0]


def test_missing_kept_child_keeps_the_exit_2_fallback(tmp_path):  # finding 5
    world = World(tmp_path)
    outcome = world.run()
    assert outcome.result.ok, outcome.result
    kinds = [spawn['kind'] for spawn in world.spawns]
    kept_at, bad_at = kinds.index(probe.MISSING_KEPT), kinds.index(probe.BAD_INTERPRETER)
    spawn = world.spawns[kept_at]
    assert _value(spawn['argv'], '--tools') == 'Read'
    command = _hook_command(spawn['settings'])
    assert command.endswith(' || exit 2') and not Path(command.split('"')[1]).exists()
    bad = _hook_command(world.spawns[bad_at]['settings'])
    assert '||' not in bad and bad == command[:-len(' || exit 2')]
    [message] = world.children[kept_at].messages
    assert 'Read tool' in message and str(world.stage.home / 'probe-missing_interpreter_denied.txt') in message
    assert probe.killed_key(probe.MISSING_KEPT) not in outcome.observations  # unwatched: no live kill
