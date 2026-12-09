"""Tests for `sessions.py launch <uuid>` (j404 task 2, spec 2026-12-09 Design): the process an opened session's
terminal runs. First run or resume by its transcript; nothing started when it runs, when that is unknown, for an
unknown id, a model outside the rule, or a cmd.exe program. Every run and state answer is injected: nothing starts."""
import os
import signal
from pathlib import Path

import sessions
import sessions_launch as launching
import sessions_opened_store as opened
from helpers import SID_A, SID_B, SID_C, jsonl, live_record, project, title, write_transcript

STAMP = '2026-12-09T10:00:00Z'
PROGRAM = Path('C:/Tools/claude.exe')


def opened_session(root, sid=SID_B, name='scout', model='opus', folder=None):
    with sessions._writing(folder or project(root)) as conn:
        return opened.record_opening(conn, sid, name, None, 'console', model, STAMP, ())


def launch(root, sid=SID_B, state='not running', program=PROGRAM, folder=None):
    """Runs launch with a run that starts nothing; returns its exit code, the runs, and the states asked."""
    runs, asked = [], []

    def run(argv, cwd, env):
        runs.append((argv, cwd, env))
        return 7

    def state_of(current):
        asked.append(current)
        return state

    finder = program if callable(program) else (lambda env: program)
    code = launching.launch(folder or project(root), sid, run, state_of, find_program=finder,
                            env={'CLAUDE_CONFIG_DIR': str(root), 'CLAUDECODE': '1', 'CLAUDE_PID': '100'})
    return code, runs, asked


def prompt_for(folder, sid=SID_B):
    return f'Read {(folder / sessions.FILES_DIR / "opened" / f"{sid}.md").as_posix()} and follow it.'


def test_first_launch_runs_the_first_run_argv(tmp_path):
    opened_session(tmp_path)
    code, runs, asked = launch(tmp_path)
    (argv, cwd, env), = runs
    assert argv == [str(PROGRAM), '-n', 'scout', '--session-id', SID_B, '--model', 'opus', '--',
                    prompt_for(project(tmp_path))]
    assert code == 7 and cwd == project(tmp_path) and asked == [SID_B]
    assert 'CLAUDECODE' not in env and 'CLAUDE_PID' not in env and env['CLAUDE_CONFIG_DIR'] == str(tmp_path)


def test_first_prompt_keeps_a_path_with_spaces(tmp_path):
    folder = project(tmp_path, name='My Projekt ü')
    opened_session(tmp_path, folder=folder)
    code, runs, _ = launch(tmp_path, folder=folder)
    (argv, _, _), = runs
    assert len(argv) == 9 and argv[-1] == prompt_for(folder) and ' Projekt ü/' in argv[-1]


def test_launch_with_a_transcript_resumes(tmp_path):
    opened_session(tmp_path, model='sonnet')
    write_transcript(tmp_path, SID_B, jsonl(title(SID_B, 'scout')))
    code, runs, _ = launch(tmp_path)
    (argv, _, _), = runs
    assert argv == [str(PROGRAM), '--resume', SID_B, '--model', 'sonnet'] and code == 7


def test_launch_of_a_running_conversation_starts_nothing(tmp_path, capsys):
    opened_session(tmp_path)
    code, runs, _ = launch(tmp_path, state='running')
    assert code == 0 and runs == []
    assert 'already open in its terminal tab or window' in capsys.readouterr().out


def test_launch_when_state_is_unknown_starts_nothing(tmp_path, capsys):
    opened_session(tmp_path)
    code, runs, _ = launch(tmp_path, state='unknown')
    assert code == 1 and runs == []
    assert capsys.readouterr().out.startswith('manual:')


def test_launch_of_an_unknown_id_starts_nothing(tmp_path, capsys):
    for sid in (SID_C, 'not-an-id', SID_B):  # SID_B: forgotten, its opened state cleared
        if sid == SID_B:
            key = opened_session(tmp_path)
            with sessions._writing(project(tmp_path)) as conn:
                opened.clear_opened(conn, key)
        code, runs, asked = launch(tmp_path, sid)
        assert code == 1 and runs == [] and asked == [], sid
        assert 'nothing started' in capsys.readouterr().out


def test_launch_refuses_a_row_model_outside_the_rule(tmp_path, capsys):
    opened_session(tmp_path, model='fable')
    code, runs, asked = launch(tmp_path)
    assert code == 1 and runs == [] and asked == []
    assert 'model' in capsys.readouterr().out


def test_cmd_program_is_manual(tmp_path, capsys):
    opened_session(tmp_path)
    for program in (Path('C:/npm/claude.cmd'), Path('C:/npm/CLAUDE.BAT'), None):
        code, runs, _ = launch(tmp_path, program=program)
        assert code == 1 and runs == [], program
        assert capsys.readouterr().out.startswith('manual:'), program


def test_program_is_resolved_at_each_launch(tmp_path):
    opened_session(tmp_path)
    programs = iter([Path('C:/ext-1/claude.exe'), Path('C:/ext-2/claude.exe')])
    first = launch(tmp_path, program=lambda env: next(programs))[1]
    second = launch(tmp_path, program=lambda env: next(programs))[1]
    assert [first[0][0][0], second[0][0][0]] == [str(Path('C:/ext-1/claude.exe')), str(Path('C:/ext-2/claude.exe'))]


def test_the_launcher_ignores_ctrl_c_while_claude_runs(tmp_path):
    seen = []

    class Child:
        def wait(self):
            seen.append(signal.getsignal(signal.SIGINT))
            return 3

    def popen(argv, **options):
        seen.append((argv, options))
        return Child()

    before = signal.getsignal(signal.SIGINT)
    assert launching.run_here(['claude.exe'], tmp_path, {'A': '1'}, popen=popen) == 3
    assert seen == [(['claude.exe'], {'cwd': tmp_path, 'env': {'A': '1'}}), signal.SIG_IGN]
    assert signal.getsignal(signal.SIGINT) is before


def test_state_is_the_state_commands_answer(tmp_path):
    live_record(tmp_path)  # this process, as SID_A
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_PID': str(os.getpid())}
    assert launching.conversation_state(tmp_path, env, SID_A) == 'running'
    assert launching.conversation_state(tmp_path, env, SID_C) == 'not running'
    assert launching.conversation_state(tmp_path / 'nowhere', env, SID_A) == 'unknown'  # no records to read
