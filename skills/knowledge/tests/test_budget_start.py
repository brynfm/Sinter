"""budget --start-line (j550 T5, spec C3): the session-start line from live R2 items and the tree's cache entry, its
`--json` key, the deadline fallback, the read set and no subprocess. Limits, item counts and line length are passed as
parameters; projects are real `git init` folders in tmp with a commit (the cache needs a HEAD)."""
import builtins
import io
import json
import os
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import knowledge
import knowledge_budget as budget
import knowledge_budget_cache as cache
import knowledge_budget_files
import knowledge_budget_fix as fix
import knowledge_budget_imports
import knowledge_budget_place as place
import knowledge_budget_start as start
from knowledge_budget import Item, Verdict

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
DAY = NOW.date().isoformat()
TEXT = 'word ' * 70  # 350 characters = 100 tokens
OVER_REAL = TEXT * (budget.RULE_FILE_TOKENS // 100 + 2)  # a rule file over the real limit (CLI tests)
LOOSE = dict(rule=10**6, read=10**6, always=10**6, index=10**6)
TIMEOUT = 60.0


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    """No real global or system git config in any test git call."""
    config = tmp_path_factory.mktemp('git-config') / 'gitconfig'
    config.write_bytes(b'')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')


def git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'core.hooksPath=', '-c', 'core.fsmonitor=false', '-c', 'user.name=Test',
                    '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false', *args],
                   cwd=cwd, check=True, capture_output=True, timeout=TIMEOUT)


