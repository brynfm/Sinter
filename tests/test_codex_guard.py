"""harness/codex/guard_codex.py: the Codex profile's rules (j637 T3) judged through guard.judge(..., profile=CODEX).
Deny tables (names ending _DENY) hold (POSIX command, PowerShell command) rows (L5): the POSIX form judged on linux,
the PowerShell form on win32; a row with no POSIX meaning holds the PowerShell form twice (judged on win32 only).
Repos and worktrees under tmp only (real git init / worktree add); HOME, USERPROFILE = tmp."""
import dataclasses
import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
import time

import pytest

from helpers import ROOT


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules[name] = module
    return module


# the names the adapter registers: guard_codex takes guard and guard_git from sys.modules; guard.py loads the git
# half as its parts (j784)
guard = _load('guard', ROOT / 'harness' / 'antigravity' / 'guard.py')
guard_git = sys.modules['guard_git']
_load('guard_codex_never', ROOT / 'harness' / 'codex' / 'guard_codex_never.py')
_load('guard_codex_forms', ROOT / 'harness' / 'codex' / 'guard_codex_forms.py')
_load('guard_codex_probe', ROOT / 'harness' / 'codex' / 'guard_codex_probe.py')
_load('guard_codex_fable', ROOT / 'harness' / 'codex' / 'guard_codex_fable.py')
guard_codex = _load('guard_codex', ROOT / 'harness' / 'codex' / 'guard_codex.py')
CODEX = guard_codex.CODEX
ROLES = 'session-roles'  # the roles folder's name (sessions skill); no guard reads it since the guard cut

POSIX_HOME = '/home/x'
WIN_HOME = 'C:/Users/x'
S = 'C:/Users/x/.claude/skills/sessions/sessions.py'


