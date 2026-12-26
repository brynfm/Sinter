"""Tests for `sessions.py launch <uuid>` (j404 task 2, spec 2026-12-09 Design): the process an opened session's
terminal runs. First run or resume by its transcript; nothing started when it runs, when that is unknown, for an
unknown id, a model outside the rule, or a cmd.exe program. Every run and state answer is injected: nothing starts."""
import os
import signal
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions
import sessions_launch as launching
import sessions_opened_store as opened
import sessions_store as store
from helpers import SID_A, SID_B, SID_C, SID_D, WINDOWS, jsonl, live_record, project, title, write_transcript

STAMP = '2026-12-09T10:00:00Z'
OPENED_AT = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
FRESH = OPENED_AT + timedelta(minutes=1)  # launch's clock: the row still opening
STALE_NOW = OPENED_AT + timedelta(minutes=opened.OPEN_START_MINUTES, seconds=1)  # the row did not start
PROGRAM = Path('C:/Tools/claude.exe')


def opened_session(root, sid=SID_B, name='scout', model='opus', folder=None, stamp=STAMP):
    folder = folder or project(root)
    brief = launching.brief_copy(folder, sid)  # a first run starts only with its brief on disk
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text('Look at the harbour.', encoding='utf-8')
    with sessions._writing(folder) as conn:
        return opened.record_opening(conn, sid, name, None, 'console', model, stamp, ())


def launch(root, sid=SID_B, state='not running', program=PROGRAM, folder=None, now=FRESH):
    """Runs launch with a run that starts nothing; returns its exit code, the runs, and the states asked. `state`:
    one answer for every id, or a dict of id -> answer (others: not running)."""
    runs, asked = [], []

    def run(argv, cwd, env):
        runs.append((argv, cwd, env))
        return 7

    def state_of(current):
        asked.append(current)
        return state.get(current, 'not running') if isinstance(state, dict) else state

    finder = program if callable(program) else (lambda env: program)
    code = launching.launch(folder or project(root), sid, run, state_of, find_program=finder,
                            env={'CLAUDE_CONFIG_DIR': str(root), 'CLAUDECODE': '1', 'CLAUDE_PID': '100'}, now=now)
    return code, runs, asked


def prompt_for(folder, sid=SID_B):
    return f'Read {(folder / sessions.FILES_DIR / "opened" / f"{sid}.md").as_posix()} and follow it.'


def test_first_launch_runs_the_first_run_argv(tmp_path, capsys):
    opened_session(tmp_path)
    code, runs, asked = launch(tmp_path)
    (argv, cwd, env), = runs
    assert argv == [str(PROGRAM), '-n', 'scout', '--session-id', SID_B, '--model', 'opus', '--',
                    prompt_for(project(tmp_path))]
    assert code == 7 and cwd == project(tmp_path) and asked == [SID_B]
    assert 'CLAUDECODE' not in env and 'CLAUDE_PID' not in env and env['CLAUDE_CONFIG_DIR'] == str(tmp_path)
    launching.brief_copy(project(tmp_path), SID_B).unlink()
    assert launch(tmp_path)[:2] == (1, []) and 'the brief of scout is not there' in capsys.readouterr().out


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


def set_row_cwd(root, cwd, sid=SID_B):
    with sessions._writing(project(root)) as conn:
        conn.execute('UPDATE sessions SET cwd = ? WHERE conversation_id = ?', (cwd, sid))


def test_drive_case_only_is_a_string_check():
    """Final review I1: VS Code's terminal upper-cases its cwd's drive letter; the same folder, any platform."""
    same = launching.drive_case_only
    assert same('c:\\Dev\\Sinter', 'C:\\Dev\\Sinter') and same('C:\\Dev', 'C:\\Dev')
    assert not same('c:\\Dev\\sinter', 'C:\\Dev\\Sinter')  # any other letter: another string, never taken
    assert not same('d:\\Dev', 'C:\\Dev') and not same('', 'C:\\Dev') and not same('/dev/x', '/Dev/x')


@WINDOWS
def test_launch_runs_claude_in_the_rows_folder_when_only_the_drive_case_differs(tmp_path):
    """Final review I1: the opener's folder is c:\\..., VS Code starts launch in C:\\... (it upper-cases the drive):
    Claude Code keys folder trust by the path as written, so its child runs in the row's own string."""
    opened_session(tmp_path)
    folder = str(project(tmp_path))
    flipped = (folder[0].lower() if folder[0].isupper() else folder[0].upper()) + folder[1:]
    set_row_cwd(tmp_path, flipped)
    (_, cwd, _), = launch(tmp_path)[1]
    assert str(cwd) == flipped


def test_launch_keeps_its_own_folder_when_the_row_names_another(tmp_path):
    opened_session(tmp_path)
    for other in (str(tmp_path / 'Elsewhere'), ''):
        set_row_cwd(tmp_path, other)
        (_, cwd, _), = launch(tmp_path)[1]
        assert cwd == project(tmp_path), other


def test_launch_of_a_running_conversation_starts_nothing(tmp_path, capsys):
    opened_session(tmp_path)
    code, runs, _ = launch(tmp_path, state='running')
    assert code == 0 and runs == []
    assert 'already open in its terminal tab or window' in capsys.readouterr().out