def put(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def rule(root: Path, relative: str, paths=None, body=TEXT) -> Path:
    head = '---\npaths:\n' + ''.join(f'  - "{pattern}"\n' for pattern in paths) + '---\n' if paths else ''
    return put(root, relative, head + body)


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A marked git work tree with one commit (CLAUDE.md, a marker), the cwd; home is its parent's sibling."""
    root = tmp_path / 'proj'
    root.mkdir()
    git(root, 'init', '-q', '-b', 'main')
    put(root, '.sinter', '')
    put(root, 'CLAUDE.md', '# Project\n')
    git(root, 'add', '-A')
    git(root, 'commit', '-q', '-m', 'first')
    monkeypatch.chdir(root)
    return root


def limits(**overrides):
    return budget.limits(**{**LOOSE, **overrides})


def line_of(root: Path, cwd: Path | None = None, deadline=None, clock=time.monotonic, **options) -> tuple[str, str]:
    options.setdefault('limit', limits())
    return start.start_line(cwd or root, root.parent / 'home', deadline, os.environ, clock, NOW, **options)


def read_item(subject: str, size: int, rule_files: tuple[str, ...], limit: int = 100, root: str = '.') -> Item:
    return Item('read', subject, size, limit, 'READ_TOKENS', rule_files, '', root)


def cache_items(root: Path, *items: Item, written: datetime = NOW) -> None:
    """The tree's cache entry holding `items` (their rule files made, so none is dropped as deleted)."""
    for item in items:
        for path in item.rule_files:
            if not (root / path).exists():
                put(root, path, 'x\n')
    cache.write_entry(root, Verdict(tuple(items), True, (), (), ()), written, os.environ,
                      location=place.locate(root))


def just_now() -> datetime:
    """A write time the command (which reads the real clock) finds fresh."""
    return datetime.now(timezone.utc) - timedelta(minutes=1)


def price(root: Path, limit) -> None:
    """What `budget` does on the tree: price everything at the HEAD read first, write the cache entry."""
    location = place.locate(root)
    verdict = fix.gate_verdict(root, limit=limit)
    assert verdict.reads_complete and not verdict.unpriced
    cache.write_entry(root, verdict, NOW, os.environ, location=location)


def cli(capsys, *args: str) -> tuple[str, str, int]:
    code = knowledge.main(['budget', *args])
    captured = capsys.readouterr()
    return captured.out, captured.err, code


FOLLOWS = {os: ('stat', 'open', 'scandir', 'listdir'), os.path: ('realpath', 'isfile', 'isdir', 'exists'),
           Path: ('is_file', 'is_dir', 'exists', 'open', 'read_text')}


def linked_to_another_host(monkeypatch, *links: Path) -> list[str]:
    """`links` read as links to a share of another host (made up at `readlink`: making one needs a right Windows may not
    give); returns the list that names each later call reaching one."""
    asked, where = [], [os.path.normcase(str(link)) for link in links]

    def plain(path) -> str:
        return os.path.normcase(os.path.abspath(str(path).removeprefix(chr(92) * 2 + '?' + chr(92))))

    def text_of(path, **_how):
        if plain(path) in where:
            return '//host.invalid/share/x'
        raise OSError(str(path))

    def watched(real, below_only=False):
        def call(path='.', *args, **kwargs):
            if not isinstance(path, int) and any(
                    (plain(path) + ('' if below_only else os.sep)).startswith(link + os.sep) for link in where):
                asked.append(f'{real.__name__} {path}')
            return real(path, *args, **kwargs)
        return call
    monkeypatch.setattr(os, 'readlink', text_of)
    for owner, names in FOLLOWS.items():
        for name in names:
            monkeypatch.setattr(owner, name, watched(getattr(owner, name)))
    for owner, name in ((os, 'lstat'), (os.path, 'lexists')):  # these look at the link, not behind it
        monkeypatch.setattr(owner, name, watched(getattr(owner, name), below_only=True))
    return asked


# --- the line ----------------------------------------------------------------------------------------------------

def test_a_project_within_budget_prints_nothing(repo):
    rule(repo, '.claude/rules/a.md')
    cache_items(repo, read_item('src/a.py', 50, ('.claude/rules/a.md',)))
    assert line_of(repo) == ('', '')


def test_the_worst_items_are_ranked_by_size_over_limit_then_path(repo):
    rule(repo, '.claude/rules/b.md', ['b/**'], TEXT * 2)  # 200 / 50 = 4
    rule(repo, '.claude/rules/a.md', ['a/**'], TEXT * 2)  # 4, ties by path
    rule(repo, '.claude/rules/c.md', ['c/**'], TEXT * 3)  # 6
    rule(repo, '.claude/rules/d.md', ['d/**'])  # 2
    line, key = line_of(repo, limit=limits(rule=50), worst=2)
    assert 'over budget, 4 items; worst: .claude/rules/c.md ~300 tokens, one file (RULE_FILE_TOKENS 50); ' \
           '.claude/rules/a.md ~200 tokens, one file (RULE_FILE_TOKENS 50); ' + start.NOT_PRICED + '.' in line
    assert 'b.md' not in line and 'd.md' not in line and len(key) == 64


def test_read_groups_past_the_named_ones_are_counted_and_every_kind_is_worded(repo):
    rule(repo, '.claude/rules/big.md', body=TEXT * 4)  # always: CLAUDE.md + 400 tokens
    cache_items(repo, read_item('src/a.py', 900, ('.claude/rules/x.md', '.claude/rules/y.md')),
                read_item('src/b.py', 800, ('.claude/rules/y.md', '.claude/rules/x.md')),  # same group as a.py
                read_item('lib/c.py', 700, ('.claude/rules/z.md',)), read_item('lib/d.py', 600, ('.claude/rules/w.md',)),
                Item('guide', 'AGENTS.md', 2000, 100, 'ALWAYS_TOKENS', (), '', '.'))
    line, _ = line_of(repo, limit=limits(read=100, always=100), worst=3)
    assert 'over budget, 5 items; worst: AGENTS.md guide ~2,000 tokens (ALWAYS_TOKENS 100); reading src/a.py loads 2 ' \
           'rule files ~900 (READ_TOKENS 100); reading lib/c.py loads 1 rule files ~700 (READ_TOKENS 100); ' \
           f'+1 more reads over; cached parts as of {DAY}.' in line
    assert 'src/b.py' not in line


def test_always_and_index_items_are_priced_live(repo):
    rule(repo, '.claude/rules/big.md', body=TEXT * 4)
    rule(repo, '.claude/rules/area.md', ['src/**'])
    put(repo, 'CLAUDE.md', '# Project\n' + '- .claude/rules/area.md\n' * 3)
    line, _ = line_of(repo, limit=limits(always=100, index=2))
    assert 'project always-loaded ~4' in line and '(ALWAYS_TOKENS 100)' in line
    assert 'CLAUDE.md index 3 lines (CLAUDE_INDEX_LINES 2)' in line


@pytest.mark.parametrize('claude', ['@AGENTS.md\n', None])
def test_the_index_of_an_agents_md_that_is_the_guide_is_named_after_it(repo, monkeypatch, claude):
    monkeypatch.setattr(budget, '_no_memory_above', lambda root: True)  # whatever lies above the temp folder
    rule(repo, '.claude/rules/area.md', ['src/**'])
    put(repo, 'AGENTS.md', '# Project\n' + '- .claude/rules/area.md\n' * 3)
    if claude is None:
        (repo / 'CLAUDE.md').unlink()
    else:
        put(repo, 'CLAUDE.md', claude)
    line, _ = line_of(repo, limit=limits(index=2))
    assert 'AGENTS.md index 3 lines (CLAUDE_INDEX_LINES 2)' in line


def test_a_nested_agents_md_is_a_start_folder_only_under_the_fallback(repo, monkeypatch):
    monkeypatch.setattr(budget, '_no_memory_above', lambda root: True)
    put(repo, 'sub/AGENTS.md', TEXT)
    beside = fix.gate_verdict(repo, limit=limits())
    assert {item.root for item in beside.items} == {'.'}  # the root CLAUDE.md keeps Claude Code from reading it
    assert [item.subject for item in beside.items if item.kind == 'guide'] == ['sub/AGENTS.md']
    (repo / 'CLAUDE.md').unlink()
    alone = fix.gate_verdict(repo, limit=limits())
    assert [item.size for item in alone.items if item.kind == 'always' and item.root == 'sub'] == [budget.tokens(TEXT)]
    assert not [item for item in alone.items if item.kind == 'guide']
    put(repo, 'sub/deep/AGENTS.md', TEXT)
    put(repo, 'sub/CLAUDE.md', TEXT)
    between = fix.gate_verdict(repo, limit=limits())
    assert {item.root for item in between.items} == {'.', 'sub'}  # sub's CLAUDE.md keeps sub/deep/AGENTS.md out too


def test_an_agents_md_its_claude_md_only_links_is_priced_once(repo):
    for folder in ('', 'sub/'):
        put(repo, folder + 'CLAUDE.md', '@AGENTS.md\n')
        put(repo, folder + 'AGENTS.md', TEXT)
    found = fix.gate_verdict(repo, limit=limits())
    always = next(item for item in found.items if item.kind == 'always' and item.root == '.')
    assert [part.split('\t')[0] for part in always.detail.splitlines()] == ['CLAUDE.md', 'AGENTS.md']
    assert not [item for item in found.items if item.kind == 'guide']


def test_the_line_fits_its_length_by_cutting_paths_from_the_left(repo):
    deep = '.claude/rules/' + '/'.join(['folder-with-a-long-name'] * 6) + '/rule.md'
    rule(repo, deep, ['x/**'], TEXT * 3)
    rule(repo, '.claude/rules/short.md', ['y/**'], TEXT * 2)
    whole, _ = line_of(repo, limit=limits(rule=50), chars=10**4)
    chars = len(whole) - 60
    line, _ = line_of(repo, limit=limits(rule=50), chars=chars)
    assert len(line) <= chars and deep not in line and start.CUT in line and deep[-start.PATH_TAIL_MIN:] in line
    assert '.claude/rules/short.md' in line
    assert line_of(repo, limit=limits(rule=50), chars=50) == ('', '')  # the fixed text alone is longer


def test_the_line_names_the_running_knowledge_py_in_forward_slashes(repo, capsys):
    rule(repo, '.claude/rules/a.md', body=OVER_REAL)
    out, err, code = cli(capsys, '--start-line')
    name = os.path.abspath(knowledge.__file__).replace('\\', '/')
    assert code == 0 and err == '' and f'Fix: python "{name}" budget (knowledge skill, check mode).' in out
    assert out.count('\n') == 1


def test_cached_reads_say_as_of_and_no_entry_says_not_priced(repo):
    rule(repo, '.claude/rules/a.md', ['src/**'], TEXT * 2)
    assert line_of(repo, limit=limits(rule=50))[0].endswith(
        f'; {start.NOT_PRICED}. Fix: python "{start.KNOWLEDGE.as_posix()}" budget (knowledge skill, check mode). '
        'Fixing is a job of its own, not this task; mention it to the user once.')
    cache_items(repo, read_item('src/a.py', 10, ('.claude/rules/a.md',)), written=NOW - timedelta(days=1))
    line, _ = line_of(repo, limit=limits(rule=50))
    assert f'; cached parts as of {(NOW - timedelta(days=1)).date().isoformat()}.' in line and start.NOT_PRICED not in line


def test_cached_root_items_give_way_to_live_ones(repo):
    rule(repo, '.claude/rules/a.md', body=TEXT)
    cache_items(repo, Item('rule-file', '.claude/rules/a.md', 9000, 50, 'RULE_FILE_TOKENS', ('.claude/rules/a.md',),
                           '', '.'))
    line, _ = line_of(repo, limit=limits(rule=50))
    assert '~100 tokens' in line and '9,000' not in line and 'over budget, 1 items' in line


def test_control_characters_in_a_live_path_never_reach_the_line(repo):
    rule(repo, '.claude/rules/a\u202eb.md', body=TEXT)
    line, _ = line_of(repo, limit=limits(rule=50))
    assert line and not place.has_control(line) and '.claude/rules/a?b.md' in line


# --- where it runs -----------------------------------------------------------------------------------------------

def test_a_cwd_below_the_marked_top_finds_it(repo, capsys):
    rule(repo, '.claude/rules/a.md', body=OVER_REAL)
    below = repo / 'src' / 'deep'
    below.mkdir(parents=True)
    out, _, code = cli(capsys, '--start-line', '--cwd', str(below))
    assert code == 0 and '.claude/rules/a.md' in out


def test_an_unmarked_top_or_one_past_walk_levels_prints_nothing(repo, monkeypatch):
    rule(repo, '.claude/rules/a.md', body=TEXT * 2)
    below = repo / 'a' / 'b' / 'c'
    below.mkdir(parents=True)
    assert line_of(repo, below, limit=limits(rule=50))[0]
    with monkeypatch.context() as patch:
        patch.setattr(place, 'WALK_LEVELS', 2)
        assert line_of(repo, below, limit=limits(rule=50)) == ('', '')
    (repo / '.sinter').unlink()
    assert line_of(repo, limit=limits(rule=50)) == ('', '')


@pytest.mark.parametrize('args', [['--bogus'], ['--deadline-seconds', 'soon'], ['--deadline-seconds', 'nan'],
                                  ['--cwd'], ['--help']], ids=['flag', 'not-a-number', 'nan', 'no-value', 'help'])
def test_a_bad_argument_prints_nothing_and_exits_0(repo, capsys, args):
    rule(repo, '.claude/rules/a.md', body=OVER_REAL)
    assert cli(capsys, '--start-line', *args) == ('', '', 0)


def test_json_prints_the_line_and_its_key(repo, capsys):
    rule(repo, '.claude/rules/a.md', body=OVER_REAL)
    out, _, code = cli(capsys, '--start-line', '--json', '--deadline-seconds', '30')
    record = json.loads(out)
    assert code == 0 and set(record) == {'line', 'key'} and record['line'].startswith('Sinter: ')
    assert len(record['key']) == 64
    (repo / '.sinter').unlink()
    assert cli(capsys, '--start-line', '--json') == ('{"line": "", "key": ""}\n', '', 0)


# --- deadline and failures ---------------------------------------------------------------------------------------

def late_clock():
    """0 at the first reading (the deadline is set from it), 100 at every later one."""
    readings = iter([0.0])
    return lambda: next(readings, 100.0)


def test_past_the_deadline_the_line_comes_from_the_cache_alone_or_is_empty(repo):
    rule(repo, '.claude/rules/a.md', body=TEXT * 2)
    assert line_of(repo, deadline=5, clock=late_clock(), limit=limits(rule=50, read=100)) == ('', '')
    cache_items(repo, read_item('src/a.py', 900, ('.claude/rules/x.md',)),
                Item('rule-file', '.claude/rules/a.md', 100, 50, 'RULE_FILE_TOKENS', ('.claude/rules/a.md',), '', '.'))
    line, key = line_of(repo, deadline=5, clock=late_clock(), limit=limits(rule=50, read=100))
    assert f'reading src/a.py loads 1 rule files ~900 (READ_TOKENS 100); .claude/rules/a.md ~100 tokens, one file ' \
           f'(RULE_FILE_TOKENS 50) (as of {DAY}).' in line and 'cached parts as of' not in line and key


def test_live_pricing_that_hangs_falls_back_to_the_cache_at_the_deadline(repo, monkeypatch):
    rule(repo, '.claude/rules/a.md', body=TEXT * 2)
    cache_items(repo, read_item('src/a.py', 900, ('.claude/rules/x.md',)))
    release = threading.Event()

    def hanging(*args, **kwargs):
        release.wait(TIMEOUT)
        raise RuntimeError('released: never prices, so no stray file opens reach a later test')

    monkeypatch.setattr(budget, 'items', hanging)
    began = time.monotonic()
    try:
        line, _ = line_of(repo, deadline=0.3, limit=limits(rule=50, read=100))
    finally:
        release.set()
        for worker in threading.enumerate():
            if worker.name == 'budget-start-line':
                worker.join(TIMEOUT)
    assert time.monotonic() - began < 10 and f'(as of {DAY})' in line and 'src/a.py' in line


def test_a_deadline_already_spent_prints_the_cached_line_from_the_command(repo, capsys):
    cache_items(repo, read_item('src/a.py', 10**6, ('.claude/rules/x.md',)), written=just_now())
    out, _, code = cli(capsys, '--start-line', '--deadline-seconds', '-1')
    assert code == 0 and 'reading src/a.py' in out and '(as of ' in out


def unreadable_scandir(monkeypatch, root):
    real = os.scandir

    def scandir(path='.'):
        if os.path.normcase(os.fspath(path)).endswith(os.path.normcase(os.path.join('.claude', 'rules'))):
            raise PermissionError(13, 'denied', os.fspath(path))
        return real(path)
    monkeypatch.setattr(os, 'scandir', scandir)


@pytest.mark.parametrize('damage', ['not-utf8', 'unreadable-folder'])
def test_a_project_whose_rules_cannot_be_read_prints_nothing_and_exits_0(repo, capsys, monkeypatch, damage):
    rule(repo, '.claude/rules/a.md', body=OVER_REAL)
    cache_items(repo, read_item('src/a.py', 10**6, ('.claude/rules/x.md',)), written=just_now())
    assert 'reading src/a.py' in cli(capsys, '--start-line')[0]  # the entry is usable: the damage alone empties it
    if damage == 'not-utf8':
        (repo / '.claude' / 'rules' / 'b.md').write_bytes(b'\xff\xfe bad')
    else:
        unreadable_scandir(monkeypatch, repo)
    assert cli(capsys, '--start-line', '--json') == ('{"line": "", "key": ""}\n', '', 0)
    assert cli(capsys, '--start-line') == ('', '', 0)


# --- what it touches ---------------------------------------------------------------------------------------------

def test_the_start_line_runs_no_subprocess(repo, monkeypatch):
    rule(repo, '.claude/rules/a.md', ['src/**'], TEXT * 2)
    put(repo, 'src/a.py', 'x\n')
    price(repo, limits(rule=50, read=100))
    calls: list[tuple] = []

    def record(*args, **kwargs):
        calls.append(args)
        raise OSError('no subprocess at session start')
    for name in ('Popen', 'run', 'call', 'check_call', 'check_output'):
        monkeypatch.setattr(subprocess, name, record)
    monkeypatch.setattr(os, 'system', record)
    line, _ = line_of(repo, deadline=30, limit=limits(rule=50, read=100))
    assert 'reading src/a.py' in line and calls == []


def test_every_file_opened_is_in_the_start_child_read_set(repo, monkeypatch):
    put(repo, 'CLAUDE.md', '# Project\n@docs/extra.md\n')
    put(repo, 'docs/extra.md', 'imported\n')
    put(repo, 'CLAUDE.local.md', 'local\n')
    put(repo, '.claude/CLAUDE.md', 'claude folder\n')
    rule(repo, '.claude/rules/a.md', ['src/**'], TEXT * 2)
    rule(repo, '.claude/rules/sub/b.md', body=TEXT)
    put(repo, 'src/a.py', 'x\n')
    put(repo, 'notes.txt', 'never read\n')
    git(repo, 'pack-refs', '--all')  # HEAD's ref from packed-refs
    price(repo, limits(rule=50, read=100))
    entry = cache.entry_path(repo, os.environ)
    assert entry is not None and entry.is_file()
    allowed = {repo / name for name in ('.claude/rules/a.md', '.claude/rules/sub/b.md', 'CLAUDE.md', 'CLAUDE.local.md',
                                        '.claude/CLAUDE.md', 'docs/extra.md', '.git/HEAD', '.git/commondir',
                                        '.git/refs/heads/main', '.git/packed-refs')} | {entry}
    allowed_keys = {os.path.normcase(os.path.realpath(path)) for path in allowed}
    opened: list[str] = []
    real_open, real_builtin_open, real_io_open = os.open, builtins.open, io.open

    def note(path) -> None:
        opened.append(os.path.normcase(os.path.realpath(os.fspath(path))))

    def os_open(path, *args, **kwargs):
        note(path)
        return real_open(path, *args, **kwargs)

    def any_open(file, *args, **kwargs):
        if isinstance(file, (str, bytes, os.PathLike)):
            note(file)
        return real_builtin_open(file, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'open', os_open)
        patch.setattr(builtins, 'open', any_open)
        patch.setattr(io, 'open', any_open)
        line, _ = line_of(repo, deadline=30, limit=limits(rule=50, read=100))
    assert 'reading src/a.py' in line and f'cached parts as of {DAY}' in line
    assert opened and set(opened) <= allowed_keys, sorted(set(opened) - allowed_keys)
    assert os.path.normcase(os.path.realpath(entry)) in opened


# --- the key -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('link', [
    '.claude', '.claude/rules', '.claude/rules/sub', '.claude/rules/far.md', '.sinter', 'CLAUDE.md', 'CLAUDE.local.md', 'docs',
    'AGENTS.md', '../CLAUDE.md', '.git', '.git/HEAD', '.git/refs/heads/main', '.git/packed-refs', '../near', '../far'])