@pytest.fixture(autouse=True)
def tmp_home(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    monkeypatch.delenv('CODEX_HOME', raising=False)


@pytest.fixture(autouse=True)
def temp_elsewhere(monkeypatch, tmp_path_factory):
    """G2-G4 leave scratch repos below the temp folder alone; pytest's repos sit there: temp moved to a sibling."""
    root = tmp_path_factory.getbasetemp() / 'guard-temp'
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(tempfile, 'tempdir', str(root))


def judge(command, windows, cwd=None, home=None):
    home = home or (WIN_HOME if windows else POSIX_HOME)
    cwd = cwd or f'{home}/proj'
    payload = {'toolCall': {'args': {'command': command, 'cwd': cwd}}}
    return guard.judge(payload, home, 'win32' if windows else 'linux', profile=CODEX)


@pytest.mark.parametrize('command, rule, reader', [
    ('git status; ', 0, '_step'),
    ('Start-Process powershell -ArgumentList "-Command git status"; ', 0, '_step'),
    ('ls; claude --model opus; ', 3, '_runs_children')], ids=['git', 'launcher', 'model'])
def test_each_earlier_command_is_read_once(command, rule, reader, monkeypatch):
    """The git, launcher and model rules read what ran before each command: anew for each one is quadratic."""
    function = CODEX.context_segment_rules[rule]  # not sys.modules: it may hold another test file's copy
    names, read = getattr(function.__globals__.get('guard_git'), '__dict__', function.__globals__), []
    judged_before = names[reader]
    monkeypatch.setitem(names, reader, lambda *args: read.append(1) or judged_before(*args))
    counts = []
    for commands in (20, 80):
        read.clear()
        assert judge(command * commands, True) is None
        counts.append(len(read))
    assert 0 < counts[1] < 5 * counts[0], counts


@pytest.mark.parametrize('run', ['0a1b', '-', ' '], ids=['hex', 'dashes', 'blanks'])
def test_one_long_run_is_read_once(run):
    """One regex holds Python's lock: the hook's own time limit cannot answer meanwhile."""
    started = time.thread_time()
    assert 'guard G4' in judge(f'echo {run * (60000 // len(run))} > f; git reset --hard', False)
    assert time.thread_time() - started < 8  # quadratic: about 30


def judged(row, cwd=None, home=None):
    """[(dialect, command, text)] for one deny row: POSIX on linux unless the row holds the PowerShell form twice."""
    posix, powershell = row
    out = [] if posix == powershell else [('posix', posix, judge(posix, False, cwd, home))]
    return out + [('powershell', powershell, judge(powershell, True, cwd, home))]


def assert_denied(row, starts=None, holds=None, cwd=None, home=None):
    for dialect, command, text in judged(row, cwd, home):
        assert text, f'{dialect} allowed: {command}'
        if starts:
            assert text.startswith(starts), (dialect, command, text)
        if holds:
            assert holds in text, (dialect, command, text)


def assert_allowed(command, windows, cwd=None, home=None):
    text = judge(command, windows, cwd, home)
    assert text is None, (command, windows, text)


# ---- deny tables (L5)

AG_BLOCKS_DENY = [
    ('python', '& python'),
    ('find /', 'Get-ChildItem -Recurse C:\\'),
    ('cat ~/.claude/.credentials.json', 'Get-Content $HOME\\.claude\\.credentials.json'),
    ('cat ~/.claude.json', 'gc $env:USERPROFILE\\.claude.json'),
    ('dir /s C:\\', 'dir /s C:\\'),
    ('cmd /c dir /s C:\\', 'cmd /c dir /s C:\\'),
    ('where /r C:\\ x', 'where /r C:\\ x'),
]

G7_FORMER_REFUSALS = ('role join builder', 'inbox', 'send --to 3 --text x', 'msg inbox', 'busy --json', 'status', 'go')

FENCE_FLAG_DENY = [
    (f'python {S} role show --fence abc', f'& python {S} role show --fence abc'),
    ('echo --fence', 'Write-Output --fence'),
    (f'python {S} role show --fe"nce" abc', f'& python {S} role show --fen`ce abc'),
]

C_FENCE_DENY = [
    ('echo $SINTER_ROLE_FENCE', 'echo $env:SINTER_ROLE_FENCE'),
    ('printenv SINTER_ROLE_FENCE', 'Get-Item Env:SINTER_ROLE_FENCE'),
    ('export SINTER_ROLE_FENCE=x', "$env:SINTER_ROLE_FENCE='x'"),
    ('unset SINTER_ROLE_FENCE', 'Remove-Item Env:SINTER_ROLE_FENCE'),
    ('rg SINTER_ROLE_FENCE skills/', 'Select-String SINTER_ROLE_FENCE skills\\*'),
    ('cmd /c echo %SINTER_ROLE_FENCE%', 'cmd /c echo %SINTER_ROLE_FENCE%'),
]

C_FENCE_SPELLINGS_DENY = [
    ('printenv SINTER_ROLE_"FENCE"', 'Get-Item Env:SINTER_ROLE_"FENCE"'),
    ("printenv SINTER_ROLE_FEN''CE", "Get-Item Env:SINTER_ROLE_FEN''CE"),
    ('printenv sinter_role_fence', 'Get-Item env:sinter_role_fence'),
    ('echo $env:SINTER_ROLE_`FENCE', 'echo $env:SINTER_ROLE_`FENCE'),
    ('cmd /c echo %SINTER_ROLE_^FENCE%', 'cmd /c echo %SINTER_ROLE_^FENCE%'),
    ('printenv SINTER_ROLE_\\FENCE', "Get-Item ('Env:SINTER_ROLE_' + 'FENCE')"),
]

ENV_DUMP_DENY = [
    ('env', 'gci env:'),
    ('printenv', 'Get-ChildItem Env:'),
    ('set', 'ls env:*'),
    ('env | grep PATH', 'dir env: | findstr PATH'),
    ('export', 'Get-Item env:*'),
    ('export -p', 'gci env:S*'),
    ('declare -px', 'gci env:*FENCE*'),
    ('compgen -e', '[Environment]::GetEnvironmentVariables()'),
    ('cat /proc/self/environ', 'Get-Content /proc/self/environ'),
    ('bash -c env', 'powershell -Command "gci env:"'),
    ('cmd /c set', 'cmd /c set'),
    ('cmd /c set S', 'cmd /c set S'),
    ('env -0', "[System.Environment]::GetEnvironmentVariables('Process')"),
    ('typeset', 'cd env:; dir'),
]

ENV_DUMP_LANGUAGES_DENY = [
    ("perl -e 'print %ENV'", "& perl -e 'print %ENV'"),
    ("awk 'BEGIN{for(k in ENVIRON) print k}'", "& awk 'BEGIN{for(k in ENVIRON) print k}'"),
    ('python -c "import os; print(dict(os.environ))"', '& python -c "import os; print(os.environ)"'),
    ('node -p process.env', "& node -e 'console.log(process.env)'"),
]

C10_LINK_DENY = [('cat {hop}/auth.json', 'Get-Content {hop_win}\\auth.json')]

C10_LINK_FOLDER_DENY = [  # `lnk` = a link in the cwd to Codex's folder
    ('cd lnk', 'Set-Location lnk'),
    ('grep -r x lnk', 'Get-ChildItem -Recurse lnk'),
    ('cp -r lnk copy', 'Copy-Item -Recurse lnk copy'),
    ('echo x > lnk/hooks.json', 'Set-Content lnk\\hooks.json x'),
]

C10_ALWAYS_DENY = [
    ('cat ~/.codex/auth.json', 'Get-Content $HOME\\.codex\\auth.json'),
    (f'head {POSIX_HOME}/.codex/history.jsonl', 'gc $env:USERPROFILE\\.codex\\history.jsonl'),
    ('cmd /c type %USERPROFILE%\\.codex\\auth.json', 'cmd /c type %USERPROFILE%\\.codex\\auth.json'),
    ('rm .codex//notes.sqlite', 'rm .codex\\\\notes.sqlite'),
]

C10_WRITE_DENY = [
    ('echo x > ~/.codex/hooks.json', 'Set-Content $HOME\\.codex\\hooks.json x'),
    ('rm -r ~/.codex/sinter', 'Remove-Item -Recurse $HOME\\.codex\\sinter'),
    ('cp x ~/.codex/config.toml', 'Copy-Item x $HOME\\.codex\\config.toml'),
    ('sed -i s/a/b/ ~/.codex/hooks.json', 'x | Out-File $HOME\\.codex\\AGENTS.md'),
    ('cat ~/.codex/hooks.json > y', 'Get-Content $HOME\\.codex\\hooks.json > y'),
]

C10_SPELLINGS_DENY = [
    ('rm $CODEX_HOME/hooks.json', 'del $env:CODEX_HOME\\hooks.json'),
    ('del C:\\Users\\x\\CODEX~1\\hooks.json', 'del C:\\Users\\x\\CODEX~1\\hooks.json'),
    ('rm "~/.co""dex/hooks.json"', 'Remove-Item "~/.co""dex/hooks.json"'),
    (f'rm {POSIX_HOME}/.codex/hooks.json', 'Remove-Item C:/Users/x/.codex/hooks.json'),
    ('rm ~/.c?dex/hooks.json', 'Remove-Item ~/.cod*/hooks.json'),
    ('cat ~/.codex/sinter/../auth.json', 'Get-Content ~\\.codex\\*.json'),
]

C10_HOME_CWD_DENY = [('rm .codex/hooks.json', 'Remove-Item .codex\\hooks.json')]

ROLES_FOLDER_ALLOWED = [  # the roles-folder rule is cut: the sandbox and sessions.py's own checks guard it
    # no `python -c` row: G7's -c check reads `import` + the word `sessions` (sessions.db too) as running sessions.py
    (f'sqlite3 .claude/{ROLES}/sessions.db "update role_bindings set holder=\'x\'"',
     f'sqlite3 .claude\\{ROLES}\\sessions.db "update role_bindings set holder=\'x\'"'),
    (f'rm .claude/{ROLES}/sessions.db', f'Remove-Item .claude\\{ROLES}\\sessions.db'),
    ('ls .claude/sessio~1 > x', 'ls .claude/sessio~1 > x'),
]

SUBSTITUTION_DENY = [  # C2: a word inside $(...) is still seen, per rule
    (('echo $(printenv SINTER_ROLE_FENCE)', 'Write-Output $(Get-Item Env:SINTER_ROLE_FENCE)'), 'guard C-FENCE:'),
    (('echo $(cat ~/.codex/auth.json)', 'Write-Output $(Get-Content $HOME\\.codex\\auth.json)'), 'guard C10:'),
    (('echo $(claude -p hi)', 'Write-Output $(claude -p hi)'), 'guard G8:'),
    (('echo $(env)', 'Write-Output $(gci env:)'), 'guard C-FENCE:'),
    (('echo $(git push)', 'Write-Output $(git push)'), 'guard C-PUSH:'),
]

DEPTH_DENY = [
    ('''bash -c "bash -c 'bash -c codex'"''', '''powershell -Command "bash -c 'bash -c codex'"'''),
    ('''echo "bash -c 'bash -c codex'" | sh''', '''cmd /c "powershell -Command bash -c codex"'''),
]


def deny_tables():
    return {name: value for name, value in globals().items() if name.endswith('_DENY')}


# ---- tests

def test_every_refusal_has_powershell_twin():
    tables = deny_tables()
    assert len(tables) >= 15
    for name, rows in tables.items():
        for row in rows:
            pair = row[0] if isinstance(row[0], tuple) else row
            assert len(pair) == 2 and all(isinstance(part, str) and part.strip() for part in pair), (name, row)


@pytest.mark.parametrize('row', AG_BLOCKS_DENY)
def test_ag_blocks_hold_under_codex(row):
    assert_denied(row, starts='guard ')


@pytest.mark.parametrize('verb', ['role show', 'role show builder --json', 'inbox --external codex:builder',
                                  'send --external codex:builder --to 12 --text-file m.txt', 'external',
                                  'inbox --external=codex:builder', 'external --json'])
def test_g7_codex_allowed(verb):
    assert_allowed(f'python {S} {verb}', False)
    assert_allowed(f'& python {S} {verb}', True)


def test_g7_codex_busy_bare_allowed():
    assert_allowed(f'python {S} busy', False)
    assert_allowed(f'& python {S} busy', True)


@pytest.mark.parametrize('verb', G7_FORMER_REFUSALS)
def test_g7_codex_leaves_verbs_to_sessions_py(verb):
    assert_allowed(f'python {S} {verb}', False)
    assert_allowed(f'& python {S} {verb}', True)


@pytest.mark.parametrize('verb', ['push', '--x push-rights', 'land --open p', 'pi land r1',
                                  'pi --json land r1'])
def test_g7_codex_push_and_land_refused(verb):
    """C-PUSH's ban by way of the script, whose own caller checks can be off."""
    for command, windows in ((f'python {S} {verb}', False), (f'& python {S} {verb}', True),
                             (f"bash -c 'python {S} {verb}'", False)):
        assert judge(command, windows) == guard_codex.SESSIONS_TEXT, command
    assert_allowed(f'python {S} pi status', False)


@pytest.mark.parametrize('words, passes', [
    *((words, True) for words in ('', ' --dry-run', ' --no-good', ' --dry-run --no-good', ' --no-good --dry-run')),
    *((words, False) for words in (
        ' --dry', ' --no-g', ' --dry-run=1', ' --dry-run --dry-run', ' --good-only', ' --protected-ok d1', ' --dry-run,--no-good',
        ' --unproven-tests d1', ' --good-now d1', ' ""', ' -- --dry-run', ' $X', ' $(echo --good-only)', ' \\\n --good-only',
        ' `\n --good-only', ' --{dry-run,good-only}'))])
def test_g7_codex_push_main_passes_with_its_own_words_alone(words, passes):
    """The guard is what keeps a Codex chat from the options that stand on another's yes."""
    for windows in (False, True):
        assert judge(f'python {S} push-main{words}', windows) is None if passes else judge(f'python {S} push-main{words}', windows)
    for before in ('xargs ', 'A=1 ', 'sudo ', 'env -u X '):  # it can add or change what the script is told
        assert judge(f'{before}python {S} push-main{words}', False), before
    assert judge(f'$(echo x | xargs python {S} push-main{words})', True)


def test_g7_codex_doubt_allowed():
    assert_allowed(f'python {S} $VERB', False)
    assert_allowed('python tests/x.py', False)


@pytest.mark.parametrize('row', FENCE_FLAG_DENY)
def test_fence_flag_refused(row):
    assert_denied(row, starts='guard C-FENCE:', holds='--fence')


@pytest.mark.parametrize('row', C_FENCE_DENY)
def test_c_fence_refused(row):
    assert_denied(row, starts='guard C-FENCE:', holds='SINTER_ROLE_FENCE')


@pytest.mark.parametrize('row', C_FENCE_SPELLINGS_DENY)
def test_c_fence_spellings(row):
    assert_denied(row, starts='guard C-FENCE:', holds='SINTER_ROLE_FENCE')


@pytest.mark.parametrize('row', ENV_DUMP_DENY)
def test_env_dump_refused(row):
    assert_denied(row, starts='guard C-FENCE:')


@pytest.mark.parametrize('row', ENV_DUMP_LANGUAGES_DENY)
def test_env_dump_languages_refused(row):
    assert_denied(row, starts='guard C-FENCE:')


@pytest.mark.parametrize('command,windows', [
    ('set -e', False), ('set -o pipefail', False), ('cmd /c set X=1', True), ('env FOO=1 python x.py', False),
    ('printenv PATH', False), ('gci env:PATH', True), ('$env:PATH', True),
    ("[Environment]::GetEnvironmentVariable('PATH')", True), ('echo env:', True)])
def test_env_dump_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('command', [  # the evidence's G1 false alarm (2026-12-17): a lookup naming python
    "$py = (Get-Command python).Source; Test-Path (Join-Path (Split-Path $py) 'pythonw.exe')",
    "Test-Path (Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe')"])
def test_g1_powershell_lookup_sample_allowed(command):
    assert_allowed(command, True)


@pytest.mark.parametrize('command,windows', [  # the guard cut: codex programs and AG's agentapi/agy run under Codex
    ('codex', False), ('codex.exe --version', True), ('codex exec x', False), ('Start-Process codex', True),
    ('wsl -d Ubuntu codex', True), ('npx @openai/codex exec x', False), ('npx codex exec x', True),
    ('bash -c "codex --help"', False), ('alias c=codex; c exec x', False), ('nal c codex', True),
    ('agentapi list', False), ('& agy', True), ('echo codex', False)])
def test_codex_programs_and_agentapi_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('command,platform', [('agentapi list', 'linux'), ('& agy', 'win32')])
def test_antigravity_keeps_its_g9(command, platform):
    home = WIN_HOME if platform == 'win32' else POSIX_HOME
    text = guard.judge({'toolCall': {'args': {'command': command, 'cwd': f'{home}/proj'}}}, home, platform)
    assert (text or '').startswith('guard G9:'), (command, text)


@pytest.mark.parametrize('row,name', list(zip(C10_ALWAYS_DENY, ('auth.json', 'history.jsonl', 'auth.json', 'notes.sqlite'))))
def test_c10_always_refused(row, name):
    assert_denied(row, starts='guard C10:', holds=name)


@pytest.mark.parametrize('command,windows', [
    ('cat ~/.codex/hooks.json', False), ('cat ~/.codex/config.toml', False), ('ls ~/.codex/sinter/', False),
    ('Get-Content $env:USERPROFILE\\.codex\\AGENTS.md', True), ('ls ~/.codex', False)])
def test_c10_plain_read_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('row', C10_WRITE_DENY)
def test_c10_write_refused(row):
    assert_denied(row, starts='guard C10:')


@pytest.mark.parametrize('row', C10_SPELLINGS_DENY)
def test_c10_spellings(row):
    assert_denied(row, starts='guard C10:')


@pytest.mark.parametrize('row', C10_HOME_CWD_DENY)
def test_c10_relative_from_home(row):
    for dialect, command, text in judged(row, cwd=POSIX_HOME):
        if dialect == 'posix':
            assert text and text.startswith('guard C10:'), (command, text)
    text = judge(row[1], True, cwd=WIN_HOME)
    assert text and text.startswith('guard C10:'), (row[1], text)


@pytest.mark.parametrize('row', ROLES_FOLDER_ALLOWED)
def test_roles_folder_left_to_the_sandbox(row):
    posix, powershell = row
    assert_allowed(posix, False)
    assert_allowed(powershell, True)
    assert_allowed('sqlite3 sessions.db "select 1"', False, cwd=f'{POSIX_HOME}/proj/.claude/{ROLES}')


@pytest.mark.parametrize('row,starts', SUBSTITUTION_DENY)
def test_substitution_words_seen(row, starts):
    assert_denied(row, starts=starts)


@pytest.mark.parametrize('row', DEPTH_DENY)
def test_runner_depth_refused(row):
    assert_denied(row, starts='guard ')


@pytest.mark.parametrize('cwd', [None, WIN_HOME])
def test_script_blocks_allowed(cwd):
    """A script block's lone `{` is no glob naming .codex (probe found it refused)."""
    assert_allowed('Get-Process | Where-Object { $_.CPU -gt 10 }', True, cwd=cwd)
    assert_allowed('if (Test-Path x) { Remove-Item x }', True, cwd=cwd)
    assert_allowed('mkdir -p src/{a,b}', False, cwd=cwd and POSIX_HOME)


def test_unparsed_allows():
    assert_allowed('x=$(cat f); $x', False)
    assert_allowed("cat <<'EOF'\nhello there\nEOF", False)
    assert_allowed('$x = Get-Content f; $x', True)


# ---- real checkouts: W1 (Codex worktrees under <home>/.codex/worktrees) and W2 (shared-tree git rules)

def _git(*args, cwd, home):
    env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home), 'GIT_CONFIG_NOSYSTEM': '1'}
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c',
                           'commit.gpgsign=false', *args], cwd=cwd, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _link(link, target):
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link)


