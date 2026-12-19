"""Tests for the budget cache (j550 T4): project key and tree HEAD by file reads, the cache entry per tree and HEAD, its
validation, and writes under concurrency.

Real git in tmp repos, reading no machine config (GIT_CONFIG_GLOBAL empty, GIT_CONFIG_NOSYSTEM). The cache lands under
the conftest's tmp CLAUDE_CONFIG_DIR. Limits are passed as parameters (max_days) or patched on the module for a
command-line run, as the gate tests do.
"""
import functools
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import knowledge
import knowledge_budget as budget
import knowledge_budget_cache as cache
import knowledge_budget_fix as fix
import knowledge_budget_place as place
from knowledge_budget import Item, Verdict
from knowledge_budget_place import Location

SKILLS = Path(__file__).resolve().parents[2]
SKILL = SKILLS / 'knowledge' / 'skill'
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
TIMEOUT = 60.0  # git and child processes: never the reason a test fails on a slow machine


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    """No real global or system git config (its hooks, signing, fsmonitor) in any test git call."""
    config = tmp_path_factory.mktemp('git-config') / 'gitconfig'
    config.write_bytes(b'')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')


def git(cwd: Path, *args: str) -> str:
    ran = subprocess.run(['git', '-c', 'core.hooksPath=', '-c', 'core.fsmonitor=false', '-c', 'user.name=Test',
                          '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false',
                          '-c', 'protocol.file.allow=always', *args],
                         cwd=cwd, check=True, capture_output=True, timeout=TIMEOUT)
    return ran.stdout.decode('utf-8').strip()


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, 'init', '-q', '-b', 'main')
    put(path / '.claude' / 'rules' / 'a.md', 'rule text, loaded in every session\n')
    put(path / 'CLAUDE.md', '# Project\n')
    git(path, 'add', '-A')
    git(path, 'commit', '-q', '-m', 'first')
    return path


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A git work tree with one commit, the cwd."""
    root = make_repo(tmp_path / 'proj')
    monkeypatch.chdir(root)
    return root


@functools.cache
def load_testing():
    """testing.py, for its git-based main_root (what project_key must equal)."""
    name = 'testing_for_budget_cache'
    spec = importlib.util.spec_from_file_location(name, SKILLS / 'testing' / 'skill' / 'testing.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look the module up by name while the class is made
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[name]
    return module


def expected_key(top: Path) -> str:
    return place.record_key(load_testing().main_root(top))


def run_budget(capsys) -> tuple[list[str], int]:
    code = knowledge.main(['budget'])
    return capsys.readouterr().out.splitlines(), code


def entry_file(top: Path) -> Path:
    path = cache.entry_path(top, os.environ)
    assert path is not None
    return path


def rewrite(top: Path, change) -> None:
    """The tree's entry file with its JSON record changed by `change(record)`."""
    path = entry_file(top)
    record = json.loads(path.read_bytes().decode('utf-8'))
    change(record)
    path.write_bytes(json.dumps(record).encode('utf-8'))


def items_of(*sizes: int) -> tuple[Item, ...]:
    return tuple(Item('rule-file', f'.claude/rules/r{index}.md', size, 10, 'RULE_FILE_TOKENS', (), '', '.')
                 for index, size in enumerate(sizes))


def write(top: Path, *sizes: int, complete: bool = True, unpriced: tuple[str, ...] = (),
          location: Location | None = None) -> None:
    """write_entry of items_of(sizes) at the tree's own locate() unless `location` is given."""
    cache.write_entry(top, Verdict(items_of(*sizes), complete, unpriced, (), ()), NOW, os.environ,
                      location=place.locate(top) if location is None else location)


def files_under(folder: Path) -> list[Path]:
    return [path for path in folder.rglob('*') if path.is_file()] if folder.exists() else []


# --- project key and tree HEAD --------------------------------------------------------------------------------------

