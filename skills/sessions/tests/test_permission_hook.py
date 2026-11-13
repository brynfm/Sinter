"""`permission --hook` (j123): Claude Code's PermissionRequest hook. In an autonomous project a step that would wait on
a permission prompt is refused ("denied") and the work goes on; every other case prints nothing (the prompt shows as
today) and exits 0 (a hook failure never blocks)."""
import io
import json
from pathlib import Path

import pytest

import sessions
from helpers import cli, patch_all, project

REPO = Path(__file__).resolve().parents[3]
DENIAL = ('denied: this is an autonomous project and nobody is there to answer a permission prompt. Name this step as '
          'denied in your report, then carry on with the rest of the task another way, or record it with sessions.py '
          'ask if it cannot be done without the user.')


def asking(folder, tool_name='Bash', tool_input=None):
    return json.dumps({'session_id': 'sid', 'cwd': str(folder), 'permission_mode': 'default',
                       'hook_event_name': 'PermissionRequest', 'tool_name': tool_name,
                       'tool_input': tool_input or {'command': 'git push origin main'}})


def in_mode(root, mode, name='Acme'):
    folder = project(root, name)
    with sessions._writing(folder) as conn:
        sessions.store.set_setting(conn, 'mode', mode)
    return folder


def hook(root, monkeypatch, capsys, text):
    """`permission --hook` with `text` on stdin: (exit code, what it printed)."""
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(text.encode('utf-8'))))
    capsys.readouterr()
    code = cli(root, 'permission', '--hook')
    return code, capsys.readouterr().out


def test_an_autonomous_project_refuses_the_prompt_with_the_deny_decision(tmp_path, monkeypatch, capsys):
    folder = in_mode(tmp_path, 'autonomous')
    code, out = hook(tmp_path, monkeypatch, capsys, asking(folder))
    assert code == 0
    assert json.loads(out) == {'hookSpecificOutput': {'hookEventName': 'PermissionRequest',
                                                      'decision': {'behavior': 'deny', 'message': DENIAL}}}


def test_a_folder_inside_the_project_is_the_project(tmp_path, monkeypatch, capsys):
    folder = in_mode(tmp_path, 'autonomous')
    inner = folder / 'src' / 'deep'
    inner.mkdir(parents=True)
    assert json.loads(hook(tmp_path, monkeypatch, capsys, asking(inner))[1])['hookSpecificOutput']['decision'][
        'behavior'] == 'deny'


def test_an_attended_project_says_nothing(tmp_path, monkeypatch, capsys):
    folder = in_mode(tmp_path, 'attended')
    assert hook(tmp_path, monkeypatch, capsys, asking(folder)) == (0, '')


def test_a_project_whose_mode_was_never_set_says_nothing(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    assert hook(tmp_path, monkeypatch, capsys, asking(folder)) == (0, '')


def test_a_folder_in_no_project_says_nothing(tmp_path, monkeypatch, capsys):
    loose = tmp_path / 'loose'
    loose.mkdir()
    assert hook(tmp_path, monkeypatch, capsys, asking(loose)) == (0, '')


@pytest.mark.parametrize('tool', ['AskUserQuestion', 'ExitPlanMode'])
def test_a_question_to_the_user_is_left_to_show(tmp_path, monkeypatch, capsys, tool):
    folder = in_mode(tmp_path, 'autonomous')
    assert hook(tmp_path, monkeypatch, capsys, asking(folder, tool)) == (0, '')


@pytest.mark.parametrize('text', ['', 'not json', '[]', '{}', json.dumps({'cwd': 5, 'tool_name': 'Bash'}),
                                  json.dumps({'cwd': '', 'tool_name': 'Bash'})])
def test_unreadable_input_says_nothing_and_exits_0(tmp_path, monkeypatch, capsys, text):
    in_mode(tmp_path, 'autonomous')
    assert hook(tmp_path, monkeypatch, capsys, text) == (0, '')


def test_any_failure_says_nothing_and_exits_0(tmp_path, monkeypatch, capsys):
    folder = in_mode(tmp_path, 'autonomous')
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(asking(folder).encode('utf-8'))))
    capsys.readouterr()
    assert cli(tmp_path, 'permission', '--hook', '--no-such-flag') == 0
    assert capsys.readouterr() == ('', '')
    patch_all(monkeypatch, 'read_mode', lambda *args, **kwargs: 1 / 0)
    assert hook(tmp_path, monkeypatch, capsys, asking(folder)) == (0, '')


def test_shared_settings_register_the_permission_request_hook():
    shared = json.loads((REPO / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    assert shared['hooks']['PermissionRequest'] == [{'hooks': [{
        'type': 'command', 'command': '{python} "{claude}/skills/sessions/sessions.py" permission --hook',
        'timeout': 5}]}]
    assert list(shared['hooks']).index('PermissionRequest') > list(shared['hooks']).index('PreModelSwitch')


def test_the_texts_name_the_refusal():
    assert 'A step refused with "denied": name it in the report as denied.' in (
        REPO / 'agents' / 'lean-worker.md').read_text(encoding='utf-8')
    assert ('- A step that would wait on a permission prompt is refused ("denied") and the work goes on; the report '
            'names it.') in (REPO / 'skills' / 'sessions' / 'skill' / 'autonomous.md').read_text(encoding='utf-8')
