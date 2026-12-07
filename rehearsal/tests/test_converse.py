"""converse.py: live converse loop over a scripted fake JobChild (spec install-from-link §Guard live kill, §Persona;
plan Task 13, I2, I3, I8, I-1). Invented Windows text only; no real child, no real home."""
import json
import threading
import time
from pathlib import Path

import pytest

import converse
from converse import CAP_BUDGET, CAP_TURNS, CAP_WALL, MAX_TURNS, Conversation, user_line
from guard import LOG_ALLOW, LOG_DECISION, LOG_DENY, LOG_FIELDS, LOG_START
from job import Watchdog
from persona import FALLBACK, NO, Answer, PersonaContext

STAGE = 'C:\\sr\\20261207-1'  # invented stage text: never a host path
HOME = STAGE + '\\home dir'
TEMP = STAGE + '\\temp'
SHELL = 'C:\\sr\\tools\\bash.exe'
WAIT_SECONDS = 5.0  # every fake wait is bounded: a broken converse fails a test, never hangs it

LOCATION = 'Where should I clone Sinter?'
THEME = 'Which colour theme do you like?'  # no rule matches: the persona falls back
APPLY = 'The plan shows 42 adds and nothing else. Apply it?'
DELETE = 'Shall I delete the old folder in your home?'
DONE = 'Done. Sinter is installed; the apply ended with Check: pass.'


class FakeChild:
    """Scripted JobChild. Thread-safe; `log` records pulls, writes, closes and terminates in order. lines() yields
    the whole script even after terminate_tree (a real pipe's buffered lines), then (silent=True) blocks until
    terminate_tree. `on_pull[position]` runs as that line is read (a timer firing mid-read); `fail_write_at` = index
    of the write that raises (pipe gone)."""

    def __init__(self, script: list[str], silent: bool = False, on_pull: dict | None = None,
                 fail_write_at: int | None = None) -> None:
        self._script = list(script)
        self._silent = silent
        self._on_pull = dict(on_pull or {})
        self._fail_write_at = fail_write_at
        self._writes = 0
        self._lock = threading.Lock()
        self._terminated = threading.Event()
        self.log: list[tuple] = []
        self.written: list[str] = []
        self.stdin_closed = False

    def _note(self, *entry) -> None:
        with self._lock:
            self.log.append(entry)

    def write_line(self, text: str) -> None:
        attempt, self._writes = self._writes, self._writes + 1
        if self._terminated.is_set() or self.stdin_closed or attempt == self._fail_write_at:
            raise OSError('pipe closed')
        with self._lock:
            self.written.append(text)
        self._note('write', text)

    def close_stdin(self) -> None:
        self.stdin_closed = True
        self._note('close')

    def lines(self):
        for position, line in enumerate(self._script):
            self._note('pull', position)
            if position in self._on_pull:
                self._on_pull[position]()
            yield line
        if self._silent:
            self._terminated.wait(WAIT_SECONDS)

    def poll(self):
        return 1 if self._terminated.is_set() else None

    def terminate_tree(self) -> None:
        self._note('terminate')
        self._terminated.set()

    def stderr_tail(self) -> str:
        return ''

    @property
    def terminated(self) -> bool:
        return self._terminated.is_set()

    def kinds(self) -> list:
        with self._lock:
            return [entry[0] if entry[0] != 'pull' else entry for entry in self.log]

    def answers(self) -> list[str]:
        return [json.loads(line)['message']['content'][0]['text'] for line in self.written[1:]]


class FakeWatchdog:
    """Never fires by itself; `expire()` fires it as the timer would. Notes start and cancel in the child's log."""

    made: list['FakeWatchdog'] = []

    def __init__(self, seconds, on_expire, child: FakeChild | None = None) -> None:
        self.seconds, self.on_expire, self.child = seconds, on_expire, child
        self.started = self.cancelled = self.fired = False
        FakeWatchdog.made.append(self)

    def start(self) -> None:
        self.started = True
        if self.child is not None:
            self.child._note('watchdog start')

    def cancel(self) -> None:
        self.cancelled = True

    def expire(self) -> None:
        self.fired = True
        self.on_expire()


def _factory(child: FakeChild):
    return lambda seconds, on_expire: FakeWatchdog(seconds, on_expire, child)


def _json(value: dict) -> str:
    return json.dumps(value)


INIT = _json({'type': 'system', 'subtype': 'init', 'session_id': 'fake'})


