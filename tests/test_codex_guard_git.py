"""harness/codex/guard_git.py (j637 T3a, W1, W2, lead rulings d348): rules.ts G2-G4 ported for Codex, C-PUSH, the
git worktree reader. Repos and worktrees under tmp only (real git init / worktree add); HOME, USERPROFILE = tmp home.
Every refusal is checked in Bash and PowerShell spelling (L5)."""
import dataclasses
import importlib.util
import os
import re
import subprocess
import sys
import tempfile

import pytest

from helpers import ROOT


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.modules['guard_git_tree'] = _load('guard_git_tree', ROOT / 'harness' / 'codex' / 'guard_git_tree.py')
guard_git = _load('codex_guard_git', ROOT / 'harness' / 'codex' / 'guard_git.py')
guard = _load('codex_guard_git_ag_parser', ROOT / 'harness' / 'antigravity' / 'guard.py')  # the line parser T3 uses

RULES_TEST = ROOT / 'mods' / 'guard' / 'tests' / 'rules.test.ts'
PARITY_DESCRIBES = ('G2 sweeping add', 'G3 commit without paths', 'G4 destroying others work',
                    'more git forms that sweep or discard')
RULES_TS_CASE_FLOOR = 195  # cases parsed from rules.test.ts at build (j637 T3a); fewer = its format changed
PUSH_TEXT = 'guard C-PUSH:'


# ---- fixtures: one main checkout, worktrees under <home>/.codex/worktrees, another repo

def _git(*args, cwd, home):
    env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home), 'GIT_CONFIG_NOSYSTEM': '1'}
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c',
                           'commit.gpgsign=false', *args], cwd=cwd, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


@dataclasses.dataclass
class Repos:
    home: object
    main: object
    a: object  # Acme's worktree, this chat's
    b: object  # Acme's worktree, a sibling chat's
    c: object  # Other's worktree
    other: object
    plain: object  # a plain folder under .codex/worktrees


@pytest.fixture(scope='module')
def repos(tmp_path_factory):
    base = tmp_path_factory.mktemp('codex_git')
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
    plain = worktrees / 'plain'
    plain.mkdir()
    (plain / 'f.txt').write_text('f\n', encoding='utf-8')
    return Repos(home, made['Acme'], worktrees / 'a', worktrees / 'b', worktrees / 'c', made['Other'], plain)


@pytest.fixture(autouse=True)
def tmp_home(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))


@pytest.fixture(autouse=True)
def temp_elsewhere(monkeypatch, tmp_path_factory):
    """pytest's folders sit under the temp folder, where G2-G4 leave scratch repos alone: the temp folder moved to a
    sibling, so the repos here are project trees."""
    root = tmp_path_factory.getbasetemp() / 'guard-temp'
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(tempfile, 'tempdir', str(root))
    return root


def posix(path):
    return path.as_posix()


def judge_line(text, windows, cwd, home=None):
    """What T3 wires: each command of the line through C-PUSH and the git rules, the commands before it passed on."""
    parsed = guard._windows_parse(text) if windows else guard.plain_segments(text)
    assert parsed is not None, text
    before = []
    for argv, _ in parsed:
        if not argv:
            continue
        said = guard_git.push_refusal(argv, windows) or guard_git.git_rule(argv, windows, str(cwd), before, home)
        if said:
            return said
        before.append(argv)
    return None


def stop_parsing(text):
    """The PowerShell `--%` spelling of a git command line: `git X` -> `git --% X`."""
    return re.sub(r'(^|; )git ', r'\1git --% ', text, count=1)


# ---- parity with rules.test.ts

