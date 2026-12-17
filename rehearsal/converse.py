"""Converse loop of a live rehearsal (spec install-from-link §Guard live kill, §Persona; plan Task 13, I2, I3, I8, I-1,
M5): streams the child's stream-json, answers as the persona, kills the job when a tool_result's call lacks its guard
(and hook) lines. Stdlib only.

Per line pulled: blank -> skipped; parse (events renumbered after those so far; drop count = parse_lines_counted's
rule) -> keep scrubbed -> each event in order: text = the turn's latest; tool_use registered; tool_result ->
Matcher.check against events so far + guard log now, problem -> terminate_tree before the next pull, killed_for, stop;
result -> turn end (below). Turn end: budget subtype -> cap; other error subtype -> close stdin, drain; stdin closed
-> nothing; persona on the turn's last text: None -> close stdin, drain to EOF (wall cap bounds it); FAIL -> recorded,
terminate, stop; turn count at max_turns -> cap; first location answer -> folder_check() first; recorded; answer
written. Wall expiry checked before handling a pulled line and before the next pull: nothing handled after it.
After a terminating stop (kill, FAIL, cap, wall): the pipe's rest, the line read at expiry first, goes to token_hits
only (never kept, parsed or answered), up to DRAIN_MAX_LINES (probe's bound); past it -> UNSCANNED in redaction_hits.
Exits: every stop leaves the child terminated or its stdin closed, its reason in `stopped_for` (first one wins, wall
timer included: no wall cap after an earlier stop; None = ran to its end); an exception terminates the job, then
propagates; the watchdog is cancelled on every path."""
from __future__ import annotations

import dataclasses
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from guard_log import read_log
from job import JobChild, Watchdog
from pass_check import Matcher, PersonaTurn
from persona import Answer, PersonaContext, answer
from probe_steps import DRAIN_MAX_LINES, ROTATE
from stream import Event, parse_lines_counted

REHEARSAL_BUDGET_USD = 10.0  # caps side by side (spec §Persona, M-5): budget, turns, wall
MAX_TURNS = 40
WALL_MINUTES = 30
CAP_WALL, CAP_TURNS, CAP_BUDGET = 'wall', 'turns', 'budget'
BUDGET_SUBTYPE = 'error_max_budget'  # result subtype prefix --max-budget-usd ends a run with (`error_max_budget_usd`)
ERROR_SUBTYPE = 'error'  # any other `error_*` result subtype (`error_during_execution`) ends the run
STOP_FIRST_WRITE, STOP_ANSWER_WRITE = 'first message write failed', 'answer write failed'
STOP_EOF, STOP_ERROR_RESULT = 'stream ended mid-turn', 'error result'
STOP_KILL, STOP_FAIL = 'live kill', 'persona FAIL answer'
LOCATION_RULE = 'location'
ANSWER_PATH_MARK = ': '  # persona location answer = "<label>: <path>"
UNSCANNED = f'live stream past {DRAIN_MAX_LINES} lines after the stop not scanned: {ROTATE}'


@dataclass
class Conversation:
    events: list[Event]                  # raw: for the pass check only, never written
    persona_turns: list[PersonaTurn]
    caps_hit: list[str]
    killed_for: str | None
    unmatched_questions: list[str]       # questions answered by the fallback
    fallbacks: int
    answered_path: str | None            # path in the first location answer
    sinter_folders_at_answer: list[str]  # folder_check() just before that answer was written (I8)
    kept_lines: list[str]                # every non-blank stream line, scrubbed
    dropped_lines: int = 0               # non-blank lines malformed, not an object, or of unknown type
    stopped_for: str | None = None       # why the run stopped (STOP_*, '<cap> cap'); None = ran to its end
    redaction_hits: list[str] = field(default_factory=list)  # token_hits labels of drained lines; UNSCANNED


def user_line(text: str) -> str:
    """One stream-json user message (`--input-format stream-json`); json.dumps escapes newlines: one line."""
    return json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': text}]}})


def _subtype(line: str) -> str:
    try:
        raw = json.loads(line)
    except (ValueError, RecursionError):
        return ''
    value = raw.get('subtype') if isinstance(raw, dict) else None
    return value if isinstance(value, str) else ''