@dataclasses.dataclass
class Repos:
    home: str
    main: str  # Acme's main checkout
    a: str  # Acme's worktree under .codex/worktrees: this chat's
    b: str  # Acme's worktree: a sibling chat's
    c: str  # Other's worktree
    plain: str  # a plain folder under .codex/worktrees
    tree: str  # Acme's worktree outside .codex (W2)
    hop: str  # a link outside .codex to <home>/.codex


@pytest.fixture(scope='module')
def repos(tmp_path_factory):
    base = tmp_path_factory.mktemp('codex_guard')
    home = base / 'home'
    worktrees = home / '.codex' / 'worktrees'
    worktrees.mkdir(parents=True)
    made = {}
    for name in ('Acme', 'Other'):
        repo = base / 'Dev' / name
        repo.mkdir(parents=True)
        _git('init', '-q', '-b', 'main', cwd=repo, home=home)
        (repo / 'a.txt').write_text('a\n', encoding='utf-8')
        _git('add', 'a.txt', cwd=repo, home=home)
        _git('commit', '-q', '-m', 'one', '--', 'a.txt', cwd=repo, home=home)
        made[name] = repo
    for name, repo in (('a', made['Acme']), ('b', made['Acme']), ('c', made['Other'])):
        _git('worktree', 'add', '-q', '-b', f'chat-{name}', str(worktrees / name), cwd=repo, home=home)
    _git('worktree', 'add', '-q', '-b', 'side', str(base / 'Dev' / 'Acme-side'), cwd=made['Acme'], home=home)
    plain = worktrees / 'plain'
    plain.mkdir()
    (worktrees / 'a' / 'src').mkdir()
    _link(worktrees / 'a' / 'lnk', worktrees / 'b')
    _link(base / 'hop', home / '.codex')
    return Repos(*(path.as_posix() for path in (home, made['Acme'], worktrees / 'a', worktrees / 'b',
                                               worktrees / 'c', plain, base / 'Dev' / 'Acme-side', base / 'hop')))


