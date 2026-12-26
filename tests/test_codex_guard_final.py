"""j637 final fix B: Codex guard forms the final review found unread (F-3 .. F-9, R2-1, R2-2). Deny tables (names
ending _DENY) hold (POSIX command, PowerShell command) rows (L5), as tests/test_codex_guard.py; HOME, USERPROFILE =
tmp. No git repo needed: every row is refused before G2-G4 read a tree."""
import pytest

from test_codex_guard import assert_allowed, assert_denied, guard, guard_git, judge, POSIX_HOME, S

NL = chr(10)

RUNNER_PUSH_DENY = [  # F-3: shells and launchers the guard did not model
    ('fish -c "git push"', "nu -c 'git push'"),
    ('tcsh -c "git push"', "& tcsh -c 'git push origin main'"),
    ('csh -c "git push origin main"', "csh -c 'git push origin main'"),
    ('xonsh -c "git push"', 'xonsh -c "git push"'),
    ('nu -c "git push"', 'nu -c "cd x; git push"'),
    ('script -q -c "git push" /dev/null', 'script -q -c "git push" NUL'),
    ('tmux new -d "git push"', 'tmux new -d "git push"'),
    ('screen -dm git push', 'screen -dm git push'),
    ('watch "git push"', 'watch "git push"'),
    ('forfiles /c "cmd /c git push"', 'forfiles /c "cmd /c git push"'),
    ('/usr/lib/git-core/git-push origin main', '& "C:/Program Files/Git/mingw64/libexec/git-core/git-push.exe" origin'),
    ('git-send-pack x main', 'git-send-pack.exe x main'),
    ('echo "git push" | fish', "'git push' | nu"),
    (f'tcsh <<EOF{NL}git push{NL}EOF', f"@'{NL}git push{NL}'@ | tcsh"),
]
RUNNER_PYTHON_DENY = [('fish -c python', 'nu -c python'), ('tmux new python', 'tmux new python')]
ALIAS_DENY = [  # F-3: a renamed or looked-up git
    ('alias g=git; g push', 'Set-Alias g git; g push'),
    ("alias g='git push'", 'New-Alias g git'),
    ('g() { git "$@"; }; g push', 'function g { git @args }; g push'),
    ('function g { git "$@"; }; g push', 'sal -Name g -Value git.exe; g push'),
    ('$(which git) push', '& (Get-Command git) push'),
    ('`command -v git` push', '& (gcm git.exe) push'),
    ('doskey g=git $*', 'doskey g=git $*'),
    ("[scriptblock]::Create('git push').Invoke()", "[scriptblock]::Create('git push').Invoke()"),
    ('${function:g} = { git push }', '${function:g} = { git push }'),
]
G7_MODULE_FORMS = [  # F-4: sessions run as a module or from -c
    ('python -m sessions grant x', '& python -m sessions grant x'),
    (f'cd {POSIX_HOME}/.claude/skills/sessions; python -m sessions role join b',
     'Set-Location C:/Users/x/.claude/skills/sessions; python -m sessions role join b'),
    ('python3 -msessions grant x', 'py -msessions grant x'),
    ('python -I -m sessions status --doing x', 'python -Im sessions status --doing x'),
    ('python -m skills.sessions.skill.sessions grant x', 'python -m sessions.__main__ grant x'),
    ('python -m sessions', '& python -m sessions'),
    ('python -c "import sessions; sessions.main()"', "python -c 'import runpy; runpy.run_path(\"sessions.py\")'"),
]
STARTINFO_DENY = [  # F-5
    ("pwsh -c '(Get-Process -Id $PID).StartInfo.EnvironmentVariables'",
     '(Get-Process -Id $PID).StartInfo.EnvironmentVariables'),
    ("pwsh -c '[Diagnostics.Process]::GetCurrentProcess().StartInfo.Environment'",
     '$p = [Diagnostics.Process]::GetCurrentProcess(); $p.StartInfo.Environment.Keys'),
]
BRACE_DENY = [  # F-6
    ('cat ~/.co{d,}ex/auth.json', 'Get-Content ~/.co{d,}ex/auth.json'),
    ('cat ~/{.codex,x}/config.toml', 'gc $HOME/{.codex,x}/config.toml'),
    ('cat $HOME/.c{o,}dex/hooks.json', 'gc $env:USERPROFILE/.c{o,}dex/hooks.json'),
    ('cat ~/.co{c..e}ex/auth.json', 'gc ~/.co{c..e}ex/auth.json'),
    ('ls ~/{a,b}', 'ls ~/{a,b}'),
    ('cat proj/.co{d,x}ex/config.toml', 'gc proj/.co{d,x}ex/config.toml'),
    (f'cat {POSIX_HOME}/{{a,b}}.txt', 'gc C:/Users/x/{a,b}.txt'),
]
AGENTS_DENY = [  # F-9
    ('echo x > ~/.agents/skills/sinter-roles/SKILL.md', "Set-Content ~/.agents/skills/sinter-roles/SKILL.md 'x'"),
    ('rm -rf ~/.agents', 'Remove-Item -Recurse ~/.agents'),
    ('cp x.md $HOME/.agents/skills/a/SKILL.md', 'Copy-Item x.md $env:USERPROFILE\\.agents\\skills\\a\\SKILL.md'),
    ('mv ~/.agents/skills/a /tmp/a', 'Move-Item ~/.agents/skills/a C:/t/a'),
    ('sed -i s/a/b/ .agents/skills/a/SKILL.md', 'ni .agents/skills/a/SKILL.md'),
    ('rm -r ~/.agent?/skills', 'ri -r ~/.agent*/skills'),
    ('echo x > ~/.agents/sinter/rules/testing.md', "Set-Content ~/.agents/sinter/rules/testing.md 'x'"),
    ('cp x.json $HOME/.agents/sinter/installed.json', 'Copy-Item x.json $env:USERPROFILE\\.agents\\sinter\\installed.json'),
    ('cp x.json ~/.agents/sinter/root.json', "Set-Content ~/.agents/sinter/run.py 'x'"),
    ('cd ~/.agents/skills && rm -r a', 'Set-Location ~/.agents/skills; Remove-Item -Recurse a'),
]
COMMIT_MESSAGE_PUSH_DENY = [  # R2-1: only the message value is data
    ('git commit -m x -- push', 'git commit -m x -- push'),
    ('git commit -m "$(git push)" -- a.txt', 'git commit -m "$(git push)" -- a.txt'),
    ('git commit -m x push', 'git commit -m x push'),
    ('git commit -F push.txt -m x push', 'git commit -F push.txt -m x push'),
]
XARGS_FED_DENY = [  # R2-2: xargs turns its stdin into git's arguments
    (f'xargs git <<EOF{NL}push{NL}EOF', f"@'{NL}push{NL}'@ | xargs git"),
    ('xargs git <<< push', "'push' | xargs git"),
    ('echo push origin | xargs git', "Write-Output push | xargs git"),
    (f'xargs git -C . <<EOF{NL}push origin{NL}EOF', "'push' | xargs git -C ."),
    (f'xargs git <<-END{NL}{chr(9)}push{NL}{chr(9)}END', "echo push | xargs -0 git"),
]