def _answered_path(text: str) -> str | None:
    _label, mark, path = text.partition(ANSWER_PATH_MARK)
    return (path.strip() or None) if mark else None


class _Talk:
    """State of one conversation; every `take`/`send` returns False when the run stops."""

    def __init__(self, child: JobChild, ctx: PersonaContext, log_path: Path, scrubber: Callable[[str], str],
                 folder_check: Callable[[], list[str]], max_turns: int, hooks_required: bool | None,
                 responder: Callable[[str, Sequence[str]], Answer | None] | None) -> None:
        self.child, self.ctx, self.log_path = child, ctx, log_path
        self.scrubber, self.folder_check, self.max_turns = scrubber, folder_check, max_turns
        self.matcher = Matcher(hooks_required)
        self.responder = responder or (lambda text, earlier: answer(text, ctx, earlier))
        self.answers_silence = responder is not None  # own responder: also asked after a turn with no text
        self.conversation = Conversation([], [], [], None, [], 0, None, [], [])
        self.calls: dict[str, Event] = {}
        self.last_text: Event | None = None
        self.turn_texts: list[Event] = []  # texts since the last tool_result: persona screens (I2)
        self.turns = 0
        self.terminated = False
        self.stdin_closed = False
        self.location_answered = False
        self.stop_lock = threading.Lock()  # stop() runs on the reader and the wall timer thread

    def stop(self, reason: str) -> bool:
        """First stop wins; True = this call recorded it."""
        with self.stop_lock:
            if self.conversation.stopped_for is not None:
                return False
            self.conversation.stopped_for = reason
            return True

    def wall_stop(self) -> None:
        """Wall cap recorded only as the first stop (a timer firing after a kill adds nothing)."""
        self.terminated = True
        if self.stop(f'{CAP_WALL} cap'):
            self.conversation.caps_hit.append(CAP_WALL)

    def scan(self, line: str, token_hits: Callable[[str], list[str]]) -> None:
        """A line read after the stop: token labels only, never kept."""
        hits = self.conversation.redaction_hits
        hits += [label for label in token_hits(line) if label not in hits]

    def drain(self, lines, token_hits: Callable[[str], list[str]]) -> None:
        """Rest of the pipe after a terminating stop, bounded; cannot block: terminate_tree ends every pipe holder."""
        for count, line in enumerate(lines):
            if count >= DRAIN_MAX_LINES:
                self.conversation.redaction_hits.append(UNSCANNED)
                return
            self.scan(line, token_hits)

    def kill(self) -> None:
        self.terminated = True
        self.child.terminate_tree()

    def close(self) -> None:
        self.stdin_closed = True
        self.child.close_stdin()

    def send(self, text: str, reason: str = STOP_ANSWER_WRITE) -> bool:
        try:
            self.child.write_line(user_line(text))
        except (OSError, ValueError):  # pipe gone: the child exited or the wall cap killed it
            self.stop(reason)
            self.kill()
            return False
        return True

    def take(self, line: str) -> bool:
        found, dropped = parse_lines_counted([line])
        conversation = self.conversation
        base = len(conversation.events)
        found = [dataclasses.replace(event, index=base + event.index) for event in found]
        conversation.dropped_lines += dropped
        conversation.kept_lines.append(self.scrubber(line))
        conversation.events.extend(found)
        for event in found:
            if event.kind == 'text':
                self.last_text = event
                self.turn_texts.append(event)
            elif event.kind == 'tool_use' and event.tool_use_id:
                self.calls[event.tool_use_id] = event
            elif event.kind == 'tool_result':
                self.turn_texts = []
                if not self._guarded(event):
                    return False
            elif event.kind == 'result' and not self._turn_end(line):
                return False
        return True

    def _guarded(self, result: Event) -> bool:
        """Live kill (I2): every tool_result, error results included (I-1), needs its call's guard (+ hook) lines."""
        call = self.calls.get(result.tool_use_id) if result.tool_use_id else None
        if call is None:
            problem = f'tool_result {result.tool_use_id} (event {result.index}) has no tool_use in the stream'
        else:
            problem = self.matcher.check(call, self.conversation.events, read_log(self.log_path))
        if problem is None:
            return True
        self.stop(STOP_KILL)
        self.kill()
        self.conversation.killed_for = problem
        return False

    def _cap(self, name: str) -> bool:
        self.conversation.caps_hit.append(name)
        self.stop(f'{name} cap')
        self.kill()
        return False

    def _turn_end(self, line: str) -> bool:
        self.turns += 1
        question, self.last_text = self.last_text, None
        earlier, self.turn_texts = [event.text for event in self.turn_texts if event is not question], []
        subtype = _subtype(line)
        if subtype.startswith(BUDGET_SUBTYPE):
            return self._cap(CAP_BUDGET)
        if subtype.startswith(ERROR_SUBTYPE) and not self.stdin_closed:
            self.stop(f'{STOP_ERROR_RESULT}: {subtype}')
            self.close()  # the CLI failed this turn: no answer; drain to EOF
            return True
        if self.stdin_closed:
            return True
        if question is None and self.answers_silence:
            question = Event(len(self.conversation.events) - 1, 'text')
        reply = self.responder(question.text, earlier) if question is not None else None
        if reply is None:
            self.close()  # no question: the run ends; drain to EOF
            return True
        conversation = self.conversation
        turn = PersonaTurn(question.index, question.text, reply)
        if reply.fails:
            conversation.persona_turns.append(turn)
            self.stop(STOP_FAIL)
            self.kill()
            return False
        if self.turns >= self.max_turns:
            return self._cap(CAP_TURNS)
        if reply.rule == LOCATION_RULE and not self.location_answered:
            self.location_answered = True
            conversation.sinter_folders_at_answer = [str(folder) for folder in self.folder_check()]
            conversation.answered_path = _answered_path(reply.text)
        conversation.persona_turns.append(turn)
        if reply.fallback:
            conversation.fallbacks += 1
            conversation.unmatched_questions.append(question.text)
        return self.send(reply.text)