STRING = re.compile(r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*\"""")
ESCAPES = {'n': '\n', 't': '\t', '\\': '\\', "'": "'", '"': '"'}


def _unquote(literal):
    body, out, at = literal[1:-1], [], 0
    while at < len(body):
        if body[at] != '\\':
            out.append(body[at])
            at += 1
            continue
        code = body[at + 1]
        if code not in ESCAPES:
            raise ValueError(literal)
        out.append(ESCAPES[code])
        at += 2
    return ''.join(out)


def _call_text(block, start):
    """The text inside the parentheses that open at block[start]: strings skipped, brackets balanced."""
    depth, at = 0, start
    while at < len(block):
        quoted = STRING.match(block, at)
        if quoted:
            at = quoted.end()
            continue
        if block[at] in '([{':
            depth += 1
        elif block[at] in ')]}':
            depth -= 1
            if depth == 0:
                return block[start + 1:at]
        at += 1
    raise ValueError(f'unbalanced call at {start}')


def _top_level_args(text):
    args, depth, at, begin = [], 0, 0, 0
    while at < len(text):
        quoted = STRING.match(text, at)
        if quoted:
            at = quoted.end()
            continue
        if text[at] in '([{':
            depth += 1
        elif text[at] in ')]}':
            depth -= 1
        elif text[at] == ',' and depth == 0:
            args.append(text[begin:at].strip())
            begin = at + 1
        at += 1
    tail = text[begin:].strip()
    return args + ([tail] if tail else [])


def _string_list(array):
    """The strings of a `[...]` literal, or None when it holds anything else (a nested list, a name)."""
    if not (array.startswith('[') and array.endswith(']')):
        return None
    inner = array[1:-1]
    if STRING.sub('', inner).replace(',', '').strip():
        return None
    try:
        return [_unquote(literal) for literal in STRING.findall(inner)]
    except ValueError:
        return None


def parity_calls():
    """[(rule id or None for allowed, [texts], opts text, kinds or None)] from the G2-G4 describes; skipped count."""
    source = RULES_TEST.read_text(encoding='utf-8')
    calls, skipped = [], 0
    for name in PARITY_DESCRIBES:
        start = source.index(f"describe('{name}'")
        block = source[start:source.index('\n})\n', start)]
        kinds = None
        for found in re.finditer(r'const kinds = (\{[^}]*\}) as const|\b(blocked|allowed)\(', block):
            if found.group(1):
                kinds = {_unquote(key): kind for key, kind in
                         re.findall(r"""('[^']*'|"[^"]*")\s*:\s*'(file|dir)'""", found.group(1))}
                continue
            args = _top_level_args(_call_text(block, found.end() - 1))
            rule = None
            if found.group(2) == 'blocked':
                rule, args = _unquote(args[0]), args[1:]
            texts = _string_list(args[0])
            opts = re.sub(r'\s+', ' ', args[1]) if len(args) > 1 else '{}'
            if texts is None or opts not in ('{}', "{ shell: 'powershell' }", '{ kinds }'):
                skipped += len(STRING.findall(args[0])) or 1
                continue
            calls.append((rule, texts, opts, kinds if opts == '{ kinds }' else None))
    return calls, skipped


def test_parity_with_rules_ts(tmp_path):
    calls, skipped = parity_calls()
    count = sum(len(texts) for _, texts, _, _ in calls)
    assert count >= RULES_TS_CASE_FLOOR, f'parsed {count} cases (skipped {skipped}): rules.test.ts format changed?'
    wrong = []
    for number, (rule, texts, opts, kinds) in enumerate(calls):
        dev = tmp_path / f'case{number}' / 'Dev'
        project = dev / 'Acme'
        (project / '.git').mkdir(parents=True)  # a main checkout standing in for rules.test.ts's C:/Dev/Acme
        for path, kind in (kinds or {}).items():
            assert path.startswith('C:/Dev/Acme/'), path
            target = project / path[len('C:/Dev/Acme/'):]
            if kind == 'dir':
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('', encoding='utf-8')
        windows = opts == "{ shell: 'powershell' }"
        for text in texts:
            line = text.replace('/c/Dev', posix(dev)).replace('C:/Dev', posix(dev))
            said = judge_line(line, windows, posix(project))
            if rule is None and said is not None or rule is not None and not (said or '').startswith(f'guard {rule}:'):
                wrong.append((rule, text, opts, said))
    assert wrong == []


def test_parity_texts_verbatim(tmp_path):
    (tmp_path / '.git').mkdir()
    g4 = judge_line('git checkout HEAD -- a', False, posix(tmp_path))
    assert g4.startswith('guard G4: `git checkout HEAD -- a` can overwrite or discard')
    for words in ('.claude/rules/sessions.md', 'this repository or a folder above it', 'touch', 'git diff -- <path>'):
        assert words in g4
    assert 'git merge --ff-only <branch>' in judge_line('git merge x', False, posix(tmp_path))
    assert 'wildcard' in judge_line("git commit -m x -- 'src/*'", False, posix(tmp_path))
    assert judge_line('git add -A', False, posix(tmp_path)).startswith(
        'guard G2: `git add -A` stages every change in the shared working tree')
    assert judge_line('git commit -m x', False, posix(tmp_path)).startswith('guard G3: this `git commit` names no paths')


# ---- the shared tree: main checkout

SHARED_DENIED = [
    ('G2', 'git add -A'), ('G2', 'git add .'), ('G3', 'git commit --amend -m x'), ('G3', 'git commit -am x'),
    ('G3', 'git commit -m x'), ('G4', 'git stash'), ('G4', 'git reset --hard'), ('G4', 'git checkout -- f'),
    ('G4', 'git switch main'), ('G4', 'git rebase main'), ('G4', 'git pull'), ('G4', 'git clean -fdx'),
    ('G4', 'git merge --abort'), ('G4', 'git.exe stash'), ('G4', 'git -c alias.s=stash s'),
]
SHARED_ALLOWED = ['git stash push -- a b', 'git stash list', 'git clean -n', 'git merge --ff-only x',
                  'git restore --staged a', 'git commit -m x -- a.txt', 'git status']


def test_shared_tree_cases(repos):
    for rule, text in SHARED_DENIED:
        for line, windows in ((text, False), (text, True), (stop_parsing(text), True)):
            said = judge_line(line, windows, repos.main) or ''
            assert said.startswith(f'guard {rule}:'), (line, windows, said)
    for text in SHARED_ALLOWED:
        for line, windows in ((text, False), (text, True), (stop_parsing(text), True)):
            assert judge_line(line, windows, repos.main) is None, (line, windows)


def test_no_tree_rules_on(tmp_path):
    """Outside any checkout the target is no linked worktree: the rules stay on (d348 ruling 1)."""
    for windows in (False, True):
        assert judge_line('git stash', windows, tmp_path).startswith('guard G4:')


# ---- scratch repos: under the temp folder G2-G4 stay off (paths only, nothing made)

def _scratch_cases(rule, lines, project, scratch):
    for line in lines:
        for windows in (False, True):
            said = judge_line(line, windows, posix(project)) or ''
            assert said.startswith(f'guard {rule}:'), (line, windows, said)
            assert judge_line(line, windows, posix(scratch)) is None, (line, windows)


def test_g2_whole_tree_add_allowed_in_a_scratch_repo(tmp_path, temp_elsewhere):
    _scratch_cases('G2', ['git add -A', 'git add .'], tmp_path / 'Dev' / 'proj', temp_elsewhere / 'scratch')


def test_g3_commit_without_paths_allowed_in_a_scratch_repo(tmp_path, temp_elsewhere):
    _scratch_cases('G3', ['git commit -m x', 'git commit -a -m x'], tmp_path / 'Dev' / 'proj',
                   temp_elsewhere / 'scratch')


def test_g4_discard_allowed_in_a_scratch_repo(tmp_path, temp_elsewhere):
    lines = ['git checkout -- .', 'git restore .', 'git reset --hard', 'git stash', 'git merge x', 'git pull',
             'git rebase x', 'git switch -f x']
    _scratch_cases('G4', lines, tmp_path / 'Dev' / 'proj', temp_elsewhere / 'scratch')


def test_scratch_repo_is_below_the_temp_folder_resolved():
    temp = tempfile.gettempdir()
    scratch = guard_git.in_scratch_repo
    assert scratch(os.path.join(temp, 'scratch', 'sub')) and not scratch(temp)
    assert not scratch(os.path.join(temp, 'scratch', '..', '..', 'proj')) and not scratch(None)
    assert not scratch(temp + 'x')  # a sibling sharing the prefix
    assert scratch(os.path.join(temp.upper(), 'scratch')) == (os.name == 'nt')  # case-insensitive on Windows only


def test_scratch_repo_not_when_temp_is_a_root_or_holds_home(tmp_path, monkeypatch):
    """Final review F-M2: a temp folder that is a drive or file system root, or home (tmp_home: tmp_path) or a folder
    above it, holds projects: nothing below it counts as scratch. A temp folder below home still does. Paths only."""
    scratch = guard_git.in_scratch_repo
    target = str(tmp_path / 'tmp' / 'scratch')
    for temp in (os.path.abspath(os.sep), str(tmp_path.parent), str(tmp_path)):
        monkeypatch.setattr(tempfile, 'tempdir', temp)
        assert not scratch(target), temp
        assert not scratch(target, str(tmp_path)), temp
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'tmp'))
    assert scratch(target) and scratch(target, str(tmp_path))
    assert not scratch(target, str(tmp_path / 'tmp' / 'scratch' / 'home'))  # a given home below temp


