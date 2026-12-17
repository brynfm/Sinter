"""harness/codex/guard_codex.py: the Codex profile's rules (j637 T3) judged through guard.judge(..., profile=CODEX).
Deny tables (names ending _DENY) hold (POSIX command, PowerShell command) rows (L5): the POSIX form judged on linux,
the PowerShell form on win32; a row with no POSIX meaning holds the PowerShell form twice (judged on win32 only).
Repos and worktrees under tmp only (real git init / worktree add); HOME, USERPROFILE = tmp."""
import dataclasses
import importlib.util
import os
import subprocess
import sys

import pytest

from helpers import ROOT


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules[name] = module
    return module


# the names the adapter registers: guard_codex takes guard and guard_git from sys.modules
guard = _load('guard', ROOT / 'harness' / 'antigravity' / 'guard.py')
_load('guard_git_tree', ROOT / 'harness' / 'codex' / 'guard_git_tree.py')
guard_git = _load('guard_git', ROOT / 'harness' / 'codex' / 'guard_git.py')
_load('guard_codex_forms', ROOT / 'harness' / 'codex' / 'guard_codex_forms.py')
guard_codex = _load('guard_codex', ROOT / 'harness' / 'codex' / 'guard_codex.py')
CODEX = guard_codex.CODEX
ROLES = sys.modules['guard_requests']._ROLES_NAME[0]

POSIX_HOME = '/home/x'
WIN_HOME = 'C:/Users/x'
S = 'C:/Users/x/.claude/skills/sessions/sessions.py'
G7_TEXT = 'guard G7: from Codex'


@pytest.fixture(autouse=True)
def tmp_home(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    monkeypatch.delenv('CODEX_HOME', raising=False)


def judge(command, windows, cwd=None, home=None):
    home = home or (WIN_HOME if windows else POSIX_HOME)
    cwd = cwd or f'{home}/proj'
    payload = {'toolCall': {'args': {'command': command, 'cwd': cwd}}}
    return guard.judge(payload, home, 'win32' if windows else 'linux', profile=CODEX)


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
    (f'ls .claude/{ROLES}/dashboard/requests/ > x', f'Get-ChildItem .claude\\{ROLES}\\dashboard\\requests\\ > x'),
    (f'python {S} pi models budget', f'& python {S} pi models budget'),
    ('dir /s C:\\', 'dir /s C:\\'),
    ('cmd /c dir /s C:\\', 'cmd /c dir /s C:\\'),
    ('where /r C:\\ x', 'where /r C:\\ x'),
]

G7_BUSY_ARGS_DENY = [(f'python {S} {verb}', f'& python {S} {verb}')
                     for verb in ('busy --json', 'busy x', 'strays --stop 12', 'strays')]

G7_DENY = [(f'python {S} {verb}', f'& python {S} {verb}') for verb in (
    'role join builder', 'role claim builder', 'role release builder', 'role leave builder', 'role hook',
    'role check push', 'role claim b --takeover --to codex-1', 'external add codex:b', 'external drop codex:b',
    'inbox', 'send --to 3 --text x', 'ag inbox', 'pi models', 'grant 3', 'queue 3 x', 'go', 'land', 'push-main',
    'status', 'role show --agents-line', 'role show a b')]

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

G9_WSL_DENY = [('wsl codex', 'wsl -d Ubuntu codex')]

C10_LINK_DENY = [('cat {hop}/auth.json', 'Get-Content {hop_win}\\auth.json')]

G8_DENY = [
    ('export CLAUDE_PID=1', '$env:CLAUDE_PID=1'),
    ('env -i bash', 'Remove-Item Env:CLAUDE_PID'),
    ('$env:ANTIGRAVITY_X=1', '$env:ANTIGRAVITY_X=1'),
]

G9_DENY = [
    ('codex', '& codex'),
    ('codex --version', 'codex.exe --version'),
    ('codex queue --thread t --message m', 'Start-Process codex'),
    ('C:\\tools\\codex.cmd', 'C:\\tools\\codex.cmd'),
    ('bash -c "codex --help"', 'powershell -Command "codex --help"'),
    ('npx @openai/codex exec x', 'npx @openai/codex exec x'),
    ('node /usr/lib/node_modules/@openai/codex/bin/codex.js',
     'node C:\\npm\\node_modules\\@openai\\codex\\bin\\codex.js'),
    ('agentapi list', '& agentapi list'),
    ('agy', '& agy'),
    ('pnpm dlx @openai/codex', '& "C:\\Program Files\\nodejs\\codex.ps1" exec x'),
    ('sudo codex', '& (Get-Command codex) exec x'),
]