def test_project_key_equals_testings_main_root_key_for_main_tree_linked_worktree_and_submodule(repo, tmp_path):
    linked = tmp_path / 'linked'
    git(repo, 'worktree', 'add', '-q', '-b', 'other', str(linked))
    sub_source = make_repo(tmp_path / 'sub-source')
    git(repo, 'submodule', 'add', '-q', sub_source.as_posix(), 'sub')
    submodule = repo / 'sub'
    assert (linked / '.git').is_file() and (submodule / '.git').is_file()
    for top in (repo, linked, submodule):
        assert place.project_key(top) == expected_key(top), top
    assert place.project_key(linked) == place.project_key(repo)  # one folder per repo
    assert place.project_key(submodule) != place.project_key(repo)


@pytest.mark.parametrize('text', ['nonsense\n', 'gitdir: \n', 'gitdir: a\ngitdir: b\n', 'gitdir: no/such/folder\n',
                                  'gitdir: \x01bad\n', 'gitdir: \u202ebad\n'])
def test_a_malformed_git_file_gives_no_key_no_head_and_no_cache(tmp_path, text):
    top = tmp_path / 'top'
    put(top / '.git', text)
    assert place.project_key(top) is None and place.tree_head(top) is None
    assert cache.entry_path(top, os.environ) is None
    assert place.locate(top) == Location(None, None)
    write(top, 1, location=Location(place.project_key(top), 'a' * 40))
    assert cache.read_entry(top, NOW, os.environ) is None
    assert not cache.cache_dir(os.environ).exists()


def test_tree_head_reads_loose_packed_detached_and_linked_worktree_refs(repo, tmp_path):
    assert place.tree_head(repo) == git(repo, 'rev-parse', 'HEAD')  # loose ref
    git(repo, 'pack-refs', '--all')
    assert not (repo / '.git' / 'refs' / 'heads' / 'main').exists()
    assert place.tree_head(repo) == git(repo, 'rev-parse', 'HEAD')  # packed ref
    linked = tmp_path / 'linked'
    git(repo, 'worktree', 'add', '-q', '-b', 'other', str(linked))
    put(linked / 'more.md', 'more\n')
    git(linked, 'add', '-A')
    git(linked, 'commit', '-q', '-m', 'second')
    assert place.tree_head(linked) == git(linked, 'rev-parse', 'HEAD') != place.tree_head(repo)  # ref in common dir
    git(repo, 'checkout', '-q', '--detach')
    assert (repo / '.git' / 'HEAD').read_text(encoding='utf-8').strip() == git(repo, 'rev-parse', 'HEAD')
    assert place.tree_head(repo) == git(repo, 'rev-parse', 'HEAD')  # detached


@pytest.mark.parametrize('head', ['garbage\n', 'ref: refs/heads/nothing\n', 'ref: refs/heads/../../config\n',
                                  'ref: HEAD\n', 'ref: refs/heads/.invalid\n', 'abc123\n'])
def test_an_unknown_head_form_is_none(repo, head):
    (repo / '.git' / 'HEAD').write_bytes(head.encode('utf-8'))
    assert place.tree_head(repo) is None


def test_find_top_walks_to_a_marked_git_top_and_stops_at_home(repo, tmp_path):
    deep = repo / 'src' / 'deep'
    deep.mkdir(parents=True)
    assert place.find_top(deep, tmp_path / 'home') is None  # no marker
    put(repo / place.PROJECT_MARKER, '')
    assert Path(os.path.realpath(place.find_top(deep, tmp_path / 'home'))) == Path(os.path.realpath(repo))
    assert place.find_top(deep, repo) is None  # home's own .git never counts
    linked = tmp_path / 'linked'
    git(repo, 'worktree', 'add', '-q', '-b', 'other', str(linked))
    put(linked / place.PROJECT_MARKER, '')
    assert Path(os.path.realpath(place.find_top(linked, tmp_path / 'home'))) == Path(os.path.realpath(linked))


# --- writing --------------------------------------------------------------------------------------------------------

def test_a_complete_budget_run_writes_the_entry_under_the_config_dir(repo, capsys, fake_config_dir):
    lines, code = run_budget(capsys)
    assert code == 0 and lines[-1] == 'budget: within'
    path = entry_file(repo)
    assert path.is_file() and fake_config_dir in path.parents
    assert path.parent.name == place.project_key(repo)
    entry = cache.read_entry(repo, datetime.now(timezone.utc), os.environ)
    assert entry is not None
    assert {(item.kind, item.subject) for item in entry.items} >= {('rule-file', '.claude/rules/a.md'),
                                                                   ('always', '.'), ('index', 'CLAUDE.md')}


