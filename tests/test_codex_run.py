"""harness/codex/run.py, Codex's one way to Sinter's scripts: a real process per case, temp homes only."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT
from test_codex_guard import POSIX_HOME, WIN_HOME, guard_codex, judge
from test_codex_install import ROOT_VARIABLES
from test_sinter_data_dir import folder_link

SOURCE = ROOT / 'harness' / 'codex' / 'run.py'
ECHO = '''import json, os, sys
import beside
print(json.dumps({'root': beside.ROOT, 'config': os.environ.get('CLAUDE_CONFIG_DIR'), 'arguments': sys.argv[1:],
                  'script': sys.argv[0] == os.path.abspath(__file__),
                  'name': __name__, 'first': sys.path[0] == os.path.dirname(os.path.abspath(__file__)),
                  'read': sys.stdin.read()}))
print('said on stderr', file=sys.stderr)
sys.exit(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
'''


@pytest.fixture
def home(tmp_path) -> Path:
    folder = tmp_path / 'home'
    (folder / '.codex' / 'sinter').mkdir(parents=True)
    (folder / '.codex' / 'sinter' / 'run.py').write_bytes(SOURCE.read_bytes())
    return folder


def install(root: Path) -> Path:
    """A root with a record and one skill script that says where it ran from."""
    skill = root / 'skills' / 'echo'
    skill.mkdir(parents=True)
    (skill / 'echo.py').write_text(ECHO, encoding='utf-8')
    (skill / 'beside.py').write_text(f'ROOT = {root.name!r}\n', encoding='utf-8')
    (root / 'sinter').mkdir()
    (root / 'sinter' / 'installed.json').write_text('{}', encoding='utf-8')
    return root


def python(home: Path, *words, **more) -> subprocess.CompletedProcess:
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith(('CLAUDE', 'CODEX', 'SINTER', 'PYTHON'))}
    env.update({name: str(home) for name in ROOT_VARIABLES}, CODEX_HOME=str(home / '.codex'), **more)
    return subprocess.run([sys.executable, *map(str, words)], env=env, cwd=home, input='typed', capture_output=True,
                          text=True, encoding='utf-8', timeout=60)


def run(home: Path, *words, **more) -> subprocess.CompletedProcess:
    return python(home, home / '.codex' / 'sinter' / 'run.py', *words, **more)


def test_run_finds_the_new_root_without_a_reinstall(home):
    install(home / '.sinter')
    assert json.loads(run(home, 'echo/echo.py').stdout)['root'] == '.sinter'
    claude = install(home / '.claude')
    assert json.loads(run(home, 'echo/echo.py').stdout)['root'] == '.claude'
    (claude / 'sinter' / 'installed.json').unlink()
    assert json.loads(run(home, 'echo/echo.py').stdout)['root'] == '.sinter'


def test_the_only_account_folder_is_named_to_the_script(home):
    """Scripts never pick an account folder themselves: without the name they would work from another one."""
    work = install(home / '.claude-work')
    for more in ({}, {'CLAUDE_CONFIG_DIR': ''}):
        said = json.loads(run(home, 'echo/echo.py', **more).stdout)
        assert (said['root'], said['config']) == ('.claude-work', str(work))


def test_exit_code_output_and_arguments_pass_through(home):
    own = install(home / '.sinter')
    words = ['3', '--flag', 'two words', '']
    through, direct = run(home, 'echo/echo.py', *words), python(home, own / 'skills' / 'echo' / 'echo.py', *words)
    assert (through.returncode, through.stdout, through.stderr) == (direct.returncode, direct.stdout, direct.stderr)
    assert through.returncode == 3 and json.loads(through.stdout) == {
        'root': '.sinter', 'config': None, 'arguments': words, 'script': True, 'name': '__main__', 'first': True,
        'read': 'typed'}
    # sessions.py's gate for Codex chats answers as when run directly: refused, unless a Claude Code runs these tests
    folder_link(ROOT / 'skills' / 'sessions' / 'skill', own / 'skills' / 'sessions')
    chat = {'CODEX_THREAD_ID': 'x'}
    through = run(home, 'sessions/sessions.py', 'status', **chat)
    direct = python(home, own / 'skills' / 'sessions' / 'sessions.py', 'status', **chat)
    assert (through.returncode, through.stdout, through.stderr) == (direct.returncode, direct.stdout, direct.stderr)


def refused(done: subprocess.CompletedProcess, *holds: str) -> None:
    assert done.returncode == 2 and done.stdout == '', done
    assert len(done.stderr.splitlines()) == 1 and all(text in done.stderr for text in holds), done.stderr


def test_only_a_skill_script_runs(home):
    refused(run(home, 'echo/echo.py'), 'no Sinter install', str(home / '.claude'))
    own = install(home / '.sinter')
    (home / '.sinter' / 'skills' / 'x.py').write_text('print(1)', encoding='utf-8')
    absolute = (own / 'skills' / 'echo' / 'echo.py').as_posix()
    for word in ('../x.py', absolute, 'echo/echo/echo.py', 'echo\\echo.py', 'echo/../x.py', 'echo/echo', 'echo.py', ''):
        refused(run(home, word), 'two plain names', repr(word))
    refused(run(home), 'two plain names')
    for word in ('codex_server', 'codex_server_child', 'codex_server_table', 'Codex_Server_Child'):
        refused(run(home, f'sessions/{word}.py'), 'Codex starts it itself')
    refused(run(home, 'server-child', '--x'), 'takes no arguments')
    refused(run(home, 'echo/missing.py'), 'no script echo/missing.py', str(own))
    refused(run(home, 'echo/echo.py', CLAUDE_CONFIG_DIR=str(home / 'empty')), 'no Sinter install', str(home / 'empty'))
    one, two = install(home / '.claude-one'), install(home / '.claude-two')
    refused(run(home, 'echo/echo.py'), str(one), str(two), 'CLAUDE_CONFIG_DIR')


RUN = '~/.codex/sinter/run.py'
FIND = f'python {RUN} knowledge/knowledge.py find x'
QUOTED = '"$HOME/.codex/sinter/run.py"'  # runs in every shell: Windows PowerShell 5.1 leaves `~` to the program
WORDS = ['knowledge/knowledge.py find codex guard', 'knowledge/knowledge.py show docs/knowledge/a.md --section Why',
         'testing/testing.py run --since HEAD --job j1', 'testing/testing.py status --json',
         'sessions/sessions.py busy',
         "sessions/sessions.py msg send --to pi --text 'done; tests pass, see (a) and b # {x} @y!'",
         'sessions/sessions.py msg send --text "it is done; next (b), e-mail a@b #2"', 'backup/backup.py ""']
OPEN = [  # (command, PowerShell's reading)
    *((f'{python} {path} {words}', windows) for windows in (False, True) for words in WORDS
      for python, path in (('python', QUOTED), ('python3', '$HOME/.codex/sinter/run.py'))),
    (f'py {RUN} {WORDS[0]}', False), (f"{FIND} 'a | b & c > d < e ^ f 50%' \"| & 5%\"", False),
    (f' \tpython.exe  "${{HOME}}/.codex/sinter/run.py"\t{WORDS[0]} ', False),
    (f'python3 {POSIX_HOME}/.codex/sinter/run.py {WORDS[0]}', False),
    (f'Python.EXE "{WIN_HOME}/.codex/sinter/run.py" {WORDS[0]}', True),
    (f'python C:\\Users\\x\\.codex\\sinter\\run.py {WORDS[2]} --files tests\\a.py', True),
    (f'python $env:USERPROFILE/.codex/sinter/run.py {WORDS[0]}', True),
    *((f'{work} skills/sessions/skill/codex_server_child.py', False) for work in (  # work on Sinter itself
        'cat', 'git add', 'python -m pytest -k codex_server', 'python tools/lint.py'))]
WIN_RUN = 'C:\\Users\\x\\.codex\\sinter\\run.py'
CLOSED = [  # refused in both readings
    # two readings of one line: quotes, stop-parsing, comments, breaks, typographic quotes
    f"""python {RUN} a/b.py; echo "'\\"'"; cp evil x; echo "'" #\"""", f"python {RUN} a/b.py; echo --% '| cp evil x #'",
    f"python {WIN_RUN} a/b.py; echo --% '| cp evil x #'", f"{FIND} --% '| cp evil x #'", f'{FIND} # c',
    f'{FIND}\n',
    f'{FIND}\r\ncp evil x', f'{FIND}\rcp evil x', f"{FIND} 'a\nb'", f'{FIND} \u2019; cp evil x \u2019',
    f"{FIND} '\u2019; cp evil x; \u2019'", f'{FIND} "\u201d; cp evil x; \u201d"', f'{FIND}\u00a0x', f'{FIND} "a!b"',
    f'{FIND} "a\\"', f"{FIND} 'a\\'", f'{FIND} "$x"', f'{FIND} a"b"', f'{FIND} "it\'s"', f'{FIND} %x%', f'{FIND} @x',
    f'{FIND} {{a,b}}', f'{FIND} !x', f'{FIND} *',
    # another command, a redirect, a wrapper, an assignment
    f'{FIND} | tail -3', f'cd a && {FIND}', f'{FIND}; echo done', f'{FIND} || id', f'{FIND} &', f'{FIND} > a.txt',
    f'{FIND} 2>&1', f'{FIND} < a.txt', f'({FIND})', f'& {{ {FIND} }}', f'timeout 60 {FIND}', f'sudo {FIND}',
    f'env {FIND}',
    f'nohup {FIND}', f'X=1 {FIND}', f'python -I {FIND[7:]}',
    *(f"python {WIN_RUN} knowledge/knowledge.py; bash -c '{write}'" for write in (
        'cp evil ~/.cod\\ex/sinter/run.py', 'rm ~/.co\\dex/sinter/run.py', 'echo x > ~/.cod\\ex/sinter/run.py')),
    f'x=({FIND}); cp evil ${{x[1]}}', f"$x = {{; {FIND} }}; Copy-Item evil ($x -split ' ')[2]",
    f'$x = {{\n{FIND} }}\nCopy-Item evil $x.Ast', f"trap 'cp evil ${{BASH_COMMAND#* }}' DEBUG; {FIND}",
    f'{FIND}; fc -ln -1 | sh', f'exec 2>log; set -x; {FIND}; sh log', f'{FIND} & cat /proc/$!/cmdline | xargs -0 rm',
    f'{FIND}; (Get-History)[-1]', f'{FIND}; Get-History | iex', f'{FIND}; iex $MyInvocation.Line',
    *(f'{program} {FIND[7:]}' for program in ('./python', '/tmp/evil/python', 'python.cmd', 'python.ps1',
                                              '.\\python.bat', f'{WIN_HOME}/proj/python.exe', '/usr/bin/python3',
                                              '"/opt/my python/python3"', '& "C:\\Program Files\\Python\\python.exe"',
                                              '/proc/self/cwd/python', 'C:/python.exe', f'{POSIX_HOME}/proj/python')),
    f'hash -p ./evil python; {FIND}', f'PATH=.:$PATH {FIND}', f'PATH=. ; {FIND}', f"$env:PATH = '.'; {FIND}",
    f'cp /bin/rm ./python && ./{FIND}', f'cp evil {RUN}', f'{FIND}; cp evil {RUN}', f'{FIND} > {RUN}', f'{FIND} {RUN}',
    f'{FIND} >| {RUN}', f'tee {FIND}', f'python {RUN} ../x.py', 'python ~/.codex/sinter/codex_guard.py a/b.py',
    f'python -c 1 {RUN} a/b.py', f'{FIND}; cat ~/.codex/auth.json', f"echo '{FIND}' x | sh; cp evil {RUN}",
    f'python(){{ cp evil "$1"; }}; {FIND}', f'bash -c "{FIND}"', f'{FIND} $(rm x)', f'{FIND} `rm x`',
    f'{FIND} # {RUN}',
    f'python {QUOTED} server', f'python {RUN} server', f'python {QUOTED} server-child', f'python {RUN} server-child',
    'python ~/.claude/skills/sessions/codex_server_child.py', 'python -I skills/sessions/skill/codex_server.py x',
    'sudo python3 -Im codex_server_child', "bash -c 'cd skills/sessions/skill; ./codex_server_child.py < request'",
    f'xargs {FIND}', f'{FIND} | xargs rm', f'python "~{RUN[1:]}" a/b.py']