def test_nothing_behind_a_link_to_another_host_is_asked(repo, monkeypatch, link):
    """Fault: a project from an archive gets the user's Windows login sent to a host of its choice at a chat's start."""
    rule(repo, '.claude/rules/a.md', body=TEXT * 4)
    rule(repo, '.claude/rules/sub/b.md')
    put(repo, 'CLAUDE.md', '# Project' + chr(10) + '@docs/guide.md' + chr(10))
    put(repo, 'docs/guide.md', TEXT)
    cache_items(repo, read_item('src/a.py', 900, ('.claude/rules/a.md', '.claude/rules/sub/b.md')))
    if link == '.git/packed-refs':
        git(repo, 'pack-refs', '--all')
    if link in ('AGENTS.md', '../CLAUDE.md'):
        (repo / 'CLAUDE.md').unlink()  # only a tree without one looks at these
    if link in ('../near', '../far'):
        (repo / '.git').rename(repo.parent / 'own')
        put(repo.parent, 'near/commondir', '../far')
        put(repo, '.git', 'gitdir: ../near')
    asked = linked_to_another_host(monkeypatch, Path(os.path.normpath(repo / link)))
    line, _ = line_of(repo, limit=limits(rule=50))
    assert asked == []
    assert ('.claude/rules/a.md ~400' in line) == (link not in ('.claude', '.claude/rules', '.sinter'))