def test_a_partial_run_an_unpriced_run_and_check_write_nothing(repo, capsys, monkeypatch):
    knowledge.main(['check'])  # its own exit (a missing INDEX.md) is not this test's
    capsys.readouterr()
    assert not cache.cache_dir(os.environ).exists()
    write(repo, 1, complete=False)
    write(repo, 1, unpriced=('cannot list files: x',))
    assert not cache.cache_dir(os.environ).exists()
    monkeypatch.setattr(fix, 'gate_verdict', lambda root: Verdict(items_of(1), False, (), (), ()))
    run_budget(capsys)
    assert not cache.cache_dir(os.environ).exists()


def test_an_unborn_head_writes_nothing(tmp_path, monkeypatch, capsys):
    top = tmp_path / 'unborn'
    top.mkdir()
    git(top, 'init', '-q', '-b', 'main')
    monkeypatch.chdir(top)
    run_budget(capsys)
    assert place.tree_head(top) is None and not cache.cache_dir(os.environ).exists()


def test_a_failed_replace_leaves_output_and_exit_unchanged_and_no_temp_file(repo, capsys, monkeypatch):
    monkeypatch.setattr(budget, 'RULE_FILE_TOKENS', 5)

    def refuse(source, target):
        raise PermissionError(13, 'held by a reader', str(target))
    with monkeypatch.context() as patch:
        patch.setattr(cache.os, 'replace', refuse)
        failed = run_budget(capsys)
    assert [path for path in cache.cache_dir(os.environ).rglob('*') if path.is_file()] == []
    written = run_budget(capsys)
    assert failed == written and failed[1] == 1
    assert [path.name for path in entry_file(repo).parent.iterdir()] == [entry_file(repo).name]


def test_two_trees_of_one_repo_keep_one_entry_each(repo, tmp_path, capsys, monkeypatch):
    run_budget(capsys)
    linked = tmp_path / 'linked'
    git(repo, 'worktree', 'add', '-q', '-b', 'other', str(linked))
    monkeypatch.chdir(linked)
    run_budget(capsys)
    assert entry_file(repo).parent == entry_file(linked).parent and entry_file(repo) != entry_file(linked)
    assert sorted(path.name for path in entry_file(repo).parent.iterdir()) == sorted(
        [entry_file(repo).name, entry_file(linked).name])
    assert cache.read_entry(repo, datetime.now(timezone.utc), os.environ) is not None
    assert cache.read_entry(linked, datetime.now(timezone.utc), os.environ) is not None


# --- reading --------------------------------------------------------------------------------------------------------

