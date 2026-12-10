"""harness/antigravity/guard.py G11, Pi's budget file (j437): a shell line naming {pi_state}/models.json runs only as
one plain read. Twin of mods/guard/tests/pibudget.test.ts: the same shell cases, verbatim, the same verdicts on both
platforms (the rule reads raw text, before any parse). Antigravity has no file-tool hook: the file half is the mod's
and the Pi extension's only. Made-up paths only; `@` stands for a backslash."""
import importlib.util
import time

import pytest

from helpers import ROOT

GUARD_PATH = ROOT / 'harness' / 'antigravity' / 'guard.py'
_spec = importlib.util.spec_from_file_location('guard', GUARD_PATH)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / 'home'
    folder.mkdir()
    return folder


def judged(command, home, platform, cwd='C:/Work/App'):
    args = {'command': command.replace('@', chr(92)), 'Cwd': cwd}
    return guard.judge({'toolCall': {'name': 'run_command', 'args': args}}, home.as_posix(), platform)


REFUSED = [
    '''python -c "open(r'C:/Users/x/AppData/Local/sinter/pi/models.json','w').write('{}')"''',
    '''python -c "open(r'C:@Users@x@AppData@Local@sinter@pi@models.json','w')"''',
    "Set-Content $env:SINTER_PI_STATE@models.json '{}'",
    'echo {} > ~/.local/state/sinter/pi/models.json',
    'cp x "%SINTER_PI_STATE%/models.json"',
    'cp x ${SINTER_PI_STATE}/models.json',
    'cp x $SINTER_PI_STATE/MODELS.JSON',
    'cp x $CIDE_PI_STATE/models.json',  # an old install's variable
    'echo {} > ~/.local/state/Sinter/PI/models.json.',  # any case; Windows drops the trailing dot
    'cp x ~/.local/state/sinter/pi/x/../models.json',
    'cp x C:/Users/x/AppData/Local/cide/pi/models.json',  # an old install's state folder
    'cp x C:/Users/x/AppData/Local/sinter/pi/MODELS~1.JSO',  # its 8.3 name
    'cp x ~/.local/state/sin@ter/pi/models.json',  # Bash drops the backslash
    'cp x ~/.local/state/sinter/pi/mod@els.json',
    'cat ~/.local/state/sinter/pi/models.json > copy.json',  # a reader, then a redirect
    'cat $SINTER_PI_STATE/models.json | tee x',  # tee is no filter
    # j437 review I2: the folder and the bare name in separate words, anywhere in the line
    'cp /tmp/models.json ~/.local/state/sinter/pi/',
    'mv models.json ~/.local/state/sinter/pi/',
    'Copy-Item models.json $env:LOCALAPPDATA@sinter@pi',
    'New-Item -Force -Path $env:SINTER_PI_STATE -Name models.json -Value x',
    'cd ~/.local/state/sinter/pi && cp x models.json',
    'Join-Path $env:SINTER_PI_STATE models.json | % { Set-Content $_ x }',
    '''python -c "import os;open(os.path.join(os.environ['SINTER_PI_STATE'],'models.json'),'w')"''',
    '''python -c "import os;open(os.path.join(os.environ['LOCALAPPDATA'], 'sinter', 'pi', 'models.json'),'w')"''',
    # j437 review I3: globs and braces that can name the file or the folder
    'echo {} > ~/.local/state/sinter/pi/model[s].json',
    'cp x ~/.local/state/sinter/pi/*odels.json',
    'Set-Content $env:SINTER_PI_STATE@*.json x',
    'echo {} | tee ~/.local/state/sinter/pi/{models.json,x}',
    'tee ~/.local/state/*/pi/models.json',
    'cp x ~/.local/state/sinter/pi/models.{json,x}',
    'cp x ~/.local/state/{sinter,x}/pi/models.json',
    'cp x ~/.local/state/sinter/{pi/models.json,x}',
    'rm $SINTER_PI_STATE/*',
    # j437 re-review N1: POSIX classes in a bracket (`[:name:]`, `[=x=]`, `[.x.]`) hold `:` or `=`
    'cp x ~/.local/state/sinter/pi/mod[[:alpha:]]ls.json',
    'cp x ~/.local/state/sinter/pi/[[:lower:]]odels.json',
    'cp x ~/.local/state/sinter/pi/mod[[=e=]]ls.json',
    'cp x ~/.local/state/sinter/pi/mod[![:digit:]]ls.json',
    'cp x ~/.local/state/sinter/pi/models.js[[:alpha:]]n',
    'cp x ~/.local/state/[[:lower:]]inter/pi/models.json',
]
# j437 review I2: a shell inside the state folder, the bare name
REFUSED_INSIDE = ['echo {} > models.json', 'Set-Content models.json x']
STATE_CWD = 'C:/Users/x/AppData/Local/sinter/pi'
ALLOWED = [
    'cat ~/.local/state/sinter/pi/models.json | jq .',
    'cat C:/Users/x/AppData/Local/sinter/pi/models.json | jq .',
    'Get-Content $env:SINTER_PI_STATE/models.json',
    'cat package.json',
    'jq . models.json',  # bare, no Pi state folder
    'cp x ~/.pi/agent/models.json',  # Pi's own provider list: another file
    'cp x ~/.local/state/sinter/pi/ledger.json',
    'echo $SINTER_PI_STATE',
    'ls $env:SINTER_PI_STATE',
    'cp * pi/',  # a wildcard word and a `pi` folder in separate words: no state folder
    'echo {} > ~/.local/state/sinter/pi/ledger.json',  # `{}` expands to nothing else
    "grep '[[:alpha:]]' notes.txt",  # a POSIX class, no state folder
    'jq . ~/.local/state/sinter/pi/models.json',
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', REFUSED)
def test_g11_refuses_a_line_naming_the_pi_budget_file(command, platform, home):
    said = judged(command, home, platform) or ''
    assert 'guard G11' in said and 'Pi budget file' in said and 'sessions.py pi models budget' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', REFUSED_INSIDE)
def test_g11_refuses_the_bare_name_from_inside_the_state_folder(command, platform, home):
    said = judged(command, home, platform, STATE_CWD) or ''
    assert 'guard G11' in said and 'Pi budget file' in said and 'sessions.py pi models budget' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', ALLOWED)
def test_g11_allows_a_plain_read_of_the_pi_budget_file_and_other_files(command, platform, home):
    assert judged(command, home, platform) is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_allows_a_plain_read_from_inside_the_state_folder(platform, home):
    assert judged('cat models.json', home, platform, STATE_CWD) is None
    assert judged('jq . models.json', home, platform, STATE_CWD) is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_pi_budget_file_long_crafted_lines_are_linear(platform, home):
    for command in ('cp x ' + 'sinter/pi/' * 20000, 'cp x ' + 's*/p*/' * 20000,
                    'cp x ' + 'sinter/pi/a/../' * 10000 + 'models.json', 'cp x $SINTER_PI_STATE' + '/m*' * 30000,
                    'cp x s' + '*' * 100000 + '/pi/models.json', 'cat a/sinter/pi/models.json' + ' | sort' * 20000):
        started = time.perf_counter()
        judged(command, home, platform)
        assert time.perf_counter() - started < 1, command[:30]


def test_g11_pi_budget_file_long_glob_and_brace_lines_are_linear():
    """j437 review I3: the glob and brace forms, timed on the line check alone (pibudget.test.ts twin)."""
    for command in ('cp x ~/.local/state/sinter/pi/' + '{a,' * 30000 + '}' * 30000,
                    'cp x sinter/pi/' + '{' * 50000 + ',' + '}' * 50000,
                    'cp x sinter/pi/' + '{' * 50000 + 'a,' + '}' * 49999,
                    'cp x sinter/pi/' + '[a' * 30000 + ']',
                    'cp x sinter/pi/' + '[[:a:]' * 20000,
                    'cp x sinter/pi/' + '[[:a:]' * 6700,  # under MAX_LINE: the POSIX class scan runs
                    'cp x ' + '*/' * 30000,
                    'cp x $SINTER_PI_STATE/' + 'm*' * 50000,
                    'cp x ' + 'sinter,pi,' * 10000 + '{,' * 20000,
                    'cp x ' + 'a* ' * 30000 + 'models.json',
                    'cp x ' + 's* p* ' * 20000 + 'models.json',
                    'cp x ' + '{a,b}/' * 30000):
        started = time.perf_counter()
        guard.requests_line_refusal(command, 'C:/Users/x/AppData/Local/sinter/pi/' + 'a/' * 1000)
        assert time.perf_counter() - started < 1, command[:30]


def test_g11_pi_budget_file_texts_are_the_mods():
    """Same id and text as the Claude guard: each sentence appears verbatim in requests.ts."""
    source = (ROOT / 'mods' / 'guard' / 'hooks' / 'requests.ts').read_text(encoding='utf-8')
    for text in (guard.BUDGET_FILE_LINE_TEXT, guard.PI_CAP_TAIL):
        assert f'"{text}"' in source, text
