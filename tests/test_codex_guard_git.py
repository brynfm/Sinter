"""harness/antigravity/guard_git.py (j637 T3a, W1, W2, lead rulings d348): rules.ts G2-G4 ported for Codex, C-PUSH,
the git worktree reader; shared with the Antigravity guard (j784): the mod parity cases judged through AG's judge too. Repos and worktrees under tmp only (real git init / worktree add); HOME, USERPROFILE = tmp home.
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


# the line parser T3 uses and AG's judge; guard.py loads the git half as its parts (j784): the copies it judges with
guard = _load('codex_guard_git_ag_parser', ROOT / 'harness' / 'antigravity' / 'guard.py')
guard_git, refs = sys.modules['guard_git'], sys.modules['guard_git_refs']

RULES_TEST = ROOT / 'mods' / 'guard' / 'tests' / 'rules.test.ts'
PARITY_DESCRIBES = ('G2 sweeping add', 'G3 commit without paths', 'G4 destroying others work',
                    'more git forms that sweep or discard', 'G4 shared branch')
RULES_TS_CASE_FLOOR = 271  # cases parsed from rules.test.ts at build (j637 T3a, j761); fewer = its format changed
G4SWITCH_TEST = ROOT / 'mods' / 'guard' / 'tests' / 'g4switch.test.ts'
G4SWITCH_CASE_FLOOR = 54  # j296 D3 cases parsed from g4switch.test.ts at build (j761)
RULES_TS = ROOT / 'mods' / 'guard' / 'hooks' / 'rules.ts'
REFS_TS = ROOT / 'mods' / 'guard' / 'hooks' / 'refs.ts'
# rules.test.ts `Where` names (and g4switch extras) -> the tree the Python side builds: main = a main checkout whose
# HEAD cannot be read; shared/detached = HEAD on main / a commit; worktree = a linked worktree of a main checkout on
# main (the chat's own); off = a scratch repo below the temp folder (the mod's "no /sessions tree": rules off).
PLACES = {'{}': 'main', "{ shell: 'powershell' }": 'main', '{ kinds }': 'main', 'SHARED': 'shared',
          'WORKTREE': 'worktree', 'UNREAD': 'main', 'DETACHED': 'detached', 'OFF': 'off'}
G4SWITCH_PLACES = {'': 'shared', 'MAIN': 'shared', 'MAIN, false': 'worktree', 'unknown': 'main',
                   'detached': 'detached', '{}': 'off'}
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


def ag_line(text, windows, cwd, home=None):
    """The Antigravity guard's whole judge (AG profile, every pass) on one payload whose Cwd is cwd (j784)."""
    payload = {'toolCall': {'name': 'run_command', 'args': {'command': text, 'Cwd': str(cwd)}}}
    return guard.judge(payload, home or posix(AG_HOME), 'win32' if windows else 'linux', guard.AG)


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
            if texts is None or opts not in PLACES:
                skipped += len(STRING.findall(args[0])) or 1
                continue
            why = _string_value(args[2], source) if len(args) > 2 else None
            calls.append((rule, texts, opts, kinds if opts == '{ kinds }' else None, why))
    return calls, skipped


def _string_value(arg, source):
    """A string literal, or the name of a `const NAME = '...'` in source, as its text."""
    if STRING.fullmatch(arg):
        return _unquote(arg)
    return _unquote(re.search(rf'^const {arg} = ({STRING.pattern})$', source, re.MULTILINE).group(1))


def g4switch_calls():
    """[(rule 'G4' or None, [texts], place)] from g4switch.test.ts's refused/allowed calls (a named list resolved);
    skipped count (the owner's typed commands: D1, not ported to Codex)."""
    source = G4SWITCH_TEST.read_text(encoding='utf-8')
    calls, skipped = [], 0
    for found in re.finditer(r'\b(refused|allowed)\(', source):
        args = _top_level_args(_call_text(source, found.end() - 1))
        texts = _string_list(args[0])
        if texts is None and re.fullmatch(r'\w+', args[0]):
            named = re.search(rf'const {args[0]} = \[', source[:found.start()])
            texts = _string_list(f'[{_call_text(source, named.end() - 1)}]') if named else None
        extra = args[1:3] if len(args) > 2 and args[2] == 'false' else args[1:2]
        place = G4SWITCH_PLACES.get(re.sub(r'\s+', ' ', ', '.join(extra)))
        if texts is None or place is None:
            skipped += 1
            continue
        why = _string_value(args[3], source) if len(args) > 3 else None
        calls.append(('G4' if found.group(1) == 'refused' else None, texts, place, why))
    return calls, skipped