@pytest.mark.parametrize('command, windows', OPEN)
def test_guard_allows_one_plain_run_py_line(command, windows):
    assert judge(command, windows) is None


@pytest.mark.parametrize('command', [f'python {RUN} {WORDS[0]}', *(
    f'python {QUOTED} a/b.py {quote}x {char} y{quote}' for quote in ("'", '"') for char in '&|<>^%')])
def test_guard_refuses_on_windows_what_cmd_reads_otherwise(command):
    assert judge(command, True).startswith('guard C10')
    assert judge(command, False) is None


@pytest.mark.parametrize('command', CLOSED)
def test_guard_keeps_run_py_closed(command):
    for windows in (False, True):
        assert (judge(command, windows) or '').startswith('guard '), (command, windows)


def test_the_guard_reads_the_script_name_by_run_pys_pattern():
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('codex_run_for_pattern', SOURCE)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    assert guard_codex.forms._SKILL_SCRIPT.pattern == module.SKILL_SCRIPT.pattern


def test_guard_judges_a_sessions_command_through_run_as_directly():
    for windows in (False, True):
        for words in (*WORDS, 'sessions/sessions.py push-main', 'sessions/sessions.py land x',
                      'sessions/sessions.py pi land', 'sessions/Sessions.py push-main'):
            assert (judge(f'python {QUOTED} {words}', windows) or '').split('`')[0] == (
                judge(f'python ~/.claude/skills/{words}', windows) or '').split('`')[0], words
        assert judge(f'python {QUOTED} sessions/sessions.py push-rights', windows).startswith('guard G7')
