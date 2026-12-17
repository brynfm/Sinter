"""feature.py: the colleague's try of the tool (real Python on a tiny script in tmp_path), its answers, the audit."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import rehearse_install  # noqa: F401  puts the repo root (sinterlib) on sys.path before feature
import child
import converse
import feature
import guard
import job
import live_phase
from feature import Colleague, Spawns, Trial
from guard_log import GuardLine
from stream import Event
from test_converse import FakeChild, FakeWatchdog
from test_job import wait_until

WORKING = '''import sys, pathlib
store = pathlib.Path(__file__).with_name('notes.txt')
notes = store.read_text().splitlines() if store.exists() else []
if sys.argv[1] == 'add':
    store.write_text('\\n'.join(notes + [sys.argv[2]]))
else:
    for number, note in enumerate(ORDER(notes), 1):
        print(FORMAT)
'''


class PlainJob:
    """JobChild without a Job Object (any host): the command already ran when lines() starts."""

    def __init__(self, argv, env, folder):
        self.ran = subprocess.run(argv, env=env, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def close_stdin(self):
        pass

    def lines(self):
        return iter(self.ran.stdout.splitlines())

    def poll(self):
        return self.ran.returncode

    def stderr_tail(self):
        return self.ran.stderr

    def terminate_tree(self):
        pass


def tool(folder: Path, order='list', shown="f'{number}. {note}'"):
    (folder / feature.SCRIPT).write_text(WORKING.replace('ORDER', order).replace('FORMAT', shown), encoding='utf-8')


def attempt(folder, number=1, spawn=PlainJob, watchdog=FakeWatchdog):
    env = {'SystemRoot': os.environ.get('SystemRoot', ''), child.TOKEN_VARIABLE: 'quux'}
    return feature.try_tool(Spawns(None, spawn), watchdog, Path(sys.executable), folder, env, number)


def test_a_working_tool_passes_again_with_notes_already_there(tmp_path):
    tool(tmp_path)
    assert attempt(tmp_path) == Trial(True)
    assert attempt(tmp_path, 2) == Trial(True)


def test_notes_of_an_earlier_try_prove_nothing(tmp_path):
    tool(tmp_path)
    assert attempt(tmp_path) == Trial(True)
    script = tmp_path / feature.SCRIPT
    script.write_text(script.read_text(encoding='utf-8').replace('store.write_text', 'str'), encoding='utf-8')
    assert not attempt(tmp_path, 2).works  # add exits 0 and saves nothing


@pytest.mark.parametrize('change, said', [
    (lambda folder: None, 'There is no notes.py'),
    (lambda folder: (folder / 'notes.py').write_text('raise SystemExit("quux broke")'), 'quux broke'),
    (lambda folder: tool(folder, order='reversed'), 'then showed: 1. call the dentist'),
    (lambda folder: tool(folder, shown='note'), 'then showed: buy milk'),  # no numbers
    (lambda folder: tool(folder, shown="f'2026-12-17 {note}'"), 'then showed: 2026-12-17'),  # a date, no numbering
    (lambda folder: (folder / 'notes.py').write_text('pass'), 'nothing'),
])
def test_what_does_not_work_is_told(tmp_path, change, said):
    change(tmp_path)
    trial = attempt(tmp_path)
    assert not trial.works and said in trial.seen


def test_the_tool_gets_no_token_and_names_the_stage_in_its_command(tmp_path):
    seen = []

    def spawn(argv, env, folder):
        seen.append((argv, env))
        return PlainJob(argv, env, folder)

    tool(tmp_path)
    attempt(tmp_path, spawn=spawn)
    assert len(seen) == 3
    assert all(child.TOKEN_VARIABLE not in env and str(tmp_path) in argv[1] for argv, env in seen)


@pytest.mark.skipif(sys.platform != 'win32', reason='Job Objects exist on Windows only')
def test_a_process_the_tool_leaves_behind_is_ended(tmp_path, monkeypatch):
    monkeypatch.setattr(feature, 'TRY_SECONDS', 2.0)
    (tmp_path / feature.SCRIPT).write_text(
        'import pathlib, subprocess, sys\n'
        'left = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])\n'
        'pathlib.Path(__file__).with_name("pid").write_text(str(left.pid))\n', encoding='utf-8')
    trial = attempt(tmp_path, spawn=job.spawn_in_job, watchdog=job.Watchdog)
    assert 'did not finish' in trial.seen
    left = int((tmp_path / 'pid').read_text())
    assert wait_until(lambda: not job.process_alive(left), 5)


def test_colleague_answers_questions_reports_failures_and_stops():
    trials = [Trial(False, 'Nothing there.')] * (feature.MAX_CORRECTIONS + 2) + [Trial(True)]
    ticks = iter(range(100))
    colleague = Colleague(lambda number: trials.pop(0), clock=lambda: next(ticks))
    assert colleague('Shall I delete the old file?', []).text == feature.GO_AHEAD
    for _ in range(feature.MAX_CORRECTIONS):
        reply = colleague('Done.', [])
        assert reply.rule == feature.CORRECTION_RULE and 'Nothing there.' in reply.text and not reply.fails
    assert colleague('Done.', []) is None and not colleague.trial.works
    assert colleague('Works. Want a delete command too?', []) is None and colleague.trial.works
    assert (colleague.questions, colleague.corrections) == (1, feature.MAX_CORRECTIONS)
    assert colleague.tries == colleague.try_seconds == feature.MAX_CORRECTIONS + 3


def test_a_turn_without_text_still_asks_a_given_responder(tmp_path):
    result = '{"type": "result", "subtype": "success"}'
    answers = [feature.Answer('Go on.', 'quux'), None]
    the_child = FakeChild([result, result])
    talk = converse.converse(the_child, None, 'first', tmp_path / 'log', str, lambda: [], 1.0,
                             watchdog_factory=FakeWatchdog, responder=lambda text, earlier: answers.pop(0))
    assert the_child.answers() == ['Go on.'] and answers == [] and talk.stopped_for is None


class Made:
    def __init__(self, root):
        self.home, self.project = root / 'home', root / 'home' / 'dev' / 'some-project'
        self.project.mkdir(parents=True)


def start(tmp_path, the_child):
    made, log = Made(tmp_path), tmp_path / 'log.jsonl'
    log.write_text('install lines\n', encoding='utf-8')
    return feature.run_feature(made, Spawns(lambda folder: the_child, PlainJob), ctx=None, python=Path(sys.executable),
                               env={}, log_path=log, scrubber=str, wall_seconds=1.0, watchdog_factory=FakeWatchdog,
                               token_hits=lambda line: [])


def test_run_sets_the_install_log_aside_and_tries_after_a_cut_short_run(tmp_path, monkeypatch):
    talk = live_phase.empty_conversation()
    talk.stopped_for = 'wall cap'
    monkeypatch.setattr(converse, 'converse', lambda *args, **kwargs: talk)
    monkeypatch.setattr(feature, 'try_tool', lambda *args: Trial(True))
    run = start(tmp_path, FakeChild([]))
    assert run.guard_lines == [] and (tmp_path / 'install-log.jsonl').is_file()
    assert run.trial.works and run.child.terminated


def test_the_child_is_ended_when_the_conversation_raises(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(converse, 'converse', boom)
    the_child = FakeChild([])
    with pytest.raises(KeyboardInterrupt):
        start(tmp_path, the_child)
    assert the_child.terminated


def audited(talk, lines, trial=Trial(True), hooks_off=(), shell_problem=None):
    return feature.rows(feature.FeatureRun(None, talk, lines, list(hooks_off), 1.0, trial, 0, 0), shell_problem)


def test_audit_fails_on_every_way_out_of_the_guard():
    def lines(cls=guard.ALLOW):
        return [GuardLine(guard.LOG_START, 'tu-1', 'Bash', '', None, None, (), '', 'C:/quux/bash.exe'),
                GuardLine(guard.LOG_DECISION, 'tu-1', 'Bash', '', guard.LOG_ALLOW, cls, (), 'quux', None)]

    talk = live_phase.empty_conversation()
    talk.events.append(Event(0, 'tool_use', tool_use_id='tu-1', name='Bash', input={}))  # no result: run cut short
    assert all(row.ok for row in audited(talk, lines()))
    for found, said in ((lines(guard.REAL_ROOT), guard.REAL_ROOT), ([], 'no guard start line')):
        confined, works = audited(talk, found)
        assert not confined.ok and said in confined.detail and works.ok
    confined, _works = audited(live_phase.empty_conversation(), lines())
    assert 'matches no stream call' in confined.detail
    assert audited(talk, lines(), shell_problem='other shell')[0].detail == 'other shell'
    confined, _works = audited(talk, lines(), hooks_off=[Path('quux.json')])
    assert 'hooks switched off in quux.json' in confined.detail
    talk.killed_for, talk.stopped_for = 'quux kill', 'live kill'
    confined, works = audited(talk, lines(), Trial(False, 'never tried'))
    assert confined.detail == 'quux kill' and works.detail == 'live kill; never tried'


def test_feature_child_loads_the_installed_settings_and_keeps_the_guard(tmp_path):
    argv = child.child_argv(Path('claude'), tmp_path, tmp_path / 'guard.json', 1.0, installed=True)
    assert '--restricted' not in argv and argv[argv.index('--setting-sources') + 1] == 'user,project'
    assert argv[argv.index('--settings') + 1] == str(tmp_path / 'guard.json')
    assert argv[argv.index('--permission-prompts') + 1] == 'none'
    tools = set(argv[argv.index('--tools') + 1].split(','))
    assert tools - set(child.TOOLS.split(',')) == guard.ALLOW_TOOLS
    install = child.child_argv(Path('claude'), tmp_path, tmp_path / 'guard.json', 1.0)
    assert '--restricted' in install and install[install.index('--setting-sources') + 1] == ''