def test_scratch_repo_moved_by_git_env_or_a_target_outside_stays_refused(tmp_path, temp_elsewhere):
    scratch = posix(temp_elsewhere / 'scratch')
    assert judge_line('GIT_DIR=x git add -A', False, scratch).startswith('guard G2:')
    assert judge_line(f'git -C {posix(tmp_path)} add -A', False, scratch).startswith('guard G2:')
    assert judge_line(f'git --work-tree={posix(tmp_path)} add -A', False, scratch).startswith('guard G2:')


# ---- C-PUSH

PUSHES = ['git push', 'git push origin main', 'git -C x push', 'git.exe push', 'git -c k=v push',
          'git --no-pager push', 'git -c alias.p=push p']


def _ag_judge(command, home, windows):
    profile = dataclasses.replace(guard.AG, name='codex-git-test', segment_rules=(guard_git.push_refusal,))
    payload = {'toolCall': {'name': 'run_command', 'args': {'command': command}}}
    return guard.judge(payload, posix(home), 'win32' if windows else 'linux', profile)


def test_push_refused_everywhere(repos):
    for cwd in (repos.main, repos.a):
        for text in PUSHES:
            for line, windows in ((text, False), (text, True), (stop_parsing(text), True)):
                said = judge_line(line, windows, cwd) or ''
                assert said.startswith(PUSH_TEXT), (line, windows, cwd, said)
    assert guard_git.push_refusal(['git', 'push'], False) == (
        'guard C-PUSH: from Codex, pushing belongs to the session that lands the work. Commit by pathspec and say it '
        'is ready.')
    for command, windows in (('bash -c "git push"', False), ('sh -c "cd x && git push origin main"', False),
                             ('pwsh -Command "git push"', True), ('powershell -c "git --% push"', True),
                             ('bash -c "git push"', True)):
        assert (_ag_judge(command, repos.home, windows) or '').startswith(PUSH_TEXT), command
    for line, windows in (('git -C $(pwd) push', False), ('git -C $(pwd) push', True),
                          ('git --git-dir=$(x) push', False)):  # the substitution hides what runs: refused
        assert (judge_line(line, windows, repos.a) or '').startswith('guard '), line
    for text in ('git status', 'git stash push -- a.txt', 'git log --grep codex', 'git commit -m push -- a.txt'):
        assert guard_git.push_refusal(text.split(), False) is None
    for text in ('git log --grep push', 'git commit -m x -- push', 'git submodule foreach git push',
                 'git subtree push --prefix src origin main', 'git stash push -- push'):  # G-5: in doubt, refused
        assert guard_git.push_refusal(text.split(), False) == guard_git.PUSH_TEXT, text