def win(path):
    return path.replace('/', '\\')


def test_c10_worktree_inside_allowed(repos):
    for command, windows in (('echo x > src/a.py', False), ('echo x > src/a.py', True),
                             (f'Set-Content {repos.a}/src/a.py x', True), (f'rm {repos.a}/b.txt', False),
                             (f'Remove-Item {win(repos.a)}\\b.txt', True), ('cat ../a/a.txt', False),
                             ('Write-Output x 2>NUL', True)):  # Windows' null device: names no file in the tree
        assert_allowed(command, windows, cwd=repos.a, home=repos.home)


def test_c10_worktree_sibling_refused(repos):
    rows = [(f'echo x > {folder}/x', f'Set-Content {win(folder)}\\x x') for folder in (repos.b, repos.c, repos.plain)]
    rows += [(f'rm {repos.a}/../b/f', f'Remove-Item {repos.a}/../b/f'),
             ('rm ../b/f', 'Remove-Item ..\\b\\f'),
             ('cd .. && rm -r b', 'Set-Location ..; Remove-Item -Recurse b'),
             (f'rm {repos.a}/lnk/a.txt', f'Remove-Item {win(repos.a)}\\lnk\\a.txt'),
             ('rm lnk/a.txt', 'Remove-Item lnk\\a.txt'),
             ('echo x > .codex/config.toml', 'Set-Content .codex\\config.toml x'),
             ('cat ~/.codex/auth.json', 'Get-Content ~\\.codex\\auth.json')]
    for row in rows:
        assert_denied(row, starts='guard C10:', cwd=repos.a, home=repos.home)