def deny_tables():
    return {name: value for name, value in globals().items() if name.endswith('_DENY')}


def test_every_refusal_has_powershell_twin():
    tables = deny_tables()
    assert len(tables) >= 5
    for name, rows in tables.items():
        for row in rows:
            assert len(row) == 2 and all(isinstance(part, str) and part.strip() for part in row), (name, row)


@pytest.mark.parametrize('row', RUNNER_PUSH_DENY + XARGS_FED_DENY + COMMIT_MESSAGE_PUSH_DENY)
def test_push_through_unmodelled_forms_refused(row):
    assert_denied(row, starts='guard C-PUSH:')


def test_xargs_placeholder_refused():
    """`git {}`: G4 (no git command the guard knows) refuses it before C-PUSH reads the body."""
    assert_denied((f'xargs -I{{}} git {{}} <<EOF{NL}push origin{NL}EOF', "'push' | xargs -I{} git {}"), starts='guard ')


@pytest.mark.parametrize('row', RUNNER_PYTHON_DENY)
def test_python_prompt_through_runners_refused(row):
    assert_denied(row, starts='guard G1:')


@pytest.mark.parametrize('row', ALIAS_DENY)
def test_alias_of_git_refused(row):
    assert_denied(row, starts='guard C-PARSE:')


@pytest.mark.parametrize('row', G7_MODULE_FORMS)
def test_sessions_module_form_left_to_sessions_py_for_codex(row):
    assert_allowed(row[0], False)
    assert_allowed(row[1], True)