def test_another_trees_entry_another_head_or_too_old_is_not_used(repo, tmp_path):
    write(repo, 4, 5)
    assert cache.read_entry(repo, NOW + timedelta(days=1), os.environ, max_days=2,
                            limit=budget.limits(rule=10)).items == items_of(4, 5)
    assert cache.read_entry(repo, NOW + timedelta(days=2), os.environ, max_days=2) is None  # too old
    assert cache.read_entry(repo, NOW - timedelta(seconds=1), os.environ, max_days=2) is None  # from the future
    linked = tmp_path / 'linked'
    git(repo, 'worktree', 'add', '-q', '--detach', str(linked))
    entry_file(linked).write_bytes(entry_file(repo).read_bytes())  # same HEAD, other tree
    assert cache.read_entry(linked, NOW, os.environ) is None
    put(repo / 'more.md', 'more\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'second')
    assert cache.read_entry(repo, NOW, os.environ) is None  # other HEAD


def test_the_head_read_before_pricing_is_the_one_written(repo):
    write(repo, 1, location=Location(place.project_key(repo), 'b' * 40))
    assert json.loads(entry_file(repo).read_bytes())['head'] == 'b' * 40
    assert cache.read_entry(repo, NOW, os.environ) is None  # HEAD moved on since


def test_an_item_naming_a_deleted_rule_file_is_dropped(repo, capsys):
    run_budget(capsys)
    (repo / '.claude' / 'rules' / 'a.md').unlink()
    entry = cache.read_entry(repo, datetime.now(timezone.utc), os.environ)
    assert entry is not None
    assert not any('.claude/rules/a.md' in item.rule_files for item in entry.items)
    assert ('index', 'CLAUDE.md') in {(item.kind, item.subject) for item in entry.items}


def set_first_item(field, value):
    def change(record):
        record['items'][0][field] = value
    return change


@pytest.mark.parametrize('change', [
    set_first_item('subject', 'a\x01b.md'), set_first_item('subject', 'a\x7fb.md'),
    set_first_item('subject', 'a\x85b.md'), set_first_item('subject', 'a\u2028b.md'),
    set_first_item('subject', 'a\u2029b.md'), set_first_item('subject', 'a\u200eb.md'),
    set_first_item('rule_files', ['a\u202eb.md']), set_first_item('root', 'a\u2066b'),
    set_first_item('subject', '../outside.md'),
    set_first_item('subject', '/etc/passwd'), set_first_item('subject', 'C:/x.md'),
    set_first_item('subject', '..\\outside.md'), set_first_item('rule_files', ['.claude/../../x.md']),
    set_first_item('root', 'a\nb'), set_first_item('limit_name', 'RULE\x1b[31m'), set_first_item('size', '9'),
    set_first_item('size', -1), set_first_item('size', True), set_first_item('kind', 'other'),
    set_first_item('limit_name', 'OTHER_TOKENS'), set_first_item('limit', 10),
    set_first_item('extra', 1), lambda record: record.update(tree=record['tree'] + '\x07'),
    lambda record: record.update(written='yesterday'), lambda record: record.update(written='2026-12-19T12:00:00'),
    lambda record: record.update(items={}), lambda record: record.update(version=2), lambda record: record.clear(),
], ids=['control', 'delete', 'c1-control', 'line-separator', 'paragraph-separator', 'bidi-mark',
        'bidi-override', 'bidi-isolate', 'parent', 'absolute', 'drive', 'backslash', 'rule-parent', 'root-newline',
        'escape', 'size-text', 'size-negative', 'size-bool', 'kind', 'limit-name-unknown', 'limit-cached',
        'extra-field', 'tree-control', 'written-text', 'written-naive',
        'items-shape', 'version', 'empty'])
def test_control_characters_out_of_root_paths_and_wrong_shapes_are_ignored(repo, change):
    write(repo, 1, 2)
    assert cache.read_entry(repo, NOW, os.environ) is not None
    rewrite(repo, change)
    assert cache.read_entry(repo, NOW, os.environ) is None


@pytest.mark.parametrize('characters', ['\u200b\u200c\u200d', '\u2060\u2061\u2062\u2063\u2064', '\ufeff',
                                        '\U000e0000\U000e0041\U000e007f'],
                         ids=['zero-width-space-and-joiners', 'word-joiner-and-invisible-operators', 'bom', 'tags'])
def test_hidden_characters_are_control_text_in_a_cached_path(repo, characters):
    """Invisible in the start line yet read by Claude: each one alone makes a value unsafe, and a cached path holding
    it makes the entry unusable."""
    assert all(place.has_control(f'a{character}b') for character in characters)
    assert not place.has_control('a\u200ab\u2065c\ufefdd\U000e0080')  # the neighbours stay allowed
    write(repo, 1, 2)
    rewrite(repo, set_first_item('subject', f'a{characters[-1]}b.md'))
    assert cache.read_entry(repo, NOW, os.environ) is None


@pytest.mark.parametrize('damage', [lambda data: data[:len(data) // 2], lambda data: b'not json',
                                    lambda data: b'', lambda data: b'\xff\xfe' + data, lambda data: b'[1, 2]'],
                         ids=['truncated', 'not-json', 'empty', 'not-utf8', 'list'])
def test_a_truncated_or_non_json_file_is_no_entry(repo, damage):
    write(repo, 1)
    path = entry_file(repo)
    path.write_bytes(damage(path.read_bytes()))
    assert cache.read_entry(repo, NOW, os.environ) is None


def test_an_entry_path_that_is_a_folder_is_no_entry(repo):
    entry_file(repo).mkdir(parents=True)
    assert cache.read_entry(repo, NOW, os.environ) is None
    write(repo, 1)  # replace fails: no raise
    assert [path for path in entry_file(repo).parent.iterdir()] == [entry_file(repo)]


# --- review fixes: HEAD before pricing, own temps only, limits now, one .git read ------------------------------------

def test_a_head_unknown_before_pricing_writes_nothing_even_when_known_after(repo, capsys, monkeypatch):
    write(repo, 1, location=Location(place.project_key(repo), None))
    assert files_under(cache.cache_dir(os.environ)) == []
    monkeypatch.setattr(place, 'locate', lambda top: Location(place.project_key(top), None))
    run_budget(capsys)
    assert place.tree_head(repo) is not None and files_under(cache.cache_dir(os.environ)) == []


def test_a_commit_during_pricing_leaves_the_entry_at_the_head_read_before(repo, capsys, monkeypatch):
    before = place.tree_head(repo)
    priced = fix.gate_verdict

    def commit_then_price(root):
        put(repo / 'more.md', 'more\n')
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', 'during')
        return priced(root)
    monkeypatch.setattr(fix, 'gate_verdict', commit_then_price)
    run_budget(capsys)
    assert json.loads(entry_file(repo).read_bytes())['head'] == before != place.tree_head(repo)
    assert cache.read_entry(repo, datetime.now(timezone.utc), os.environ) is None


def test_a_temp_name_another_writer_holds_is_never_removed(repo, monkeypatch):
    monkeypatch.setattr(cache.secrets, 'token_hex', lambda size: 'f' * (2 * size))
    target = entry_file(repo)
    theirs = target.with_name(f'.{target.stem}.{os.getpid()}.{"f" * 16}{cache.TEMP_SUFFIX}')
    put(theirs, 'another writer\'s temp')
    write(repo, 1)  # its exclusive create fails: no entry, and the other temp stays
    assert theirs.read_bytes() == b"another writer's temp" and not target.exists()


def test_a_write_clears_this_trees_stale_temps_only(repo, tmp_path):
    target = entry_file(repo)
    old = time.time() - cache.TEMP_STALE_SECONDS - 60
    stale = put(target.with_name(f'.{target.stem}.1.aaaa{cache.TEMP_SUFFIX}'), 'dead writer')
    fresh = put(target.with_name(f'.{target.stem}.2.bbbb{cache.TEMP_SUFFIX}'), 'live writer')
    other = put(target.with_name(f'.other-tree.3.cccc{cache.TEMP_SUFFIX}'), 'another tree')
    os.utime(stale, (old, old))
    os.utime(other, (old, old))
    write(repo, 1)
    assert target.is_file() and not stale.exists() and fresh.exists() and other.exists()


def test_the_entry_keeps_the_worst_read_of_each_group_only(repo):
    def read(subject, size, *rule_files):
        return Item('read', subject, size, 10, 'READ_TOKENS', rule_files, '', '.')
    reads = (read('src/b.py', 800, '.claude/rules/y.md', '.claude/rules/a.md'),
             read('src/a.py', 900, '.claude/rules/a.md', '.claude/rules/y.md'),
             read('lib/c.py', 700, '.claude/rules/a.md'), read('lib/d.py', 700, '.claude/rules/a.md'))
    cache.write_entry(repo, Verdict(items_of(1) + reads, True, (), (), ()), NOW, os.environ,
                      location=place.locate(repo))
    record = json.loads(entry_file(repo).read_bytes().decode('utf-8'))
    assert [item['subject'] for item in record['items']] == ['.claude/rules/r0.md', 'src/a.py', 'lib/c.py']


def test_a_read_the_reader_would_reject_is_left_out_and_its_group_keeps_a_valid_member(repo):
    """A POSIX name may hold `:` or a CR (macOS `Icon\\r`); cached, one such subject voided the whole entry."""
    def read(subject, size):
        return Item('read', subject, size, 10, 'READ_TOKENS', ('.claude/rules/a.md',), '', '.')
    reads = (read('a:b.py', 900), read('Icon\r', 900), read('src/c.py', 900))
    cache.write_entry(repo, Verdict(items_of(1) + reads, True, (), (), ()), NOW, os.environ,
                      location=place.locate(repo))
    record = json.loads(entry_file(repo).read_bytes().decode('utf-8'))
    assert [item['subject'] for item in record['items']] == ['.claude/rules/r0.md', 'src/c.py']
    assert cache.read_entry(repo, NOW, os.environ) is not None


def test_a_name_git_gave_as_surrogates_prints_escaped_never_a_traceback(capsysbinary):
    knowledge.emit('budget: note src/\udcff.md')
    assert capsysbinary.readouterr().out == b'budget: note src/\\udcff.md\n'


def test_the_limit_is_not_cached_and_reads_as_the_current_one(repo):
    write(repo, 7)
    assert 'limit' not in json.loads(entry_file(repo).read_bytes())['items'][0]
    assert cache.read_entry(repo, NOW, os.environ, limit=budget.limits(rule=5)).items[0].limit == 5
    assert cache.read_entry(repo, NOW, os.environ, limit=budget.limits(rule=9)).items[0].over is False
    assert cache.read_entry(repo, NOW, os.environ).items[0].limit == budget.RULE_FILE_TOKENS


def test_one_cache_read_reads_git_and_commondir_once(repo, tmp_path, monkeypatch):
    linked = tmp_path / 'linked'
    git(repo, 'worktree', 'add', '-q', '-b', 'other', str(linked))
    write(linked, 1)
    seen: list[str] = []
    real = place.read_small

    def counting(path, *args, **kwargs):
        seen.append(Path(path).name)
        return real(path, *args, **kwargs)
    monkeypatch.setattr(place, 'read_small', counting)
    assert cache.read_entry(linked, NOW, os.environ) is not None
    assert (seen.count('.git'), seen.count('commondir'), seen.count('HEAD')) == (1, 1, 1)


# --- concurrency ----------------------------------------------------------------------------------------------------

WRITER = '''
import os, sys, time
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import knowledge_budget_cache as cache
import knowledge_budget_place as place
from knowledge_budget import Item, Verdict
top, size, seconds, count = Path(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]), int(sys.argv[5])
items = tuple(Item('rule-file', f'.claude/rules/r{n}.md', size, 10, 'RULE_FILE_TOKENS', (), '', '.')
              for n in range(count))
verdict = Verdict(items, True, (), (), ())
end = time.monotonic() + seconds
while time.monotonic() < end:
    cache.write_entry(top, verdict, datetime.now(timezone.utc), os.environ, location=place.locate(top))
'''


def test_two_writers_and_a_reader_the_reader_only_ever_sees_a_whole_file(repo, tmp_path):
    script = tmp_path / 'writer.py'
    script.write_bytes(WRITER.encode('utf-8'))
    count, seconds = 3000, 2.0  # ~200 KB per file: a torn read would show
    writers = [subprocess.Popen([sys.executable, '-I', str(script), str(SKILL), str(repo), str(size), str(seconds),
                                 str(count)], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
               for size in (1, 2)]
    path = entry_file(repo)
    parsed, entries, seen = 0, 0, set()
    deadline = time.monotonic() + TIMEOUT
    try:
        while any(writer.poll() is None for writer in writers) and time.monotonic() < deadline:
            try:
                data = path.read_bytes()
            except OSError:  # not written yet, or mid-replace on Windows
                continue
            record = json.loads(data)  # a torn file raises here
            sizes = {item['size'] for item in record['items']}
            assert len(record['items']) == count and len(sizes) == 1, 'a file mixing two writers'
            seen |= sizes
            parsed += 1
            if parsed % 10 == 0:
                entry = cache.read_entry(repo, datetime.now(timezone.utc), os.environ)
                if entry is not None:
                    assert len(entry.items) == count and len({item.size for item in entry.items}) == 1
                    entries += 1
    finally:
        for writer in writers:
            try:
                writer.wait(timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                writer.kill()
    assert [writer.returncode for writer in writers] == [0, 0], [writer.stderr.read() for writer in writers]
    assert parsed > 0 and entries > 0 and seen <= {1, 2}
    assert [each.name for each in path.parent.iterdir()] == [path.name]  # no temp file left behind