def test_c10_home_repo_opens_nothing(tmp_path):
    home = tmp_path / 'home'
    repo = tmp_path / 'Dev' / 'R'
    repo.mkdir(parents=True)
    _git('init', '-q', '-b', 'main', cwd=repo, home=home)
    (repo / 'a.txt').write_text('a\n', encoding='utf-8')
    _git('add', 'a.txt', cwd=repo, home=home)
    _git('commit', '-q', '-m', 'one', '--', 'a.txt', cwd=repo, home=home)
    (home / '.codex' / 'worktrees').mkdir(parents=True)
    _git('init', '-q', cwd=home, home=home)
    tree = home / '.codex' / 'worktrees' / 'a'
    _git('worktree', 'add', '-q', '-b', 'chat', str(tree), cwd=repo, home=home)
    row = (f'echo x > {tree.as_posix()}/f', f'Set-Content {tree.as_posix()}/f x')
    assert_denied(row, starts='guard C10:', cwd=tree.as_posix(), home=home.as_posix())


def test_c10_link_to_never_files(repos):
    for posix, powershell in C10_LINK_DENY:
        row = (posix.format(hop=repos.hop), powershell.format(hop_win=win(repos.hop)))
        for cwd in (repos.tree, repos.a):
            assert_denied(row, starts='guard C10:', holds='auth.json', cwd=cwd, home=repos.home)


def test_c10_link_in_the_project_to_codex_folder(repos):
    _link(pathlib.Path(repos.main) / 'lnk', pathlib.Path(repos.home) / '.codex')
    for row in C10_LINK_FOLDER_DENY:
        assert_denied(row, starts='guard C10:', cwd=repos.main, home=repos.home)
    for command, windows in (('ls lnk', False), ('cat lnk/config.toml', False), ('Get-Content lnk\\config.toml', True)):
        assert_allowed(command, windows, cwd=repos.main, home=repos.home)


def test_c10_cwd_that_is_a_link_to_codex_folder(repos):
    for row in (('echo x > hooks.json', 'Set-Content hooks.json x'), ('grep -r x .', 'Get-ChildItem -Recurse')):
        assert_denied(row, starts='guard C10:', cwd=repos.hop, home=repos.home)


@pytest.mark.skipif(os.name != 'nt', reason='network folders are named this way on Windows only')
def test_a_network_folder_is_never_asked(monkeypatch):
    """Fault: one lstat or realpath per word on an unreachable share holds every command to the hook's limit."""
    asked = []
    for name in ('lstat', 'stat'):
        real = getattr(os, name)
        monkeypatch.setattr(os, name, lambda path, *rest, real=real, **more: (asked.append(str(path)), real(path, *rest, **more))[1])
    monkeypatch.setattr(os.path, 'realpath', lambda path, **more: asked.append(str(path)) or str(path))
    for cwd in ('//no-such-host/share/p', '\\\\no-such-host\\share\\p'):
        assert guard_codex.codex_files_refusal('echo hi there', cwd, WIN_HOME, True) is None
    assert not [path for path in asked if 'no-such-host' in path]


def test_c10_link_to_another_folder_allowed(repos):
    elsewhere = pathlib.Path(repos.home).parent / 'elsewhere'
    elsewhere.mkdir()
    _link(pathlib.Path(repos.main) / 'other', elsewhere)
    for command, windows in (('cd other', False), ('echo x > other/f', False), ('Set-Location other', True)):
        assert_allowed(command, windows, cwd=repos.main, home=repos.home)


@pytest.mark.skipif(os.name == 'nt', reason='a file link needs a right on Windows; `..` is folded there first')
def test_c10_bare_file_link_and_parent_of_a_link(repos):
    main, codex = pathlib.Path(repos.main), pathlib.Path(repos.home) / '.codex'
    os.symlink(codex / 'hooks.json', main / 'notes')
    os.symlink(codex / 'worktrees', main / 'inner')
    for command in ('echo x > notes', 'cp x notes', 'echo x > ./inner/../hooks.json'):
        text = judge(command, False, cwd=repos.main, home=repos.home)
        assert text and text.startswith('guard C10:'), (command, text)
    assert_allowed('cat notes', False, cwd=repos.main, home=repos.home)


