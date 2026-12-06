"""`routes` (j347 D1): the two undocumented Claude Code routes Sinter opens sessions by, checked once per installed
version: A = the `claude-vscode.editor.open` command (package.json), B = the `vscode://anthropic.claude-code/open?session=`
link (extension.js). Every extension folder is a fake one in tmp_path; home is tmp_path (conftest)."""
import json
from datetime import timedelta

import pytest

import sessions_routes
from helpers import NOW, cli

COMMAND = 'claude-vscode.editor.open'
HANDLER = 'switch(T.path){case"/install-plugin":{return}case"/open":{let O=x.get("session")??void 0;return}}'


def extension(folder, name, command=True, handler=HANDLER):
    """A fake Claude Code extension folder: package.json listing the open command (or not), extension.js holding
    `handler` (None: no extension.js)."""
    place = folder / name
    place.mkdir(parents=True)
    commands = [{'command': 'claude-vscode.editor.openLast'}] + ([{'command': COMMAND}] if command else [])
    (place / 'package.json').write_text(json.dumps({'contributes': {'commands': commands}}), encoding='utf-8')
    if handler is not None:
        (place / 'extension.js').write_text('var a=1;' + handler + 'var b=2;', encoding='utf-8')
    return place


@pytest.fixture
def home(tmp_path):
    return tmp_path


@pytest.fixture
def folder(home):
    return home / '.vscode' / 'extensions'


def env_of(home, **more):
    return {'CLAUDE_CONFIG_DIR': str(home / '.claude'), **more}


def record(home):
    return json.loads((home / '.claude' / 'sinter' / 'claude-routes.json').read_text(encoding='utf-8'))


def routes(home, capsys, fresh=False, as_json=False, now=NOW, **more):
    code = sessions_routes.run_routes(env_of(home, **more), home, now, fresh, as_json)
    return code, capsys.readouterr().out