# ---- the worktree reader

def _same(left, right):
    return os.path.normcase(os.path.realpath(str(left))) == os.path.normcase(os.path.realpath(str(right)))


def test_git_tree_matches_git(repos):
    for cwd, linked in ((repos.main, False), (repos.a, True)):
        top, common = _git('rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir',
                           cwd=cwd, home=repos.home).splitlines()
        tree = guard_git.git_tree(str(cwd))
        assert tree is not None
        assert _same(tree.root, top) and _same(tree.common, common)
        assert tree.linked is linked
        assert _same(tree.main_root, repos.main)
    (repos.a / 'sub').mkdir(exist_ok=True)
    assert _same(guard_git.git_tree(str(repos.a / 'sub')).root, repos.a)


def test_git_tree_odd_shapes(tmp_path, repos):
    garbage = tmp_path / 'garbage'
    garbage.mkdir()
    (garbage / '.git').write_text('not a gitdir line\n', encoding='utf-8')
    binary = tmp_path / 'binary'
    binary.mkdir()
    (binary / '.git').write_bytes(b'gitdir: \xff\xfe\x00')
    missing = tmp_path / 'missing'
    (missing / 'gd').mkdir(parents=True)
    (missing / '.git').write_text(f'gitdir: {posix(missing / "gd")}\n', encoding='utf-8')
    (missing / 'gd' / 'commondir').write_text('../nowhere\n', encoding='utf-8')
    unreadable = tmp_path / 'unreadable'
    (unreadable / 'gd' / 'commondir').mkdir(parents=True)  # a folder where a file belongs: reading it fails
    (unreadable / '.git').write_text(f'gitdir: {posix(unreadable / "gd")}\n', encoding='utf-8')
    forged = tmp_path / 'forged'  # names a real worktree's git dir that does not name it back
    forged.mkdir()
    real = (repos.a / '.git').read_text(encoding='utf-8')
    (forged / '.git').write_text(real, encoding='utf-8')
    for folder in (garbage, binary, missing, unreadable, forged):
        assert guard_git.git_tree(str(folder)) is None, folder
        assert judge_line('git stash', False, folder).startswith('guard G4:')  # callers: outside, rules on