def test_each_look_at_a_link_is_told_which_folder_the_chat_works_in(repo, monkeypatch):
    """Fault: a project on a share the user opened loses the line."""
    rule(repo, '.claude/rules/a.md', body=TEXT * 4)
    cache_items(repo, read_item('src/a.py', 900, ('.claude/rules/a.md',)))
    told = []
    for module in (budget, cache, place, knowledge_budget_files, knowledge_budget_imports):
        monkeypatch.setattr(module, 'leads_to_network', lambda path, opened=None: told.append(str(opened)))
    assert 'src/a.py' in line_of(repo, limit=limits(rule=50, read=100))[0]
    assert len(told) > 10 and all(Path(opened) == repo or repo in Path(opened).parents for opened in told)


def test_the_key_stays_on_a_line_more_and_a_new_file_under_a_wide_glob_and_changes_on_a_new_over_item(repo):
    limit = limits(rule=50, read=150)
    rule(repo, '.claude/rules/wide.md', ['src/**'], TEXT)
    rule(repo, '.claude/rules/also.md', ['src/**'], TEXT)  # every src read loads 200 > 150
    put(repo, 'src/a.py', 'x\n')
    price(repo, limit)
    first = line_of(repo, limit=limit)[1]
    assert first
    put(repo, '.claude/rules/wide.md', '---\npaths:\n  - "src/**"\n---\n' + TEXT + '\none line more\n')
    put(repo, 'src/new.py', 'x\n')
    price(repo, limit)
    assert line_of(repo, limit=limit)[1] == first
    rule(repo, '.claude/rules/docs.md', ['docs/**'], TEXT)
    assert line_of(repo, limit=limit)[1] != first