def test_the_newest_version_wins_by_number_not_by_text(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.99-win32-x64', command=False)
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    extension(folder, 'anthropic.claude-code-2.1.300')
    extension(folder, 'someone.else-9.9.9')
    found = sessions_routes.find_extension(env_of(home), home)
    assert found is not None and found[0] == '2.1.337'
    assert found[1].name == 'anthropic.claude-code-2.1.337-win32-x64'


def test_both_routes_present_is_one_line_and_exit_0(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    code, out = routes(home, capsys)
    assert code == 0
    assert out == 'Claude Code 2.1.337: open command ok, open link ok\n'


def test_the_check_is_recorded_in_the_state_folder(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    routes(home, capsys)
    assert record(home) == {'version': '2.1.337', 'editorOpen': True, 'openLink': True,
                            'checkedAt': '2026-10-06T20:00:00Z'}


def test_no_open_command_is_gone_and_exit_1(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64', command=False)
    code, out = routes(home, capsys)
    assert code == 1
    assert out == 'Claude Code 2.1.337: open command GONE, open link ok\n'


@pytest.mark.parametrize('handler', [None, 'case"/open":{let O=x.get("prompt")}', 'x.get("session");case"/close":{}',
                                     'case"/open":{let O=x.get("prompt")}' + ' ' * 400 + 'y.get("session")'])
def test_no_open_link_handler_is_gone_and_exit_1(home, folder, capsys, handler):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64', handler=handler)
    code, out = routes(home, capsys)
    assert code == 1
    assert out == 'Claude Code 2.1.337: open command ok, open link GONE\n'


def test_a_damaged_package_json_counts_the_command_gone(home, folder, capsys):
    place = extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    (place / 'package.json').write_text('{not json', encoding='utf-8')
    code, out = routes(home, capsys)
    assert code == 1
    assert 'open command GONE' in out


def test_no_extension_folder_is_exit_3(home, capsys):
    code, out = routes(home, capsys)
    assert code == 3
    assert out.startswith('No Claude Code extension found in ')
    assert not (home / '.claude' / 'sinter' / 'claude-routes.json').exists()


def test_vscode_extensions_names_the_folder(home, tmp_path, capsys):
    elsewhere = tmp_path / 'portable' / 'extensions'
    extension(elsewhere, 'anthropic.claude-code-2.1.400-linux-x64')
    code, out = routes(home, capsys, VSCODE_EXTENSIONS=str(elsewhere))
    assert code == 0
    assert out.startswith('Claude Code 2.1.400:')


def test_the_same_version_reads_the_record_and_fresh_checks_again(home, folder, capsys):
    place = extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    routes(home, capsys)
    (place / 'extension.js').write_text('nothing here', encoding='utf-8')
    code, out = routes(home, capsys, now=NOW + timedelta(hours=1))
    assert (code, out) == (0, 'Claude Code 2.1.337: open command ok, open link ok\n')
    assert record(home)['checkedAt'] == '2026-10-06T20:00:00Z'
    code, out = routes(home, capsys, fresh=True, now=NOW + timedelta(hours=1))
    assert code == 1
    assert out == ('Claude Code 2.1.337: open command ok, open link GONE\n'
                   'changed since 2.1.337: open link ok -> GONE\n')
    assert record(home)['checkedAt'] == '2026-10-06T21:00:00Z'


def test_a_new_version_is_checked_and_a_flipped_route_is_named(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    routes(home, capsys)
    extension(folder, 'anthropic.claude-code-2.2.0-win32-x64', command=False, handler=None)
    code, out = routes(home, capsys)
    assert code == 1
    assert out == ('Claude Code 2.2.0: open command GONE, open link GONE\n'
                   'changed since 2.1.337: open command ok -> GONE, open link ok -> GONE\n')
    assert record(home)['version'] == '2.2.0'


def test_a_new_version_with_nothing_flipped_says_nothing_more(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    routes(home, capsys)
    extension(folder, 'anthropic.claude-code-2.1.338-win32-x64')
    assert routes(home, capsys) == (0, 'Claude Code 2.1.338: open command ok, open link ok\n')


def test_a_damaged_record_is_checked_again(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64')
    target = home / '.claude' / 'sinter' / 'claude-routes.json'
    target.parent.mkdir(parents=True)
    target.write_text('{broken', encoding='utf-8')
    assert routes(home, capsys) == (0, 'Claude Code 2.1.337: open command ok, open link ok\n')
    assert record(home)['version'] == '2.1.337'


def test_json_is_one_line_with_the_record_and_what_changed(home, folder, capsys):
    extension(folder, 'anthropic.claude-code-2.1.337-win32-x64', command=False)
    code, out = routes(home, capsys, as_json=True)
    assert code == 1
    assert out.count('\n') == 1
    assert json.loads(out) == {'version': '2.1.337', 'editorOpen': False, 'openLink': True,
                               'checkedAt': '2026-10-06T20:00:00Z', 'previous': None, 'changed': []}


def test_json_with_no_extension_is_exit_3(home, capsys):
    code, out = routes(home, capsys, as_json=True)
    assert code == 3
    assert json.loads(out)['version'] is None


def test_the_command_line_runs_it(tmp_path, capsys):
    extension(tmp_path / '.vscode' / 'extensions', 'anthropic.claude-code-2.1.337-win32-x64')
    assert cli(tmp_path, 'routes', '--fresh') == 0
    assert capsys.readouterr().out == 'Claude Code 2.1.337: open command ok, open link ok\n'
    assert (tmp_path / 'sinter' / 'claude-routes.json').is_file()


def test_the_markers_are_the_smallest_proof_from_2_1_337():
    assert sessions_routes.OPEN_COMMAND == COMMAND
    assert sessions_routes.OPEN_PATH_MARKER == 'case"/open":'
    assert sessions_routes.SESSION_PARAM_MARKER == '.get("session")'