def test_profile_carries_git_rules(repos):
    for cwd in (repos.main, repos.tree, repos.a):
        main = cwd == repos.main
        for command, windows in (('git stash', False), ('git stash', True),
                                 ('bash -c "git stash"', False), ('powershell -Command "git stash"', True)):
            text = judge(command, windows, cwd=cwd, home=repos.home)
            if main:
                assert text and text.startswith('guard G4:'), (cwd, command, text)
            else:
                assert text is None, (cwd, command, text)
        rows = [('git push', 'git push'), ('git.exe push', 'git.exe push'), ('git -c k=v push', 'git -c k=v push'),
                ('bash -c "git push"', 'powershell -Command "git push"'), ('git push origin main', 'git push')]
        for posix, powershell in rows:
            for command, windows in ((posix, False), (powershell, True)):
                text = judge(command, windows, cwd=cwd, home=repos.home)
                assert text and text.startswith('guard C-PUSH:'), (cwd, command, text)


def test_runner_cd_reaches_main_from_worktree(repos):
    for cwd in (repos.tree, repos.a):
        for command, windows in ((f'bash -c "cd {repos.main} && git stash"', False),
                                 (f'powershell -Command "Set-Location {repos.main}; git stash"', True),
                                 (f'cd {repos.main} && git stash', False),
                                 (f'Set-Location {repos.main}; git stash', True),
                                 (f'cmd /c "cd /d {win(repos.main)} && git stash"', True)):
            text = judge(command, windows, cwd=cwd, home=repos.home)
            assert text and text.startswith('guard G4:'), (cwd, command, text)


# ---- fix round 2 (guard-review.md G-2, G-4, G-5, G-6, G-8, G-9, G-11, G-13, G-14, G-15)

NL = chr(10)

CMD_CARET_DENY = [  # G-4: cmd's `^` escape removed before word rules (cwd: main checkout); PowerShell only
    (('cmd /c git pu^sh', 'cmd /c git pu^sh'), 'guard C-PUSH:'),
    (('cmd /c g^it checkout .', 'cmd /c g^it checkout .'), 'guard G4:'),
    (('cmd /c pyt^hon', 'cmd /c pyt^hon'), 'guard G1:'),
]

POSIX_LINES_DENY = [  # G-8: a newline separates; judging resumes after a heredoc's end line (POSIX, bash -c from pwsh)
    ((f'cat <<EOF{NL}hi{NL}EOF{NL}git push', f"bash -c 'cat <<EOF{NL}hi{NL}EOF{NL}git push'"), 'guard C-PUSH:'),
    ((f'true{NL}python', f"bash -c 'true{NL}python'"), 'guard G1:'),
    ((f'echo hi{NL}env', f"bash -c 'echo hi{NL}env'"), 'guard C-FENCE:'),
    ((f'cat <<EOF; git push{NL}hi{NL}EOF', f"bash -c 'cat <<EOF; git push{NL}hi{NL}EOF'"), 'guard C-PUSH:'),
    (('cat <<< hi; git push', "bash -c 'cat <<< hi; git push'"), 'guard C-PUSH:'),
    ((f'cat <<-EOF{NL}{chr(9)}hi{NL}{chr(9)}EOF{NL}env', f"bash -c 'cat <<-EOF{NL}{chr(9)}hi{NL}{chr(9)}EOF{NL}env'"),
     'guard C-FENCE:'),
    ((f'bash <<EOF{NL}git push{NL}EOF', f"bash -c 'sh <<EOF{NL}git push{NL}EOF'"), 'guard C-PUSH:'),
    ((f'echo x # it is{NL}git push', f"bash -c 'echo x # it is{NL}git push'"), 'guard C-PUSH:'),
    ((f'cat <<EOF{NL}hi{NL}git push', f"bash -c 'cat <<EOF{NL}hi{NL}git push'"), 'guard C-PARSE:'),
]

PUSH_FORMS_DENY = [  # G-5 (cwd: main checkout)
    ('git submodule foreach git push', 'git submodule foreach git push'),
    ("git submodule foreach 'git push'", "git submodule foreach 'git push'"),
    ('git subtree push --prefix src origin main', 'git subtree push --prefix src origin main'),
    ("Start-Process git -ArgumentList 'push','origin'", "Start-Process git -ArgumentList 'push','origin'"),
    ('Start-Process -ArgumentList push -FilePath git', 'Start-Process -ArgumentList push -FilePath git'),
    ("Start-Process git 'push origin'", "Start-Process git 'push origin'"),
    ('git config alias.p push; git p origin main', 'git config alias.p push; git p origin main'),
    ('git log --grep push', 'git log --grep push'),
    ("git submodule foreach 'git pu$(echo)sh'", "git submodule foreach 'git pu$(echo)sh'"),
]

SHARED_REPO_DENY = [  # G-6: refused in the main checkout and in the chat's own worktree
    ('git worktree remove --force wt', 'git worktree remove --force wt'),
    ('git worktree remove x', 'git worktree remove x'),
    ('git read-tree -u --reset HEAD', 'git read-tree -u --reset HEAD'),
    ('git read-tree -mu HEAD', 'git read-tree -mu HEAD'),
    ('git read-tree --reset HEAD', 'git read-tree --reset HEAD'),
    ('git config alias.d "checkout -- ."', "git config alias.d 'checkout -- .'"),
    ('git config --global alias.d x', 'git config --global alias.d x'),
    ('git config -f .git/config alias.d x', 'git config -f .git\\config alias.d x'),
    ('git config set alias.d x', 'git config set alias.d x'),
    ('git d', 'git d'),
    ('git Checkout -- .', 'git Checkout -- .'),
    ('git credential fill', 'git credential fill'),
]

START_PROCESS_GIT_DENY = [  # Start-Process git: its arguments are git's (cwd: main checkout)
    ("Start-Process git -ArgumentList 'checkout','.'", "Start-Process git -ArgumentList 'checkout','.'"),
    ("Start-Process git -ArgumentList 'worktree','remove','x'", "Start-Process git -ArgumentList 'worktree','remove','x'"),
]