def test_launch_of_a_running_tmux_session_names_tmux_attach(tmp_path, capsys):
    """Route D off Windows runs launch inside tmux, its session named as openrequests.ts tmuxSession names it."""
    folder = project(tmp_path)  # .../Acme: the tmux name's project part
    with sessions._writing(folder) as conn:
        opened.set_route(conn, opened.record_opening(conn, SID_D, 'Weapons', None, 'console', 'opus', STAMP, ()),
                         'vscode')
    asked = []

    def has(session):
        asked.append(session)
        return True

    code = launching.launch(folder, SID_D, lambda *args: 7, lambda current: 'running', find_program=lambda env: PROGRAM,
                            env={'CLAUDE_CONFIG_DIR': str(tmp_path)}, now=FRESH, tmux_has=has)
    out = capsys.readouterr().out
    assert code == 0 and asked == ['acme-weapons-5061669f']
    assert 'Claude: Weapons (opened)' in out and 'tmux attach -t acme-weapons-5061669f' in out
    assert launching.launch(folder, SID_D, lambda *args: 7, lambda current: 'running', env={}, now=FRESH,
                            tmux_has=lambda session: False) == 0
    assert 'tmux' not in capsys.readouterr().out  # no such tmux session here: the tab only
    assert launching.tmux_session(Path('/w/My Proj.v2'), SID_D, ' Scout: 2 ') == 'my-proj-v2-scout-2-5061669f'
    assert launching.tmux_session(Path('/w/ü'), SID_D, '...') == 'claude-5061669f-5061669f'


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


def test_a_stale_first_run_whose_name_another_holds_starts_nothing(tmp_path, capsys):
    opened_session(tmp_path)  # scout, opened at STAMP: stale at STALE_NOW, its name free for another open
    later = sessions._stamp(STALE_NOW)
    opened_session(tmp_path, sid=SID_C, name='Scout', stamp=later)  # another open took the name
    code, runs, _ = launch(tmp_path, now=STALE_NOW)
    assert code == 1 and runs == []
    assert capsys.readouterr().out.startswith('manual:')
    code, runs, _ = launch(tmp_path, now=FRESH)  # still within its start time: the name is its own
    assert code == 7 and len(runs) == 1


def test_a_stale_first_run_counts_a_running_holder_unless_it_is_closed(tmp_path):
    opened_session(tmp_path)
    opened_session(tmp_path, sid=SID_C, name='scout', stamp=sessions._stamp(STALE_NOW))
    with sessions._writing(project(tmp_path)) as conn:
        opened.mark_running(conn, opened.opened_row(conn, SID_C)['id'])
    opened_session(tmp_path, sid=SID_A, name='ships', stamp=sessions._stamp(STALE_NOW))  # another name: no matter
    for holder, started in (('running', False), ('unknown', False), ('not running', True)):
        code, runs, _ = launch(tmp_path, state={SID_C: holder}, now=STALE_NOW)
        assert bool(runs) is started and code == (7 if started else 1), holder
    write_transcript(tmp_path, SID_B, jsonl(title(SID_B, 'scout')))  # it started once: a resume, never refused
    code, runs, _ = launch(tmp_path, state={SID_C: 'running'}, now=STALE_NOW)
    assert code == 7 and runs[0][0][1] == '--resume'


@pytest.mark.parametrize('outcome, paused', [(0, False), (1, True), (RuntimeError('boom'), True)])
def test_a_failed_launch_keeps_its_console_open(tmp_path, capsys, outcome, paused):
    asked = []

    def start():
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def ask(prompt):
        asked.append(prompt)
        return ''

    if isinstance(outcome, Exception):  # a console window or a VS Code terminal tab: stdin is a terminal
        with pytest.raises(RuntimeError):
            launching.run_launch(tmp_path, {}, SID_B, start=start, ask=ask, interactive=True)
        assert 'boom' in capsys.readouterr().err  # said before the window waits
    else:
        assert launching.run_launch(tmp_path, {}, SID_B, start=start, ask=ask, interactive=True) == outcome
    assert asked == (['Press Enter to close this window.'] if paused else [])


def test_launch_outside_a_terminal_starts_nothing(tmp_path, capsys, monkeypatch):
    """Final review M2: the guard lets launch's claude lines through for a real terminal only. Stdin no terminal (an
    agent's Bash tool running the manual line): one line, exit 1, nothing started, no wait for Enter."""
    started, asked = [], []
    code = launching.run_launch(tmp_path, {}, SID_B, start=lambda: started.append(1) or 0, ask=asked.append,
                                interactive=False)
    out = capsys.readouterr().out
    assert code == 1 and started == [] and asked == []
    assert len(out.splitlines()) == 1 and 'nothing started' in out
    monkeypatch.setattr(launching, '_stdin_is_terminal', lambda: True)  # unset: its own stdin decides
    assert launching.run_launch(tmp_path, {}, SID_B, start=lambda: started.append(1) or 0, ask=asked.append) == 0
    assert started == [1]


def test_the_close_prompt_survives_a_closed_input(tmp_path):
    def ask(prompt):
        raise EOFError

    assert launching.run_launch(tmp_path, {}, SID_B, start=lambda: 1, ask=ask, interactive=True) == 1


@pytest.mark.parametrize('error, code, said', [
    (sessions.Refusal('scout is still starting: wait.'), 2, 'scout is still starting: wait.'),
    (sessions.WriteFailed('sessions.db could not be written: the disk is full.'), 1, 'the disk is full'),
    (store.StoreReadOnly(Path('/home/u/.claude/sessions.db'), 'attempt to write a readonly database'), 1,
     'is read-only here'),
])
def test_a_refusal_or_unwritable_store_says_its_line_before_the_close_prompt(tmp_path, capsys, error, code, said):
    """Ledger T2-RR-m1: the command's own words (as sessions.py main says them), never a traceback, in a window the
    user did not start by hand; then the window waits."""
    asked = []

    def start():
        raise error

    assert launching.run_launch(tmp_path, {}, SID_B, start=start, ask=asked.append, interactive=True) == code
    out, err = capsys.readouterr()
    assert said in out and 'Traceback' not in err and asked == ['Press Enter to close this window.']