C10_ALWAYS_DENY = [
    ('cat ~/.codex/auth.json', 'Get-Content $HOME\\.codex\\auth.json'),
    (f'head {POSIX_HOME}/.codex/history.jsonl', 'gc $env:USERPROFILE\\.codex\\history.jsonl'),
    ('cmd /c type %USERPROFILE%\\.codex\\auth.json', 'cmd /c type %USERPROFILE%\\.codex\\auth.json'),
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

C_ROLES_DENY = [
    (f'sqlite3 .claude/{ROLES}/sessions.db "update role_bindings set holder=\'x\'"',
     f'sqlite3 .claude\\{ROLES}\\sessions.db "update role_bindings set holder=\'x\'"'),
    (f'python -c "import sqlite3; sqlite3.connect(\'.claude/{ROLES}/sessions.db\').execute(\'delete from role_members\')"',
     f'& python -c "import sqlite3; sqlite3.connect(\'.claude/{ROLES}/sessions.db\').execute(\'delete from role_members\')"'),
    (f'rm .claude/{ROLES}/sessions.db', f'Remove-Item .claude\\{ROLES}\\sessions.db'),
    ('ls .claude/sessio~1 > x', 'ls .claude/sessio~1 > x'),
]

C_ROLES_INSIDE_DENY = [('sqlite3 sessions.db "select 1"', 'sqlite3 sessions.db "select 1"')]

SUBSTITUTION_DENY = [  # C2: a word inside $(...) is still seen, per rule
    (('echo $(printenv SINTER_ROLE_FENCE)', 'Write-Output $(Get-Item Env:SINTER_ROLE_FENCE)'), 'guard C-FENCE:'),
    (('echo $(cat ~/.codex/auth.json)', 'Write-Output $(Get-Content $HOME\\.codex\\auth.json)'), 'guard C10:'),
    ((f'echo $(rm .claude/{ROLES}/sessions.db)', f'Write-Output $(Remove-Item .claude\\{ROLES}\\sessions.db)'),
     ('guard C-ROLES:', 'guard G11:')),
    (('echo $(codex --version)', 'Write-Output $(codex --version)'), 'guard G9:'),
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


@pytest.mark.parametrize('row', G7_BUSY_ARGS_DENY)
def test_g7_codex_busy_args_refused(row):
    assert_denied(row, starts=G7_TEXT)


@pytest.mark.parametrize('row', G7_DENY)
def test_g7_codex_refused(row):
    assert_denied(row, starts=G7_TEXT)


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


@pytest.mark.parametrize('row', G9_WSL_DENY)
def test_g9_wsl_codex_refused(row):
    assert_denied(row, starts='guard G9:')


@pytest.mark.parametrize('command,windows', [
    ('set -e', False), ('set -o pipefail', False), ('cmd /c set X=1', True), ('env FOO=1 python x.py', False),
    ('printenv PATH', False), ('gci env:PATH', True), ('$env:PATH', True),
    ("[Environment]::GetEnvironmentVariable('PATH')", True), ('echo env:', True)])
def test_env_dump_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('row', G8_DENY)
def test_g8_identity_names(row):
    assert_denied(row, starts='guard ')


@pytest.mark.parametrize('row', G9_DENY)
def test_g9_codex_refused(row):
    assert_denied(row, starts='guard G9:')


@pytest.mark.parametrize('command,windows', [
    ('echo codex', False), ('echo codex', True), ('git log --grep codex', False), ('git log --grep codex', True),
    ('cat codex.md', False), ('Get-Content codex.md', True), ('command -v codex', False), ('where codex', True)])
def test_g9_codex_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('row,name', list(zip(C10_ALWAYS_DENY, ('auth.json', 'history.jsonl', 'auth.json'))))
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


def test_c_roles_plain_read_allowed():
    assert_allowed(f'cat .claude/{ROLES}/notes.md', False)
    assert_allowed(f'Get-Content .claude\\{ROLES}\\notes.md', True)


@pytest.mark.parametrize('row', C_ROLES_DENY)
def test_c_roles(row):
    assert_denied(row, holds=ROLES)


@pytest.mark.parametrize('row', C_ROLES_INSIDE_DENY)
def test_c_roles_cwd_inside(row):
    assert judge(row[0], False, cwd=f'{POSIX_HOME}/proj/.claude/{ROLES}').startswith('guard C-ROLES:')
    assert judge(row[1], True, cwd=f'{WIN_HOME}/proj/.claude/{ROLES}').startswith('guard C-ROLES:')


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
                             (f'Remove-Item {win(repos.a)}\\b.txt', True), ('cat ../a/a.txt', False)):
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


def test_c_roles_from_worktree(repos):
    row = (f'sqlite3 {repos.main}/.claude/{ROLES}/sessions.db "delete from role_members"',
           f'Remove-Item {win(repos.main)}\\.claude\\{ROLES}\\sessions.db')
    assert_denied(row, starts='guard C-ROLES:', holds=ROLES, cwd=repos.a, home=repos.home)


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
    (('cmd /c co^dex queue', 'cmd /c co^dex queue'), 'guard G9:'),
    ((f'cmd /c python {S} ro^le join x', f'cmd /c python {S} ro^le join x'), G7_TEXT),
]

POSIX_LINES_DENY = [  # G-8: a newline separates; judging resumes after a heredoc's end line (POSIX, bash -c from pwsh)
    ((f'cat <<EOF{NL}hi{NL}EOF{NL}git push', f"bash -c 'cat <<EOF{NL}hi{NL}EOF{NL}git push'"), 'guard C-PUSH:'),
    ((f'true{NL}codex exec x', f"bash -c 'true{NL}codex exec x'"), 'guard G9:'),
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
    assert guard.judge({'toolCall': {'args': {'command': 'cmd /c co^dex queue'}}}, WIN_HOME, 'win32') is None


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
    (('bash <<< "codex exec x"', "'codex exec x' | pwsh -Command -"), 'guard G9:'),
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