def test_sessions_module_form_refused_for_antigravity_too():
    for command, windows in (('python -m sessions grant x', False), ('& python -m sessions grant x', True)):
        assert guard.judge({'toolCall': {'args': {'command': command, 'cwd': '/w'}}}, POSIX_HOME,
                           'win32' if windows else 'linux').startswith('guard G7:')


@pytest.mark.parametrize('row', STARTINFO_DENY)
def test_startinfo_environment_refused(row):
    assert_denied(row, starts='guard C-FENCE:')


@pytest.mark.parametrize('row', BRACE_DENY)
def test_braces_in_home_or_codex_names_refused(row):
    assert_denied(row, starts='guard C10:')


@pytest.mark.parametrize('row', AGENTS_DENY)
def test_agents_skills_writes_refused(row):
    assert_denied(row, starts='guard C10:')


def test_agents_skills_write_inside_refused():
    for command, windows, home in (('rm SKILL.md', False, POSIX_HOME), ('Remove-Item SKILL.md', True, 'C:/Users/x')):
        text = judge(command, windows, cwd=f'{home}/.agents/skills/a', home=home)
        assert (text or '').startswith('guard C10:'), (command, text)


ALLOWED = [  # (command, windows)
    ('watch ls', False), ('tmux ls', False), ('fish -c "ls -l"', False), ('nu -c "ls"', True),
    ("alias ll='ls -l'", False), ('Set-Alias ll Get-ChildItem', True), ('function f { ls }', True),
    ('which git', False), ('Get-Command git', True), ('cat git-notes.md', False),
    (f'python {S} role show', False), ('python -m sessions role show', False), ('python -m sessions busy', True),
    ('python -m pytest tests/sessions', False), ('python -c "print(1)"', False), ('echo -m sessions', False),
    ('echo {a,b}', False), ('ls src/{a,b}.py', False), ('gci | % { $_.Name }', True),
    ('npx prettier x', False), ('npm test', True),
    ('cat ~/.agents/skills/sinter-roles/SKILL.md', False), ('Get-Content ~/.agents/skills/sinter-roles/SKILL.md', True),
    ('cat ~/.agents/sinter/rules/testing.md', False), ('Get-Content ~/.agents/sinter/rules/testing.md', True),
    ('ls ~/.agents/skills', False), ('Get-ChildItem ~/.agents/skills', True), ('rm ~/.agents-old/x', False),
    ('ls | xargs cat', False), (f'xargs echo <<EOF{NL}push{NL}EOF', False), ("'a' | xargs echo", True),
]


@pytest.mark.parametrize('command, windows', ALLOWED)
def test_ordinary_forms_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('text', ['git commit -m push -- a.txt', 'git commit -m "push the fix" -- a.txt',
                                  'git commit --message=push -- a.txt', 'git commit --message push -- a.txt',
                                  'git commit -mpush -- a.txt', 'git commit -qm push -- a.txt',
                                  'git commit -m x -m push -- a.txt', 'git commit --mess push -- a.txt'])
def test_commit_message_is_data(text):
    """R2-1: the value of commit's -m/--message is never run; push there is no push."""
    for windows in (False, True):
        assert guard_git.push_refusal(_words(text), windows) is None, (text, windows)


def _words(text):
    import shlex
    return shlex.split(text)