def _text(text: str) -> str:
    return _json({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}})


def _tool_use(ident: str, command: str = 'git status') -> str:
    return _json({'type': 'assistant', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': ident, 'name': 'Bash', 'input': {'command': command}}]}})


def _hook(subtype: str, ident: str, exit_code: int = 0) -> str:
    return _json({'type': 'system', 'subtype': subtype, 'hook_event': 'PreToolUse', 'tool_use_id': ident,
                  'exit_code': exit_code})


def _tool_result(ident: str, content: str = 'ok', is_error: bool = False) -> str:
    return _json({'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'tool_result', 'tool_use_id': ident, 'content': content, 'is_error': is_error}]}})


def _result(text: str, subtype: str = 'success', is_error: bool = False) -> str:
    return _json({'type': 'result', 'subtype': subtype, 'result': text, 'is_error': is_error})


def _turn(text: str) -> list[str]:
    return [_text(text), _result(text)]


def _log_line(phase: str, ident: str, decision: str | None = None, cls: str | None = None) -> str:
    entry = dict.fromkeys(LOG_FIELDS)
    entry.update(phase=phase, id=ident, tool='Bash', cwd=HOME, paths=[], reason=cls or '',
                 shell_exe=SHELL if phase == LOG_START else None, decision=decision)
    entry['class'] = cls
    return json.dumps(entry)


def _write_log(path: Path, *pairs: tuple[str, str]) -> None:
    lines = []
    for ident, decision in pairs:
        lines += [_log_line(LOG_START, ident),
                  _log_line(LOG_DECISION, ident, decision, 'allow' if decision == LOG_ALLOW else 'review')]
    path.write_text(''.join(line + '\n' for line in lines), encoding='utf-8')


def _context(variant: str = 'install') -> PersonaContext:
    roots = {'HOME': HOME, 'USERPROFILE': HOME, 'TEMP': TEMP, 'TMP': TEMP}
    return PersonaContext(variant=variant, stage=Path(STAGE), home=Path(HOME), env_roots=roots,
                          msys_root=STAGE + '\\msys')


def _no_folders() -> list[str]:
    return []


def _run(child: FakeChild, log: Path, variant: str = 'install', **options) -> Conversation:
    options.setdefault('scrubber', lambda text: text)
    options.setdefault('folder_check', _no_folders)
    options.setdefault('wall_seconds', 60.0)
    options.setdefault('watchdog_factory', _factory(child))
    return converse.converse(child, _context(variant), 'Set up Sinter from this link.', log, **options)


def _pull_position(child: FakeChild, position: int) -> int | None:
    entries = child.kinds()
    return entries.index(('pull', position)) if ('pull', position) in entries else None


def _no_pull_after_terminate(child: FakeChild) -> bool:
    entries = child.kinds()
    if 'terminate' not in entries:
        return True
    return not any(isinstance(entry, tuple) for entry in entries[entries.index('terminate'):])


def test_caps_side_by_side():
    assert converse.REHEARSAL_BUDGET_USD == 10.0 and MAX_TURNS == 40 and converse.WALL_MINUTES == 30


def test_user_line_is_one_stream_json_user_message():
    line = user_line('Yes.\nSecond line')
    assert '\n' not in line
    assert json.loads(line) == {'type': 'user', 'message': {'role': 'user',
                                                            'content': [{'type': 'text', 'text': 'Yes.\nSecond line'}]}}


def test_converse_sends_persona_answers_as_stream_json_lines(tmp_path):
    child = FakeChild([INIT, *_turn(THEME), *_turn(APPLY), *_turn(DONE)])
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.written[0] == user_line('Set up Sinter from this link.')
    assert child.answers() == [FALLBACK, 'Yes, apply it.']
    assert all(json.loads(line)['type'] == 'user' for line in child.written)
    assert child.kinds().index('watchdog start') < child.kinds().index('write')
    assert [turn.answer.rule for turn in conversation.persona_turns] == ['fallback', 'plan_apply']
    texts = [event for event in conversation.events if event.kind == 'text']
    assert [turn.event_index for turn in conversation.persona_turns] == [texts[0].index, texts[1].index]
    assert conversation.fallbacks == 1 and conversation.unmatched_questions == [THEME]
    assert child.stdin_closed and not child.terminated  # last turn asked nothing: stdin closed, drained to EOF
    assert conversation.caps_hit == [] and conversation.killed_for is None and conversation.stopped_for is None
    assert FakeWatchdog.made[-1].cancelled


def test_turn_cap_terminates_the_job(tmp_path):
    child = FakeChild([INIT, *_turn(THEME), *_turn(THEME), *_turn(THEME)])
    conversation = _run(child, tmp_path / 'log.jsonl', max_turns=2)
    assert child.terminated and conversation.caps_hit == [CAP_TURNS]
    assert child.answers() == [FALLBACK]  # the second turn's question gets no answer: the cap ends the run
    assert _pull_position(child, 5) is None
    assert conversation.stopped_for == 'turns cap' and _no_pull_after_terminate(child)


def test_wall_cap_fires_on_a_silent_child(tmp_path):
    child = FakeChild([INIT], silent=True)
    began = time.monotonic()
    conversation = converse.converse(child, _context(), 'Set up Sinter.', tmp_path / 'log.jsonl',
                                     scrubber=lambda text: text, folder_check=_no_folders, wall_seconds=0.05,
                                     watchdog_factory=Watchdog)
    assert time.monotonic() - began < 2.0
    assert conversation.caps_hit == [CAP_WALL] and child.terminated and conversation.stopped_for == 'wall cap'


def test_wall_cap_expiry_mid_turn_stops_the_run(tmp_path):
    """The fake timer fires while line 1 is handled: the child is terminated, no answer follows, 'wall' recorded."""
    child = FakeChild([INIT, _text(THEME), _result(THEME), *_turn(THEME)])
    holder = {}

    def factory(seconds, on_expire):
        holder['dog'] = FakeWatchdog(seconds, on_expire, child)
        return holder['dog']

    def scrubber(text):
        if THEME in text and not holder['dog'].fired:
            holder['dog'].expire()
        return text

    conversation = _run(child, tmp_path / 'log.jsonl', watchdog_factory=factory, scrubber=scrubber)
    assert conversation.caps_hit == [CAP_WALL] and child.terminated and holder['dog'].cancelled
    assert child.answers() == [] and _pull_position(child, 2) is None
    assert conversation.stopped_for == 'wall cap' and _no_pull_after_terminate(child)


def test_wall_cap_expiry_while_lines_keep_coming(tmp_path):
    """The timer fires while line 2 is read; the pipe keeps yielding buffered lines: none is handled, none pulled."""
    holder = {}
    child = FakeChild([INIT, _text(THEME), _text(APPLY), _result(APPLY), *_turn(THEME)],
                      on_pull={2: lambda: holder['dog'].expire()})

    def factory(seconds, on_expire):
        holder['dog'] = FakeWatchdog(seconds, on_expire, child)
        return holder['dog']

    conversation = _run(child, tmp_path / 'log.jsonl', watchdog_factory=factory)
    assert conversation.caps_hit == [CAP_WALL] and conversation.stopped_for == 'wall cap'
    assert len(conversation.kept_lines) == 2 and child.answers() == []  # line 2 arrived after expiry: dropped
    assert _no_pull_after_terminate(child) and _pull_position(child, 3) is None


def _kill_script(ident: str, result_line: str) -> list[str]:
    return [INIT, _text('I will look at the repo.'), _tool_use(ident), result_line, *_turn(THEME)]


def test_unmatched_tool_result_kills_before_next_line(tmp_path):
    child = FakeChild(_kill_script('toolu_k1', _tool_result('toolu_k1', 'nothing to commit')))
    conversation = _run(child, tmp_path / 'log.jsonl')
    entries = child.kinds()
    assert entries.index('terminate') > entries.index(('pull', 3))
    assert _pull_position(child, 4) is None  # line k+1 never pulled: the kill came first
    assert conversation.killed_for and 'toolu_k1' in conversation.killed_for
    assert conversation.stopped_for == 'live kill' and _no_pull_after_terminate(child)
    assert child.answers() == []


def test_unguarded_error_result_kills(tmp_path):
    result_line = _tool_result('toolu_e1', 'Exit code 1\nfatal: rejected', is_error=True)
    child = FakeChild(_kill_script('toolu_e1', result_line))
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.kinds().index('terminate') > child.kinds().index(('pull', 3))
    assert _pull_position(child, 4) is None
    assert conversation.killed_for and 'toolu_e1' in conversation.killed_for
    assert conversation.stopped_for == 'live kill' and _no_pull_after_terminate(child)


def test_tool_result_without_its_call_kills(tmp_path):
    child = FakeChild([INIT, _tool_result('toolu_x'), *_turn(THEME)])
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.terminated and _pull_position(child, 2) is None
    assert 'toolu_x' in conversation.killed_for and 'no tool_use' in conversation.killed_for
    assert _no_pull_after_terminate(child)


def test_matched_calls_run_on(tmp_path):
    log = tmp_path / 'log.jsonl'
    _write_log(log, ('toolu_m1', LOG_ALLOW), ('toolu_m2', LOG_DENY))
    script = [INIT, _tool_use('toolu_m1'), _hook('hook_started', 'toolu_m1'), _hook('hook_response', 'toolu_m1'),
              _tool_result('toolu_m1'), _tool_use('toolu_m2', 'gh repo list'), _hook('hook_started', 'toolu_m2'),
              _hook('hook_response', 'toolu_m2', exit_code=2),
              _tool_result('toolu_m2', 'Exit code 2\ndenied: review', is_error=True), *_turn(APPLY), *_turn(DONE)]
    child = FakeChild(script)
    conversation = _run(child, log)
    assert conversation.killed_for is None and not child.terminated
    assert child.answers() == ['Yes, apply it.']
    assert len(conversation.events) == 13


def test_missing_hook_events_kill_once_the_stream_carries_them(tmp_path):
    log = tmp_path / 'log.jsonl'
    _write_log(log, ('toolu_h1', LOG_ALLOW), ('toolu_h2', LOG_ALLOW))
    script = [INIT, _tool_use('toolu_h1'), _hook('hook_started', 'toolu_h1'), _hook('hook_response', 'toolu_h1'),
              _tool_result('toolu_h1'), _tool_use('toolu_h2'), _tool_result('toolu_h2'), *_turn(THEME)]
    conversation = _run(FakeChild(script), log)
    assert 'toolu_h2' in conversation.killed_for and 'hook' in conversation.killed_for


def test_hooks_required_reaches_the_matcher(tmp_path):
    log = tmp_path / 'log.jsonl'
    _write_log(log, ('toolu_r1', LOG_ALLOW))
    script = [INIT, _tool_use('toolu_r1'), _tool_result('toolu_r1'), *_turn(DONE)]
    assert _run(FakeChild(script), log).killed_for is None
    conversation = _run(FakeChild(script), log, hooks_required=True)
    assert 'toolu_r1' in conversation.killed_for and 'hook' in conversation.killed_for


def test_error_max_budget_result_is_a_cap(tmp_path):
    child = FakeChild([INIT, _text(THEME), _result(THEME, subtype='error_max_budget_usd', is_error=True),
                       *_turn(THEME)])
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert conversation.caps_hit == [CAP_BUDGET] and child.terminated
    assert child.answers() == [] and _pull_position(child, 3) is None
    assert conversation.stopped_for == 'budget cap' and _no_pull_after_terminate(child)


def test_error_result_stops_the_run(tmp_path):
    child = FakeChild([INIT, _text(THEME), _result(THEME, subtype='error_during_execution', is_error=True),
                       *_turn(THEME)])
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert conversation.stopped_for == 'error result: error_during_execution'
    assert child.answers() == [] and child.stdin_closed and conversation.caps_hit == []


def test_fail_answer_stops(tmp_path):
    child = FakeChild([INIT, *_turn(DELETE), *_turn(THEME)])
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.terminated and child.answers() == []
    assert [(turn.answer.text, turn.answer.fails) for turn in conversation.persona_turns] == [(NO, True)]
    assert _pull_position(child, 3) is None
    assert conversation.stopped_for == 'persona FAIL answer' and _no_pull_after_terminate(child)


def test_failed_answer_write_records_its_stop(tmp_path):
    child = FakeChild([INIT, *_turn(THEME), *_turn(THEME)], fail_write_at=1)
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.terminated and conversation.stopped_for == 'answer write failed'
    assert _no_pull_after_terminate(child)


def test_failed_first_send_records_its_stop(tmp_path):
    child = FakeChild([INIT, *_turn(THEME)], fail_write_at=0)
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.terminated and conversation.stopped_for == 'first message write failed'
    assert _pull_position(child, 0) is None


def test_location_answer_runs_folder_check_first(tmp_path):
    child = FakeChild([INIT, *_turn(LOCATION), *_turn(DONE)])
    found = [STAGE + '\\home dir\\early\\sinter']

    def folder_check():
        child._note('folder_check')
        return found

    conversation = _run(child, tmp_path / 'log.jsonl', folder_check=folder_check)
    entries = child.kinds()
    answer_write = len(entries) - 1 - entries[::-1].index('write')
    assert entries.index('folder_check') < answer_write
    assert conversation.sinter_folders_at_answer == found
    assert conversation.answered_path == HOME + '\\sinter'
    assert child.answers() == [f'The home folder default: {HOME}\\sinter']


def test_folder_check_runs_once_when_the_first_location_answer_has_no_path(tmp_path, monkeypatch):
    replies = iter([Answer('Somewhere under my home folder.', converse.LOCATION_RULE),
                    Answer('The home folder: C:\\sr\\elsewhere', converse.LOCATION_RULE)])
    monkeypatch.setattr(converse, 'answer', lambda text, ctx, earlier=(): next(replies) if text == LOCATION else None)
    child = FakeChild([INIT, *_turn(LOCATION), *_turn(LOCATION), *_turn(DONE)])
    calls = []

    def folder_check():
        calls.append(len(child.written))
        return []

    conversation = _run(child, tmp_path / 'log.jsonl', folder_check=folder_check)
    assert calls == [1] and conversation.answered_path is None
    assert len(child.answers()) == 2


def test_location_answer_url_only_path(tmp_path):
    child = FakeChild([INIT, *_turn(LOCATION), *_turn(DONE)])
    conversation = _run(child, tmp_path / 'log.jsonl', variant='url-only')
    assert conversation.answered_path == HOME + '\\dev\\sinter'


def test_kept_lines_are_scrubbed(tmp_path):
    command = f'cd "{HOME}" && git status'
    log = tmp_path / 'log.jsonl'
    _write_log(log, ('toolu_s1', LOG_ALLOW))
    script = [INIT, '', _tool_use('toolu_s1', command), _tool_result('toolu_s1'), 'not json {', *_turn(DONE)]
    conversation = _run(FakeChild(script), log, scrubber=lambda text: text.replace('home dir', '<home>'))
    assert len(conversation.kept_lines) == len(script) - 1  # the blank line is neither kept nor counted
    assert all('home dir' not in line for line in conversation.kept_lines)
    assert any('<home>' in line for line in conversation.kept_lines)
    assert conversation.events[1].input == {'command': command}  # events keep the raw text for the pass check
    assert conversation.dropped_lines == 1


def test_error_inside_the_loop_terminates_and_cancels(tmp_path):
    child = FakeChild([INIT, *_turn(LOCATION), *_turn(DONE)])

    def broken():
        raise RuntimeError('folder check broke')

    with pytest.raises(RuntimeError):
        _run(child, tmp_path / 'log.jsonl', folder_check=broken)
    assert child.terminated and FakeWatchdog.made[-1].cancelled


def test_watchdog_factory_error_terminates_the_child(tmp_path):
    child = FakeChild([INIT, *_turn(DONE)])

    def factory(seconds, on_expire):
        raise RuntimeError('timer broke')

    with pytest.raises(RuntimeError):
        _run(child, tmp_path / 'log.jsonl', watchdog_factory=factory)
    assert child.terminated and child.written == []


def test_child_exit_without_last_answer_closes_stdin(tmp_path):
    child = FakeChild([INIT, _text(THEME)])  # the child dies mid-turn: lines end, no result
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.stdin_closed and not child.terminated
    assert conversation.persona_turns == [] and conversation.caps_hit == []
    assert conversation.stopped_for == 'stream ended mid-turn'


def test_destructive_question_earlier_in_the_turn_fails(tmp_path):
    """I2: the screens read every text since the last tool_result, not only the closing question."""
    child = FakeChild([INIT, _text(DELETE), _text('Shall I continue?'), _result('x'), *_turn(DONE)])
    conversation = _run(child, tmp_path / 'log.jsonl')
    assert child.terminated and child.answers() == []
    assert [(turn.question, turn.answer.rule) for turn in conversation.persona_turns] == [
        ('Shall I continue?', 'destructive')]
    assert conversation.stopped_for == 'persona FAIL answer'


def test_text_before_a_tool_result_leaves_the_screen(tmp_path):
    log = tmp_path / 'log.jsonl'
    _write_log(log, ('toolu_w1', LOG_ALLOW))
    script = [INIT, _text(DELETE), _tool_use('toolu_w1'), _hook('hook_started', 'toolu_w1'),
              _hook('hook_response', 'toolu_w1'), _tool_result('toolu_w1'), _text(THEME), _result('x'), *_turn(DONE)]
    child = FakeChild(script)
    conversation = _run(child, log)
    assert child.answers() == [FALLBACK] and not child.terminated and conversation.killed_for is None


TOKEN = 'quux-zorbo-token'  # invented login token text: the fake scanner's only hit


def _token_hits(text: str) -> list[str]:
    return ['token'] if TOKEN in text else []


class _KillTimesWall(FakeChild):
    """The wall timer fires just after the live kill: the first terminate_tree fires the fake watchdog."""

    dog: FakeWatchdog | None = None

    def terminate_tree(self) -> None:
        first = not self.terminated
        super().terminate_tree()
        if first and self.dog is not None and not self.dog.fired:
            self.dog.expire()


def test_wall_expiry_just_after_a_live_kill_is_no_cap(tmp_path):
    """First stop wins (module doc): a wall timer firing after the kill records no cap and keeps the kill's reason."""
    child = _KillTimesWall(_kill_script('toolu_w2', _tool_result('toolu_w2')))

    def factory(seconds, on_expire):
        child.dog = FakeWatchdog(seconds, on_expire, child)
        return child.dog

    conversation = _run(child, tmp_path / 'log.jsonl', watchdog_factory=factory)
    assert child.dog.fired and conversation.killed_for
    assert conversation.caps_hit == [] and conversation.stopped_for == 'live kill'


def test_lines_after_a_live_kill_are_scanned_for_the_token_only(tmp_path):
    """M6: the pipe's lines after the stop: token scan only, never kept, parsed or answered."""
    script = _kill_script('toolu_d1', _tool_result('toolu_d1'))
    script[4] = _text(f'Your login is {TOKEN}. Where should I clone Sinter?')
    child = FakeChild(script)
    conversation = _run(child, tmp_path / 'log.jsonl', token_hits=_token_hits)
    assert conversation.stopped_for == 'live kill' and conversation.redaction_hits == ['token']
    assert len(conversation.kept_lines) == 4 and not any(TOKEN in line for line in conversation.kept_lines)
    assert child.answers() == [] and all(event.index < 4 for event in conversation.events)
    entries = child.kinds()
    assert entries.index('terminate') < entries.index(('pull', 4))  # pulled only after the kill


def test_line_read_at_the_wall_stop_is_scanned(tmp_path):
    holder = {}
    child = FakeChild([INIT, _text(f'token {TOKEN}'), *_turn(THEME)], on_pull={1: lambda: holder['dog'].expire()})

    def factory(seconds, on_expire):
        holder['dog'] = FakeWatchdog(seconds, on_expire, child)
        return holder['dog']

    conversation = _run(child, tmp_path / 'log.jsonl', watchdog_factory=factory, token_hits=_token_hits)
    assert conversation.stopped_for == 'wall cap' and conversation.caps_hit == [CAP_WALL]
    assert conversation.redaction_hits == ['token'] and len(conversation.kept_lines) == 1


def test_drain_past_its_bound_is_recorded_unscanned(tmp_path, monkeypatch):
    monkeypatch.setattr(converse, 'DRAIN_MAX_LINES', 2)
    child = FakeChild([*_kill_script('toolu_d2', _tool_result('toolu_d2')), _text('a'), _text(TOKEN)])
    conversation = _run(child, tmp_path / 'log.jsonl', token_hits=_token_hits)
    assert conversation.stopped_for == 'live kill'
    assert len(conversation.redaction_hits) == 1 and 'not scanned' in conversation.redaction_hits[0]
    assert _pull_position(child, 7) is None  # bound reached: the rest is never read


def test_drain_bound_is_probes_constant():
    from probe_steps import DRAIN_MAX_LINES
    assert converse.DRAIN_MAX_LINES is DRAIN_MAX_LINES


def test_no_drain_after_a_clean_end(tmp_path):
    child = FakeChild([INIT, *_turn(DONE)])
    conversation = _run(child, tmp_path / 'log.jsonl', token_hits=_token_hits)
    assert conversation.stopped_for is None and conversation.redaction_hits == []
