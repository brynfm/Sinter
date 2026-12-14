"""harness/antigravity/guard.py G11, Pi's budget file (j437): a shell line naming {pi_state}/models.json runs only as
one plain read. Twin of mods/guard/tests/pibudget.test.ts: the same shell cases, verbatim, the same verdicts on both
platforms (the rule reads raw text, before any parse). Antigravity has no file-tool hook: the file half is the mod's
and the Pi extension's only. Made-up paths only; `@` stands for a backslash."""
import importlib.util

import pytest

from growth import GROWTH_BOUND, growth, times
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


# j509 review F5: a pure wildcard unit (`*`, a brace or extglob group read as `*`) counted as the state name, `pi` and
# `models.json` at once. pibudget.test.ts F5_RUNS / F5_REFUSED, verbatim; `@` is Bash's extglob here, a backslash
# only in the review's line.
F5_REVIEW_LINE = ('grep -n "R17@|R18" docs/2026-12-05-workspace-profiles-s1-plan.md | head -8; '
                  'grep -rn -i "@*@*/@.claude/privacy.json" docs/ --include=*.md | grep -v "plan.md" | head -8'
                  ).replace('@', chr(92))
F5_RUNS = [
    'mkdir -p src/{a,b}/{c,d}',
    'mkdir -p src/{a,b}/{c,{d,e}}',
    'cp x src/*/*',
    F5_REVIEW_LINE,
    'cp x src/@(a|b)/@(c|d)',
]
F5_REFUSED = [
    'cp x */*/*',
    'cp x ~/.local/state/*/*/models.json',
    'cp x ~/.local/state/sinter/pi/*',
    'cp x {sinter,x}/pi/models.json',
    'cp x sinter/{pi/models.json,x}',
    "python -c \"open(os.path.join(x,'sinter','pi','models.json'),'w')\"",  # a join's commas, no space
    'cp x ~/.local/state/@(sinter|x)/pi/models.json',
    'cp x ~/.local/state/sinter/pi/@(models.json|x)',
]


@pytest.mark.parametrize('command', F5_RUNS)
def test_g11_j509_f5_a_wildcard_unit_stands_for_one_name(command):
    assert guard.requests_line_refusal(command, 'C:/Work/App') is None


@pytest.mark.parametrize('command', F5_REFUSED)
def test_g11_j509_f5_a_wildcard_beside_the_state_folder_or_the_file_is_refused(command):
    said = guard.requests_line_refusal(command, 'C:/Work/App') or ''
    assert 'guard G11' in said and 'Pi budget file' in said, said