def test_the_key_is_the_same_for_a_partial_and_a_complete_run_finding_the_same_groups(repo):
    limit = limits(rule=50, read=150)
    rule(repo, '.claude/rules/wide.md', ['src/**'], TEXT)
    rule(repo, '.claude/rules/also.md', ['src/**'], TEXT)
    files = ['src/a.py', 'src/b.py', 'src/c.py']
    for file in files:
        put(repo, file, 'x\n')
    complete = budget.items(repo, budget.KINDS, files, limit=limit)
    readings = iter([0.0])
    partial = budget.items(repo, budget.KINDS, files, deadline=5, clock=lambda: next(readings, 10.0), limit=limit)
    reads = [[item for item in verdict.items if item.kind == 'read'] for verdict in (complete, partial)]
    assert complete.reads_complete and not partial.reads_complete and len(reads[1]) < len(reads[0])
    assert start.line_key(partial.items) == start.line_key(complete.items) != ''


def test_one_rule_file_set_read_under_two_roots_is_two_groups_in_the_count_and_the_key():
    under_root = read_item('src/a.py', 900, ('.claude/rules/x.md',))
    under_sub = read_item('sub/b.py', 900, ('.claude/rules/x.md',), root='sub')
    assert start.line_key([under_root, under_sub]) != start.line_key([under_root])
    assert start._collapse([under_root, under_sub])[1] == 2