def _agree(folder):
    """The /sessions agreement: the mod's shared-tree test, which AG follows (Codex ignores it)."""
    (folder / '.claude' / 'rules').mkdir(parents=True)
    (folder / '.claude' / 'rules' / 'sessions.md').write_text('agreement', encoding='utf-8')


def _place(base, place):
    """The project folder for a parity case: Dev/Acme below base, as PLACES says; set up for /sessions but 'off'."""
    dev = base / 'Dev'
    project = dev / 'Acme'
    if place == 'worktree':
        common = dev / 'Main' / '.git'
        entry = common / 'worktrees' / 'acme'
        entry.mkdir(parents=True)
        (common / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
        (entry / 'HEAD').write_text('ref: refs/heads/agent\n', encoding='utf-8')
        (entry / 'commondir').write_text('../..\n', encoding='utf-8')
        (entry / 'gitdir').write_text(f'{posix(project / ".git")}\n', encoding='utf-8')
        project.mkdir(parents=True)
        (project / '.git').write_text(f'gitdir: {posix(entry)}\n', encoding='utf-8')
        _agree(dev / 'Main')
        return dev, project
    (project / '.git').mkdir(parents=True)  # a main checkout standing in for the tests' C:/Dev/Acme
    head = {'shared': 'ref: refs/heads/main', 'off': 'ref: refs/heads/main', 'detached': 'a' * 40}.get(place)
    if head:
        (project / '.git' / 'HEAD').write_text(head + '\n', encoding='utf-8')
    if place != 'off':
        _agree(project)
    return dev, project


def _wrong(rule, text, windows, dev, project, why=None, judge=judge_line):
    """Codex (or judge: AG's) differs from the mod's verdict; with why (j761 F8), its text must end as rules.ts
    g4Plumbing's, less the owner line: the reason right after the command, then the agreement line."""
    line = text.replace('/c/Dev', posix(dev)).replace('C:/Dev', posix(dev))
    said = judge(line, windows, posix(project))
    if rule is None:
        return said is not None
    told = (said or '').startswith(f'guard {rule}:')
    return not told or why is not None and not said.endswith(f'` {why}. {refs.OWNER_SWITCH_LINE}')


ENTRIES = {'codex': judge_line, 'ag': ag_line}  # j784: one implementation, judged from both guards
AG_HOME = ROOT / 'tests' / 'no-such-home'  # AG's judge wants a home; never read: no case names ~ or a home path


@pytest.mark.parametrize('entry', ENTRIES)
def test_parity_with_g4switch_ts(tmp_path, temp_elsewhere, entry):
    """j296 D3 (j761 port): update-ref, symbolic-ref, read-tree as the mod judges them, per shared HEAD and tree."""
    calls, skipped = g4switch_calls()
    count = sum(len(texts) for _, texts, _, _ in calls)
    assert count >= G4SWITCH_CASE_FLOOR, f'parsed {count} cases (skipped {skipped}): g4switch.test.ts format changed?'
    assert all(why for rule, _, _, why in calls if rule), 'every refused call names its reason'
    wrong = []
    for number, (rule, texts, place, why) in enumerate(calls):
        dev, project = _place((temp_elsewhere if place == 'off' else tmp_path) / f'{entry}-switch{number}', place)
        wrong += [(rule, text, place) for text in texts
                  if _wrong(rule, text, False, dev, project, why, ENTRIES[entry])]
    assert wrong == []


@pytest.mark.parametrize('entry', ENTRIES)
def test_parity_with_rules_ts(tmp_path, temp_elsewhere, entry):
    calls, skipped = parity_calls()
    count = sum(len(texts) for _, texts, _, _, _ in calls)
    assert count >= RULES_TS_CASE_FLOOR, f'parsed {count} cases (skipped {skipped}): rules.test.ts format changed?'
    assert all(why for rule, _, opts, _, why in calls if rule and opts in ('SHARED', 'WORKTREE', 'UNREAD', 'DETACHED'))
    wrong = []
    for number, (rule, texts, opts, kinds, why) in enumerate(calls):
        place = PLACES[opts]
        dev, project = _place((temp_elsewhere if place == 'off' else tmp_path) / f'{entry}-case{number}', place)
        for path, kind in (kinds or {}).items():
            assert path.startswith('C:/Dev/Acme/'), path
            target = project / path[len('C:/Dev/Acme/'):]
            if kind == 'dir':
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('', encoding='utf-8')
        windows = opts == "{ shell: 'powershell' }"
        wrong += [(rule, text, opts) for text in texts
                  if _wrong(rule, text, windows, dev, project, why, ENTRIES[entry])]
    assert wrong == []


def _ts_concat(source, name):
    """A TS constant written as '...' and `...` pieces joined by +, as one string (templates left as written)."""
    at = source.index(f'const {name} =') + len(f'const {name} =')
    parts = []
    while True:
        while source[at] in ' \r\n+':
            at += 1
        if source[at] == "'":
            quoted = STRING.match(source, at)
            parts.append(_unquote(quoted.group()))
            at = quoted.end()
        elif source[at] == '`':
            end = source.index('`', at + 1)
            parts.append(source[at + 1:end])
            at = end + 1
        else:
            return ''.join(parts)


def test_ref_texts_verbatim():
    """j296 D2/D3, j761: the route, the agreement line and every reason as the mod words them; no D1 owner line."""
    rules_ts = RULES_TS.read_text(encoding='utf-8')
    line = re.search(r"export const OWNER_SWITCH_LINE = ('.*')", rules_ts).group(1)
    assert refs.OWNER_SWITCH_LINE == _unquote(line)
    route = _ts_concat(rules_ts, 'SWITCH_ROUTE').replace('${OWNER_SWITCH_LINE}', refs.OWNER_SWITCH_LINE)
    assert refs.SWITCH_ROUTE == route
    # F8: g4Plumbing's whole format, less the owner line Codex has no use for (D1)
    assert '`${g4Head(sub, args)} ${why}. ${OWNER_SWITCH_LINE} ${OWNER_TYPES}`' in rules_ts
    assert "`guard G4: \\`git ${[sub, ...args].join(' ').slice(0, 60)}\\``" in rules_ts
    assert refs.g4_plumbing('x', ['y'], 'W') == f'guard G4: `git x y` W. {refs.OWNER_SWITCH_LINE}'
    head = 'refs/heads/main'
    reasons = [refs.ref_rule('update-ref', ['--stdin'], head), refs.ref_rule('update-ref', ['-d', 'main'], head),
               refs.ref_rule('update-ref', ['main', 'abc'], head), refs.ref_rule('symbolic-ref', ['-d', 'HEAD'], head),
               refs.ref_rule('symbolic-ref', ['HEAD', 'x'], head), refs.ref_rule('branch', ['-m', 'main', 'x'], head),
               refs.read_tree_rule(['-u', 'x'], False), refs.read_tree_rule(['x'], False)]
    refs_ts = REFS_TS.read_text(encoding='utf-8')
    literals = re.findall(r"(?:return |const RENAMES = |\? )('(?:[^'\\\n]|\\.)*')", refs_ts)
    assert len(literals) >= 8
    for literal in literals:
        assert any(_unquote(literal) in reason for reason in reasons), literal


def test_switch_names_the_coordinated_route(tmp_path):
    """j296 D2: checkout or switch of a branch names the route; a file restore does not. Codex has no typed lift."""
    (tmp_path / '.git').mkdir()
    for text in ('git checkout main', 'git checkout --orphan main', 'git switch main', 'git switch -c x'):
        for windows in (False, True):
            said = judge_line(text, windows, posix(tmp_path))
            assert said.startswith('guard G4:') and said.endswith(refs.SWITCH_ROUTE), (text, said)
            assert 'terminal CLI' not in said
    assert 'update-ref' not in judge_line('git checkout -- a.ts', False, posix(tmp_path))


def test_parity_texts_verbatim(tmp_path):
    (tmp_path / '.git').mkdir()
    g4 = judge_line('git checkout HEAD -- a', False, posix(tmp_path))
    assert g4.startswith('guard G4: `git checkout HEAD -- a` can overwrite or discard')
    for words in ('.claude/rules/sessions.md', 'this repository or a folder above it', 'touch', 'git diff -- <path>'):
        assert words in g4
    assert 'git merge --ff-only --no-overwrite-ignore <branch>' in judge_line('git merge x', False, posix(tmp_path))
    assert 'wildcard' in judge_line("git commit -m x -- 'src/*'", False, posix(tmp_path))
    assert judge_line('git add -A', False, posix(tmp_path)).startswith(
        'guard G2: `git add -A` stages every change in the shared working tree')
    assert judge_line('git commit -m x', False, posix(tmp_path)).startswith('guard G3: this `git commit` names no paths')


# ---- the shared tree: main checkout

SHARED_DENIED = [
    ('G2', 'git add -A'), ('G2', 'git add .'), ('G3', 'git commit --amend -m x'), ('G3', 'git commit -am x'),
    ('G3', 'git commit -m x'), ('G4', 'git stash'), ('G4', 'git reset --hard'), ('G4', 'git checkout -- f'),
    ('G4', 'git switch main'), ('G4', 'git rebase main'), ('G4', 'git pull'), ('G4', 'git clean -fdx'),
    ('G4', 'git merge --abort'), ('G4', 'git merge --ff-only x'), ('G4', 'git.exe stash'), ('G4', 'git -c alias.s=stash s'),
]
SHARED_ALLOWED = ['git stash push -- a b', 'git stash list', 'git clean -n', 'git merge --ff-only --no-overwrite-ignore x',
                  'git restore --staged a', 'git commit -m x -- a.txt', 'git status']


def test_shared_tree_cases(repos):
    for rule, text in SHARED_DENIED:
        for line, windows in ((text, False), (text, True), (stop_parsing(text), True)):
            said = judge_line(line, windows, repos.main) or ''
            assert said.startswith(f'guard {rule}:'), (line, windows, said)
    for text in SHARED_ALLOWED:
        for line, windows in ((text, False), (text, True), (stop_parsing(text), True)):
            assert judge_line(line, windows, repos.main) is None, (line, windows)


@pytest.mark.parametrize('security', [True, False])  # False: Antigravity's rules
def test_a_cd_to_a_folder_that_is_not_there_is_judged_where_the_shell_stays(repos, tmp_path, temp_elsewhere, security):
    (repos.main / '.claude' / 'rules').mkdir(parents=True, exist_ok=True)
    (repos.main / '.claude' / 'rules' / 'sessions.md').write_text('x')
    gone = posix(temp_elsewhere / 'gone')
    before = [['cd', gone]]

    def said(*earlier, argv=('git', 'checkout', '-b', 'gone', 'start'), cwd=repos.main):
        return guard_git.git_rule(list(argv), False, posix(cwd), earlier, posix(tmp_path / 'home'), security=security)
    a_file = temp_elsewhere / 'a.txt'
    a_file.write_text('x')
    slips = [before, [*before, ['git', 'status', '--short'], ['head']], [['rm', '-rf', gone], *before], [['cat', f'{gone}/x'], *before], [['git', 'worktree', 'remove', gone], *before],
             [['python', 'x.py', 'agone-2'], *before], [['cd', posix(a_file)]], [['tar', 'czf', 'b.tgz', 'src'], *before],
             [['set', '-e'], *before]]
    for earlier in slips:
        assert said(*earlier).startswith('guard G4:') and 'is not there' in said(*earlier), earlier
    assert said(*before, argv=['git', '-C', 'src', 'add', '-A']).startswith('guard G2:')
    for maker in (['mkdir', gone], ['git', 'clone', 'https://example.invalid/gone.git'], ['tar', 'xzf', 'p.tgz']):
        assert said(maker, *before) is None, maker
    assert said(['cd', posix(temp_elsewhere)], *before) is None  # it stays where no repository is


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