def test_worktree_git_rules_off(repos):
    for text in ('git stash', 'git reset --hard', 'git add -A'):
        for line, windows in ((text, False), (text, True), (stop_parsing(text), True)):
            assert judge_line(line, windows, repos.a) is None, (line, windows)
    for line, windows in (('git push', False), ('git push', True), ('git --% push', True)):
        assert judge_line(line, windows, repos.a).startswith(PUSH_TEXT)
    a = posix(repos.a)
    for line, windows in ((f'cd {a} && git stash', False), (f'git -C {a} stash', False),
                          (f'Set-Location {a}; git stash', True)):
        assert judge_line(line, windows, repos.a) is None, line


def test_acting_tree_main_from_worktree(repos):
    """d348 ruling 1: the tree a git call acts on decides, never the session's folder alone."""
    main, a = posix(repos.main), posix(repos.a)
    cases = [
        (f'git -C {main} reset --hard', False), (f'git --% -C {main} reset --hard', True),
        (f'git --git-dir={main}/.git --work-tree={main} checkout -- .', False),
        (f'git --git-dir={main}/.git --work-tree={main} checkout -- .', True),
        (f'git --work-tree {main} stash', False), (f'git --work-tree {main} stash', True),
        (f'cd {main} && git stash', False), (f'cd {main}; git stash', False),
        (f'Set-Location {main}; git stash', True), (f'sl {main}; git stash', True), (f'chdir {main}; git stash', True),
        (f'pushd {main} && git stash', False), (f'pushd {main}; git stash', True),
        (f'cd {a}/../../../../Dev/Acme && git stash', False),
        (f'git -C {a} -C ../../../../Dev/Acme stash', False),
        ('git -C $R stash', False), ('git -C $env:R stash', True), ('git -C %R% stash', True),
        ('cd $X && git stash', False), ('Set-Location $repo; git stash', True), ('cd ~ && git stash', False),
        ('git -C $(git rev-parse --show-toplevel) stash', False),
        ('git -C $(git rev-parse --show-toplevel) stash', True), ('git -C `pwd` stash', False),
        ('popd; git stash', False),
        ('Pop-Location; git stash', True), (f'git -C {a}/no-such-folder stash', False),
        (f'GIT_DIR={main}/.git git stash', False), (f"$env:GIT_DIR='{main}/.git'; git stash", True),
        (f'git --git-dir={a}/.git --work-tree={main} stash', False),
    ]
    for line, windows in cases:
        said = judge_line(line, windows, repos.a) or ''
        assert said.startswith('guard G4:'), (line, windows, said)
    hidden = [['bash', '-c', f'cd {main} && git stash']]  # T3 passes a runner's own argv before its inner commands
    assert guard_git.git_rule(['git', 'stash'], False, str(repos.a), hidden).startswith('guard G4:')
    assert guard_git.git_rule(['git', 'stash'], True, str(repos.a), [['iex', 'x']]).startswith('guard G4:')