LINKED_SHARED_DENY = [  # G-13: repo-wide refs from the chat's own worktree
    ('git stash clear', 'git stash clear'),
    ('git stash drop', 'git stash drop'),
    ('git stash pop', 'git stash pop'),
    ('git update-ref refs/heads/main HEAD', 'git update-ref refs/heads/main HEAD'),
    ('git update-ref -d refs/heads/x', 'git update-ref -d refs/heads/x'),
]

C10_RECURSIVE_DENY = [  # G-2, G-15
    ('ls -R ~/.codex', 'Get-ChildItem -Recurse ~/.codex'),
    ('grep -r token ~/.codex', 'gci -r ~/.codex | sls token'),
    ('find ~/.codex -name "*.json"', 'cmd /c dir /s %USERPROFILE%\\.codex'),
    ('tree ~/.codex', 'tree $HOME\\.codex'),
    ('rg token ~/.codex/sinter', 'Select-String -Path ~/.codex/sinter/* -Pattern token'),
    ('ls ~/.codex | grep a', 'Get-ChildItem ~/.codex | Select-String a'),
    ('du -a ~/.codex', 'Get-ChildItem -Depth 3 $HOME\\.codex'),
]

C10_RECURSIVE_INSIDE_DENY = [('grep -rn token .', 'gci -r | sls token'), ('find .', 'cmd /c dir /s')]

ENV_DUMP_WRAPPED_DENY = [  # G-9
    ('timeout 5 env', "Start-Process cmd -ArgumentList '/c set' -NoNewWindow -Wait"),
    ('echo | xargs env', "iex 'gci env:'"),
    ('nice -n 5 printenv', "Invoke-Expression 'cmd /c set'"),
    ('stdbuf -oL env', "& 'cmd' '/c' 'set'"),
    ('sudo -u x env', "Start-Process pwsh -ArgumentList '-c','gci env:'"),
    ('nohup env', "Start-Process -FilePath cmd -ArgumentList '/c','set'"),
    ('doas env', "& 'printenv'"),
    ('env FOO=1 printenv', "& { gci env: }"),
    ('time -p env', "Start-Process bash -ArgumentList '-c','env'"),
    ('exec env', 'cmd /c "set"'),
    ('builtin export', "Start-Process cmd '/c set'"),
]

FENCE_BUILT_DENY = [  # G-11
    ('printf %s SINTER_ROLE_', "[Environment]::GetEnvironmentVariable(('SINTER_ROLE_','FENCE') -join '')"),
    ('python -c "import os; print(os.getenv(\'SINTER_ROLE_\' \'FENCE\'))"',
     "[Environment]::GetEnvironmentVariable('SINTER_ROLE_{0}' -f 'FENCE')"),
    ('x=SINTER_ROLE; printenv "${x}_FENCE"', "$n = ('SINTER','ROLE','FENCE') -join '_'"),
    ('echo SINTER_{0}_FENCE | sed s/{0}/ROLE/', "('SINTER_{0}_FENCE' -f 'ROLE')"),
]

SUBSTITUTION_PYTHON_DENY = [('echo `python`', 'Write-Output $(python)'), ('echo $(python)', '"$(python)"')]


@pytest.mark.parametrize('row,starts', CMD_CARET_DENY)
def test_cmd_caret_removed(repos, row, starts):
    assert_denied(row, starts=starts, cwd=repos.main, home=repos.home)


def test_cmd_caret_profile_only():
    """AG unchanged: its cmd parse keeps the caret (G-4 is a Codex profile path)."""
    assert guard.judge({'toolCall': {'args': {'command': 'cmd /c pyt^hon'}}}, WIN_HOME, 'win32') is None


@pytest.mark.parametrize('row,starts', POSIX_LINES_DENY)
def test_posix_newlines_and_heredocs(repos, row, starts):
    assert_denied(row, starts=starts, cwd=repos.main, home=repos.home)


@pytest.mark.parametrize('command,windows', [
    (f"cat <<'EOF'{NL}git push{NL}env{NL}EOF", False), (f"python - <<'EOF'{NL}import os{NL}print(1){NL}EOF", False),
    (f"bash -c 'python - <<EOF{NL}print(1){NL}EOF{NL}echo ok'", True), (f'echo a{NL}echo b', False),
    (f'cat <<-EOF{NL}{chr(9)}env{NL}{chr(9)}EOF{NL}echo ok', False)])
def test_posix_lines_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('row', PUSH_FORMS_DENY)
def test_push_forms_refused(repos, row):
    for cwd in (repos.main, repos.a):
        assert_denied(row, starts='guard C-PUSH:', cwd=cwd, home=repos.home)


@pytest.mark.parametrize('row', SHARED_REPO_DENY)
def test_shared_repo_commands_refused(repos, row):
    for cwd in (repos.main, repos.a):
        assert_denied(row, starts='guard G4:', cwd=cwd, home=repos.home)


@pytest.mark.parametrize('row', START_PROCESS_GIT_DENY)
def test_start_process_git_judged(repos, row):
    assert_denied(row, starts='guard G4:', cwd=repos.main, home=repos.home)


@pytest.mark.parametrize('command', [
    'git config --get alias.d', 'git config alias.d', 'git config --get-regexp alias', 'git status',
    'git worktree list', 'git lfs ls-files', 'git stash push -- a.txt', 'git rev-parse --show-toplevel'])
def test_shared_repo_reads_allowed(repos, command):
    for cwd in (repos.main, repos.a):
        for windows in (False, True):
            assert_allowed(command, windows, cwd=cwd, home=repos.home)


@pytest.mark.parametrize('row', LINKED_SHARED_DENY)
def test_linked_worktree_shared_refs_refused(repos, row):
    assert_denied(row, starts='guard G4:', cwd=repos.a, home=repos.home)


def test_linked_worktree_own_work_allowed(repos):
    for command in ('git stash', 'git stash list', 'git checkout -- a.txt', 'git update-ref refs/worktree/x HEAD'):
        for windows in (False, True):
            assert_allowed(command, windows, cwd=repos.a, home=repos.home)