# Growth ratio: tests/growth.py.
CRAFTED = [
    pytest.param(lambda size: 'cp x ' + times('sinter/pi/', 20000 * size), id='sinter-pi-run'),
    pytest.param(lambda size: 'cp x ' + times('s*/p*/', 20000 * size), id='s-star-p-star-run'),
    pytest.param(lambda size: 'cp x ' + times('sinter/pi/a/../', 10000 * size) + 'models.json', id='parents-run'),
    pytest.param(lambda size: 'cp x $SINTER_PI_STATE' + times('/m*', 30000 * size), id='slash-m-star-run'),
    pytest.param(lambda size: 'cp x s' + times('*', 100000 * size) + '/pi/models.json', id='star-run'),
    pytest.param(lambda size: 'cat a/sinter/pi/models.json' + times(' | sort', 20000 * size), id='sort-run'),
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('shape', CRAFTED)
def test_g11_pi_budget_file_long_crafted_lines_are_linear(shape, platform, home):
    single, quadruple, ratio = growth(shape, lambda command: judged(command, home, platform))
    assert ratio < GROWTH_BOUND, (single, quadruple)


PI_CWD = 'C:/Users/x/AppData/Local/sinter/pi/' + 'a/' * 1000
GLOBS_AND_BRACES = [
    pytest.param(lambda size: 'cp x ~/.local/state/sinter/pi/' + times('{a,', 30000 * size) + times('}', 30000 * size),
                 id='brace-a-nest'),
    pytest.param(lambda size: 'cp x sinter/pi/' + times('{', 50000 * size) + ',' + times('}', 50000 * size),
                 id='empty-brace-nest'),
    pytest.param(lambda size: 'cp x sinter/pi/' + times('{', 50000 * size) + 'a,' + times('}', 50000 * size - 1),
                 id='brace-nest-one-short'),
    pytest.param(lambda size: 'cp x sinter/pi/' + times('[a', 30000 * size) + ']', id='bracket-a-run'),
    pytest.param(lambda size: 'cp x sinter/pi/' + times('[[:a:]', 20000 * size), id='posix-class-run'),
    pytest.param(lambda size: 'cp x sinter/pi/' + times('[[:a:]', 6700 * size),  # under MAX_LINE: the class scan runs
                 id='shorter-posix-class-run'),
    pytest.param(lambda size: 'cp x ' + times('*/', 30000 * size), id='star-slash-run'),
    pytest.param(lambda size: 'cp x $SINTER_PI_STATE/' + times('m*', 50000 * size), id='m-star-run'),
    pytest.param(lambda size: 'cp x ' + times('sinter,pi,', 10000 * size) + times('{,', 20000 * size),
                 id='list-items-then-braces'),
    pytest.param(lambda size: 'cp x ' + times('a* ', 30000 * size) + 'models.json', id='a-star-words'),
    pytest.param(lambda size: 'cp x ' + times('s* p* ', 20000 * size) + 'models.json', id='s-star-p-star-words'),
    pytest.param(lambda size: 'cp x ' + times('{a,b}/', 30000 * size), id='brace-pair-run'),
]


@pytest.mark.parametrize('shape', GLOBS_AND_BRACES)
def test_g11_pi_budget_file_long_glob_and_brace_lines_are_linear(shape):
    """j437 review I3: the glob and brace forms, timed on the line check alone (pibudget.test.ts twin)."""
    single, quadruple, ratio = growth(shape, lambda command: guard.requests_line_refusal(command, PI_CWD))
    assert ratio < GROWTH_BOUND, (single, quadruple)


def test_g11_pi_budget_file_texts_are_the_mods():
    """Same id and text as the Claude guard: each sentence appears verbatim in requests.ts."""
    source = (ROOT / 'mods' / 'guard' / 'hooks' / 'requests.ts').read_text(encoding='utf-8')
    for text in (guard.BUDGET_FILE_LINE_TEXT, guard.PI_CAP_TAIL):
        assert f'"{text}"' in source, text


# j509 final review FR-I3: Git Bash makes `\\` a `\` and `\d` a `d`: a third reading as bash unescapes the line.
# pibudget.test.ts FR_I3_REFUSED, verbatim; `@` = a backslash.
FR_I3_REFUSED = [
    'cp x sinter@@pi/mo@dels.json',
    'cp x sinter@@pi@@mo@dels.json',
    "cp x 'sinter@pi'/mo@dels.json",
    'cp x "sinter@@pi"/mo@dels.json',
    'cp x "sinter@@pi@@mo"@dels.json',
    'cp x sinter@pi@models.json',
    'cp x sinter/pi/mod@els.json',
]


@pytest.mark.parametrize('command', FR_I3_REFUSED)
def test_g11_j509_fr_i3_the_line_as_bash_unescapes_it(command):
    said = guard.requests_line_refusal(command.replace('@', chr(92)), 'C:/Work/App') or ''
    assert 'guard G11' in said and 'Pi budget file' in said, said


# j509 FR-I3 follow-up (pibudget.test.ts, raw CRs): Git Bash drops every raw CR before it reads a line; the bash reading
# drops them before it unescapes. `$'\r'` is decoded after the drop: a real CR, a blank to the reader.
CR = chr(13)


@pytest.mark.parametrize('command', [f'cp x sinter/pi/mo{CR}dels.json', "cp x sinter/pi/x$'@r'models.json"],
                         ids=['raw-cr-dropped', 'ansi-c-cr-decoded'])
def test_g11_j509_raw_crs_in_the_bash_reading(command):
    said = guard.requests_line_refusal(command.replace('@', chr(92)), 'C:/Work/App') or ''
    assert 'guard G11' in said and 'Pi budget file' in said, said
