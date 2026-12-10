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
    'cat ~/.local/state/sinter/pi/models.json > copy.json',  # a reader, then a redirect
    'cat $SINTER_PI_STATE/models.json | tee x',  # tee is no filter
]
ALLOWED = [
    'cat ~/.local/state/sinter/pi/models.json | jq .',
    'cat C:/Users/x/AppData/Local/sinter/pi/models.json | jq .',
    'Get-Content $env:SINTER_PI_STATE/models.json',
    'cat package.json',
    'jq . models.json',  # bare, no Pi state folder
    'cp x ~/.pi/agent/models.json',  # Pi's own provider list: another file
    'cp x ~/.local/state/sinter/pi/ledger.json',
    'echo $SINTER_PI_STATE',
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', REFUSED)
def test_g11_refuses_a_line_naming_the_pi_budget_file(command, platform, home):
    said = judged(command, home, platform) or ''
    assert 'guard G11' in said and 'Pi budget file' in said and 'sessions.py pi models budget' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', ALLOWED)
def test_g11_allows_a_plain_read_of_the_pi_budget_file_and_other_files(command, platform, home):
    assert judged(command, home, platform) is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_pi_budget_file_long_crafted_lines_are_linear(platform, home):
    for command in ('cp x ' + 'sinter/pi/' * 20000, 'cp x ' + 's*/p*/' * 20000,
                    'cp x ' + 'sinter/pi/a/../' * 10000 + 'models.json', 'cp x $SINTER_PI_STATE' + '/m*' * 30000,
                    'cp x s' + '*' * 100000 + '/pi/models.json', 'cat a/sinter/pi/models.json' + ' | sort' * 20000):
        started = time.perf_counter()
        judged(command, home, platform)
        assert time.perf_counter() - started < 1, command[:30]


def test_g11_pi_budget_file_texts_are_the_mods():
    """Same id and text as the Claude guard: each sentence appears verbatim in requests.ts."""
    source = (ROOT / 'mods' / 'guard' / 'hooks' / 'requests.ts').read_text(encoding='utf-8')
    for text in (guard.BUDGET_FILE_LINE_TEXT, guard.PI_CAP_TAIL):
        assert f'"{text}"' in source, text