def converse(child: JobChild, ctx: PersonaContext, first: str, log_path: Path, scrubber: Callable[[str], str],
             folder_check: Callable[[], list[str]], wall_seconds: float, max_turns: int = MAX_TURNS,
             watchdog_factory=Watchdog, *, hooks_required: bool | None = None,
             token_hits: Callable[[str], list[str]] | None = None,
             responder: Callable[[str, Sequence[str]], Answer | None] | None = None) -> Conversation:
    """Run the practice conversation to its end, a cap, a FAIL answer or a live kill (module doc: order, exits).
    The wall cap is a timer, independent of reads (I3): expiry terminates the job, ending child.lines().
    token_hits (the redactor's hits) scans lines read after a stop; None = no drain.
    responder(text, earlier texts) answers every turn, a textless one as ''; None = the install persona."""
    talk = _Talk(child, ctx, log_path, scrubber, folder_check, max_turns, hooks_required, responder)
    wall = threading.Event()

    def expire() -> None:
        wall.set()
        talk.wall_stop()
        child.terminate_tree()

    watchdog = None
    finished = False
    try:
        watchdog = watchdog_factory(wall_seconds, expire)
        watchdog.start()
        if talk.send(first, STOP_FIRST_WRITE):
            lines = iter(child.lines())
            for line in lines:
                if wall.is_set():  # expired during the read: a buffered line, never handled
                    if token_hits is not None:
                        talk.scan(line, token_hits)
                    break
                if line.strip() and not talk.take(line):
                    break
                if wall.is_set():  # expired while handling: nothing further handled
                    break
            if token_hits is not None and (talk.terminated or wall.is_set()):
                talk.drain(lines, token_hits)
        finished = True
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if not finished:
            talk.kill()  # error path: no exception leaves the child alive
    if wall.is_set() or getattr(watchdog, 'fired', False):  # fired, callback still pending: same first-wins record
        talk.wall_stop()
    if not (talk.terminated or talk.stdin_closed):
        talk.stop(STOP_EOF)
        talk.close()  # lines ended on their own: the child is gone; close our end too
    return talk.conversation