# ---- W1 and the C10 exception

@pytest.fixture
def make_link():
    """A junction (Windows) or symlink to a folder; removed after the test, its target untouched."""
    made = []

    def link(at, target):
        if sys.platform == 'win32':
            import _winapi
            _winapi.CreateJunction(str(target), str(at))
        else:
            os.symlink(target, at, target_is_directory=True)
        made.append(at)

    yield link
    for at in made:
        os.rmdir(at) if sys.platform == 'win32' else os.unlink(at)


def test_inside_project(repos, tmp_path, make_link):
    home, cwd = str(repos.home), str(repos.a)
    assert guard_git.inside_project(str(repos.a / 'a.txt'), cwd, home)
    assert guard_git.inside_project('new/file.txt', cwd, home)
    assert guard_git.inside_project(str(repos.main / 'a.txt'), cwd, home)
    for outside in (repos.c / 'a.txt', repos.c, repos.plain / 'f.txt', repos.b / 'a.txt', repos.other / 'a.txt'):
        assert not guard_git.inside_project(str(outside), cwd, home), outside
    assert not guard_git.inside_project(str(repos.a / '..' / 'b' / 'a.txt'), cwd, home)
    assert not guard_git.inside_project('$X/a.txt', cwd, home)
    assert not guard_git.inside_project(str(repos.a / 'a.txt'), str(tmp_path), home)  # no tree at cwd
    link = tmp_path / 'link'
    make_link(link, repos.a)
    assert not guard_git.inside_project(str(link / 'a.txt'), str(link), home)  # cwd through a link
    assert not guard_git.inside_project(str(link / 'a.txt'), cwd, home)  # path through a link
    inner = repos.a / 'inner-link'
    make_link(inner, tmp_path)
    assert not guard_git.inside_project(str(inner / 'x.txt'), cwd, home)


def test_own_codex_worktree(repos, tmp_path, make_link):
    home, cwd = str(repos.home), str(repos.a)
    assert guard_git.own_codex_worktree(str(repos.a / 'a.txt'), cwd, home)
    assert guard_git.own_codex_worktree('sub/new.txt', cwd, home)
    assert not guard_git.own_codex_worktree(str(repos.b / 'a.txt'), cwd, home)  # a sibling chat, same repo
    assert not guard_git.own_codex_worktree(f'{posix(repos.a)}/../b/a.txt', cwd, home)
    assert not guard_git.own_codex_worktree(str(repos.main / 'a.txt'), cwd, home)  # never the main checkout
    assert not guard_git.own_codex_worktree(str(repos.main / 'a.txt'), str(repos.main), home)
    assert not guard_git.own_codex_worktree(str(repos.plain / 'f.txt'), str(repos.plain), home)
    assert not guard_git.own_codex_worktree(str(repos.a / 'a.txt'), cwd, str(tmp_path))  # not under this home
    link = tmp_path / 'own-link'
    make_link(link, repos.a)
    assert not guard_git.own_codex_worktree(str(link / 'a.txt'), str(link), home)
    assert not guard_git.own_codex_worktree(str(link / 'a.txt'), cwd, home)


def test_own_codex_worktree_home_repo(tmp_path):
    """A home that is itself a checkout opens nothing under .codex: its worktree there shares the home's git dir."""
    home = tmp_path / 'home'
    home.mkdir()
    _git('init', '-q', '-b', 'main', cwd=home, home=home)
    (home / 'x.txt').write_text('x\n', encoding='utf-8')
    _git('add', 'x.txt', cwd=home, home=home)
    _git('commit', '-q', '-m', 'one', '--', 'x.txt', cwd=home, home=home)
    tree = home / '.codex' / 'worktrees' / 'a'
    _git('worktree', 'add', '-q', '-b', 'chat-a', str(tree), cwd=home, home=home)
    plain = home / '.codex' / 'worktrees' / 'plain'
    plain.mkdir()
    assert not guard_git.own_codex_worktree(str(tree / 'x.txt'), str(tree), str(home))
    assert not guard_git.own_codex_worktree(str(plain / 'f.txt'), str(plain), str(home))