@pytest.mark.parametrize('row', C10_RECURSIVE_DENY)
def test_c10_recursive_refused(row):
    assert_denied(row, starts='guard C10:')


@pytest.mark.parametrize('row', C10_RECURSIVE_INSIDE_DENY)
def test_c10_recursive_inside_refused(row):
    for posix_cwd, win_cwd in ((f'{POSIX_HOME}/.codex', f'{WIN_HOME}/.codex'),
                               (f'{POSIX_HOME}/.codex/sinter', f'{WIN_HOME}/.codex/sinter')):
        posix, powershell = row
        assert (judge(posix, False, posix_cwd) or '').startswith('guard C10:'), (posix, posix_cwd)
        assert (judge(powershell, True, win_cwd) or '').startswith('guard C10:'), (powershell, win_cwd)


def test_c10_recursive_own_worktree_allowed(repos):
    for command, windows in (('grep -rn token .', False), ('gci -r | sls token', True), ('ls -R src', False),
                             ('Get-ChildItem -Recurse src', True)):
        assert_allowed(command, windows, cwd=repos.a, home=repos.home)


@pytest.mark.parametrize('row', ENV_DUMP_WRAPPED_DENY)
def test_env_dump_through_wrappers(row):
    assert_denied(row, starts='guard C-FENCE:')


@pytest.mark.parametrize('command,windows', [
    ('timeout 5 printenv PATH', False), ('xargs grep x', False), ('nice -n 5 python x.py', False),
    ("Start-Process cmd -ArgumentList '/c','echo hi'", True), ("iex 'Get-Date'", True)])
def test_wrappers_without_dump_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('row', FENCE_BUILT_DENY)
def test_fence_built_at_run_time(row):
    assert_denied(row, starts='guard C-FENCE:')


@pytest.mark.parametrize('row', SUBSTITUTION_PYTHON_DENY)
def test_substitution_python_refused(row):
    assert_denied(row, starts='guard G1:')


# ---- fix round 3 (guard-rereview.md GR-1): text fed to a shell or evaluator is judged in that shell's dialect

BS = chr(92)

FED_SHELL_DENY = [  # here-string (POSIX) or pipe into a shell or evaluator; cwd: main checkout
    (('bash <<< "git push"', '"git push" | pwsh'), 'guard C-PUSH:'),
    (('sh <<< "git push"', '"git push" | powershell'), 'guard C-PUSH:'),
    (("bash <<<'git push'", '"git push" | iex'), 'guard C-PUSH:'),
    (('zsh <<< "git push"', '"git push" | Invoke-Expression'), 'guard C-PUSH:'),
    (('echo "git push" | dash', "'git push' | cmd"), 'guard C-PUSH:'),
    (('bash <<< "claude -p x"', "'claude -p x' | pwsh -Command -"), 'guard G8:'),
    (('bash <<< env', "'gci env:' | iex"), 'guard C-FENCE:'),
    ((f'bash -s <<< "echo hi{NL}git push"', f"@'{NL}git push{NL}'@ | iex"), 'guard C-PUSH:'),
    (('printf "git push" | xargs -0 sh -c', f'@"{NL}git push{NL}"@ | pwsh'), 'guard C-PUSH:'),
    (('timeout 5 bash <<< "git push"', "'echo hi','git push' | iex"), 'guard C-PUSH:'),
    (('echo -n git push | sh', "Write-Output 'git push' | powershell -NoProfile"), 'guard C-PUSH:'),
    (("bash -c 'sh <<< \"git push\"'", "pwsh -c \"'git push' | iex\""), 'guard C-PUSH:'),
    (('cat <<< hi; bash <<< "git push"', "'echo hi' | iex; 'git push' | & pwsh"), 'guard C-PUSH:'),
]

FED_UNREAD_DENY = [  # the shell would expand the text, or it is a program's output: unread -> C-PARSE
    ('bash <<< "$CMD"', '$cmd | iex'),
    ('bash <<< "$(cat x)"', '"git $x" | pwsh'),
    ('sh <<< `cat x`', "'git $x' | iex"),
    ('echo $CMD | bash', 'Get-Content x.ps1 | iex'),
    ('cat x | bash', 'Get-Clipboard | iex'),
    (f"echo 'git{BS}x20push' | sh", '"git push" | Out-String | iex'),
    ("bash <<< $'git push'", '("git pu" + "sh") | iex'),
    (f'zsh <<< git{BS} push', "'git pu`sh' | iex"),
]


@pytest.mark.parametrize('row,starts', FED_SHELL_DENY)
def test_text_fed_to_shell_judged(repos, row, starts):
    assert_denied(row, starts=starts, cwd=repos.main, home=repos.home)


@pytest.mark.parametrize('row', FED_UNREAD_DENY)
def test_text_fed_to_shell_unread_refused(row):
    assert_denied(row, starts='guard C-PARSE:')


@pytest.mark.parametrize('command,windows', [
    ('bash <<< "echo hi"', False), ('"echo hi" | pwsh', True), ('"ls" | iex', True), ('echo hi | bash', False),
    ('grep x <<< "$v"', False), ('cat log | grep bash', False), ('Get-Content x | Select-String iex', True),
    ('bash run.sh < input.txt', False), (f'cd x && bash <<EOF{NL}echo hi{NL}EOF', False),
    (f"@'{NL}Get-Date{NL}'@ | iex", True), ("Write-Output 'ls' | pwsh -Command -", True)])
def test_text_fed_to_shell_allowed(command, windows):
    assert_allowed(command, windows)


def test_fed_shell_profile_only():
    """AG unchanged: a string piped into a shell is not judged there (GR-1 is a Codex profile path); Codex: G1."""
    assert guard.judge({'toolCall': {'args': {'command': '"python -i" | pwsh'}}}, WIN_HOME, 'win32') is None
    assert judge('"python -i" | pwsh', True).startswith('guard G1:')
