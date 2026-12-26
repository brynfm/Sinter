"""Content ids: the same content gives the same id before and after a commit, and in any worktree."""
import hashlib
import os
import sys
import time
from pathlib import Path

import testing
import testing_argv

POINTER_FILTER = '''import hashlib, sys
data = sys.stdin.buffer.read()
if data.startswith(b"version https://git-lfs.github.com/spec/v1\\n"):
    sys.stdout.buffer.write(data)
else:
    text = "version https://git-lfs.github.com/spec/v1\\noid sha256:%s\\nsize %d\\n" % (
        hashlib.sha256(data).hexdigest(), len(data))
    sys.stdout.buffer.write(text.encode("ascii"))
'''


def _ids(repo):
    config = testing.load_config(repo.path)
    entries = testing.tree_entries(repo.path)
    assert entries is not None
    extras = testing.extras_text(config, repo.path)
    full = testing.full_id(config, entries, extras)
    targets = {t.name: testing.target_id(config, t, entries, extras) for t in config.targets}
    return full, targets, entries


def test_id_survives_commit_crlf(make_repo, simple_map):
    repo = make_repo('crlf', autocrlf='true')
    repo.write_map(simple_map())
    repo.commit()
    repo.write_bytes('a/text.py', b'one\r\ntwo\r\n')
    repo.git('add', 'a/text.py')  # staged = tracked: an untracked file's id differs by its mark (j502)
    dirty_full, dirty_targets, dirty_entries = _ids(repo)
    repo.commit('a/text.py')
    assert repo.git('status', '--porcelain') == ''
    full, targets, entries = _ids(repo)
    assert entries['a/text.py'] == repo.git('rev-parse', 'HEAD:a/text.py')
    assert dirty_entries['a/text.py'] == entries['a/text.py']
    assert dirty_full == full
    assert dirty_targets == targets


def test_a_changed_executable_bit_is_changed_content(repo, simple_map):
    """A target that needs its script executable passed; the bit went, and the pass was reused."""
    repo.write_map(simple_map())
    repo.write('a/run.sh', 'exit 0\n')
    repo.commit()
    plain_full, plain_targets, plain = _ids(repo)
    assert plain['a/run.sh'] == repo.git('rev-parse', 'HEAD:a/run.sh')
    repo.git('update-index', '--chmod=+x', 'a/run.sh')
    if os.name != 'nt':
        os.chmod(repo.path / 'a/run.sh', 0o755)
    staged_full, staged_targets, _ = _ids(repo)
    assert staged_full != plain_full and staged_targets != plain_targets
    repo.git('commit', '-qm', 'executable')
    assert _ids(repo)[:2] == (staged_full, staged_targets)
    repo.write('a/run.sh', 'exit 1\n')  # edited: the bit stays, on Windows from the index alone
    if os.name != 'nt':
        os.chmod(repo.path / 'a/run.sh', 0o755)
    assert testing.tree_entries(repo.path)['a/run.sh'].endswith(':100755')
    if os.name != 'nt':
        os.chmod(repo.path / 'a/run.sh', 0o644)
        assert ':' not in testing.tree_entries(repo.path)['a/run.sh']


def test_id_survives_commit_lfs(repo, simple_map, tmp_path):
    script = tmp_path / 'pointer_filter.py'
    script.write_text(POINTER_FILTER)
    # The global config is isolated (conftest), so no filter.lfs.process applies: the commit stores the pointer
    # this clean filter writes, whether or not git-lfs is installed. (`filter.lfs.process ""` would switch the
    # clean filter off: git 2.51 then stores the raw file.)
    repo.git('config', 'filter.lfs.required', 'false')
    repo.git('config', 'filter.lfs.clean', f"'{Path(sys.executable).as_posix()}' '{script.as_posix()}'")
    repo.write('.gitattributes', '*.bin filter=lfs diff=lfs merge=lfs -text\n')
    repo.write_map(simple_map())
    repo.commit()
    data = bytes(range(256)) * 40 + b'\r\n tail'
    path = repo.write_bytes('a/model.bin', data)
    repo.git('add', 'a/model.bin')  # staged = tracked (j502)
    dirty_full, dirty_targets, dirty_entries = _ids(repo)
    assert dirty_entries['a/model.bin'] == testing.lfs_pointer_blob(path)
    repo.commit('a/model.bin')
    stored = repo.git('rev-parse', 'HEAD:a/model.bin')
    assert testing.lfs_pointer_blob(path) == stored
    assert repo.git('cat-file', '-p', stored).startswith('version https://git-lfs.github.com/spec/v1')
    full, targets, _ = _ids(repo)
    assert dirty_full == full
    assert dirty_targets == targets


def test_lfs_pointer_file_passes_through(tmp_path):
    """A working file that is already a pointer (smudge never ran) hashes as itself, as git-lfs clean does."""
    pointer = b'version https://git-lfs.github.com/spec/v1\noid sha256:' + b'a' * 64 + b'\nsize 12\n'
    path = tmp_path / 'p.bin'
    path.write_bytes(pointer)
    assert testing.lfs_pointer_blob(path) == hashlib.sha1(b'blob %d\0' % len(pointer) + pointer).hexdigest()


def test_ids_ignore_no_tests_paths(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/x.py')
    repo.write('b/y.py')
    repo.write('docs/guide.md', 'one\n')
    repo.commit()
    full, targets, _ = _ids(repo)
    repo.write('docs/guide.md', 'two\n')
    repo.write('docs/new.md', 'new\n')
    after_full, after_targets, _ = _ids(repo)
    assert after_full == full
    assert after_targets == targets


def test_an_always_target_leaves_the_full_id_alone(repo, simple_map):
    """j294: an always `**` target counts no path for the full id: a docs change keeps it, its own id moves."""
    data = simple_map()
    repo.write_map(data)
    repo.write('a/x.py')
    repo.write('docs/guide.md', 'one\n')
    repo.commit()
    plain = testing.load_config(repo.path)
    data['targets'].append({'name': 'scan', 'command': ['{python}', '-c', 'pass'], 'always': True})
    repo.write_map(data)
    full, targets, entries = _ids(repo)
    assert full == testing.full_id(plain, entries, testing.extras_text(plain, repo.path))
    repo.write('docs/guide.md', 'two\n')
    after_full, after_targets, _ = _ids(repo)
    assert after_full == full and after_targets['a'] == targets['a']
    assert after_targets['scan'] != targets['scan']


def test_a_doc_in_a_targets_paths_keys_its_id(repo, simple_map):
    """Selection puts a target's paths before no_tests; the ids follow the same order, so a doc a test reads (in its
    paths, under a no_tests glob) is selected AND changes the ids: never a reuse of a run on the old doc."""
    data = simple_map()
    data['targets'][0]['paths'] = ['a/**', 'docs/schema.md']
    repo.write_map(data)
    repo.write('a/x.py')
    repo.write('docs/schema.md', 'one\n')
    repo.commit()
    full, targets, _ = _ids(repo)
    repo.write('docs/schema.md', 'two\n')
    config = testing.load_config(repo.path)
    assert testing.select(config, ['docs/schema.md']).targets == ('a',)
    full2, targets2, _ = _ids(repo)
    assert targets2['a'] != targets['a']
    assert full2 != full
    assert targets2['b'] == targets['b']


def test_target_id_covers_only_its_inputs(repo, simple_map):
    data = simple_map(shared_inputs=['pyproject.toml'])
    data['targets'][1]['inputs'] = ['b/**', 'lib/**']
    repo.write_map(data)
    repo.write('a/x.py')
    repo.write('b/y.py')
    repo.write('lib/z.py', 'one\n')
    repo.write('pyproject.toml', 'one\n')
    repo.commit()
    full, targets, _ = _ids(repo)

    repo.write('lib/z.py', 'two\n')
    full2, targets2, _ = _ids(repo)
    assert targets2['a'] == targets['a']
    assert targets2['b'] != targets['b']
    assert full2 != full

    repo.write('pyproject.toml', 'two\n')
    _, targets3, _ = _ids(repo)
    assert targets3['a'] != targets2['a']
    assert targets3['b'] != targets2['b']  # explicit inputs add to paths + shared_inputs, never replace them


def test_inputs_select_and_key_the_target(repo, simple_map):
    """Review C1a: a file a target reads (its inputs, or shared_inputs) under a no_tests glob selects that target and
    changes its id and the full id: never a REUSED run on the old file."""
    data = simple_map(no_tests=['**/*.md', '.claude/**', 'docs/**'], shared_inputs=['docs/fixtures/**'])
    data['targets'][0]['inputs'] = ['README.md']
    repo.write_map(data)
    repo.write('a/x.py')
    repo.write('b/y.py')
    repo.write('README.md', 'one\n')
    repo.write('docs/fixtures/f.json', 'one\n')
    repo.write('docs/guide.md', 'one\n')
    repo.commit()
    config = testing.load_config(repo.path)
    assert testing.select(config, ['README.md']).targets == ('a',)
    assert testing.select(config, ['docs/fixtures/f.json']).targets == ('a', 'b')
    assert testing.select(config, ['docs/guide.md']).targets == ()
    full, targets, _ = _ids(repo)

    repo.write('README.md', 'two\n')
    full2, targets2, _ = _ids(repo)
    assert targets2['a'] != targets['a']
    assert targets2['b'] == targets['b']
    assert full2 != full

    repo.write('docs/fixtures/f.json', 'two\n')
    full3, targets3, _ = _ids(repo)
    assert targets3['a'] != targets2['a'] and targets3['b'] != targets2['b'] and full3 != full2

    repo.write('docs/guide.md', 'two\n')
    assert _ids(repo)[:2] == (full3, targets3)


def test_paths_always_key_the_id(repo, simple_map):
    """Review C1b: explicit inputs leaving out one of the target's own paths: that path still keys its id."""
    data = simple_map()
    data['targets'][1]['paths'] = ['b/**', 'b.md']
    data['targets'][1]['inputs'] = ['b/**']
    repo.write_map(data)
    repo.write('b/y.py')
    repo.write('b.md', 'one\n')
    repo.commit()
    config = testing.load_config(repo.path)
    assert config.target('b').inputs == ('b/**', 'b.md')
    assert testing.select(config, ['b.md']).targets == ('b',)
    _, targets, _ = _ids(repo)
    repo.write('b.md', 'two\n')
    _, targets2, _ = _ids(repo)
    assert targets2['b'] != targets['b']
    assert targets2['a'] == targets['a']


def test_hidden_index_flags_are_rehashed(repo, simple_map):
    """Review M1: assume-unchanged and skip-worktree hide an edit from `git status`; the ids still see it."""
    repo.write_map(simple_map())
    repo.write('a/cfg.py', 'one\n')
    repo.write('b/y.py', 'one\n')
    repo.write('b/sparse.py', 'one\n')
    repo.write('a/gone.py', 'one\n')
    repo.commit()
    full, targets, entries = _ids(repo)
    repo.git('update-index', '--assume-unchanged', 'a/cfg.py', 'a/gone.py')
    repo.git('update-index', '--skip-worktree', 'b/y.py', 'b/sparse.py')
    assert _ids(repo) == (full, targets, entries)  # flagged but unchanged: same ids

    (repo.path / 'b' / 'sparse.py').unlink()  # skip-worktree and absent = a sparse checkout, not a deletion
    assert _ids(repo) == (full, targets, entries)

    repo.write('a/cfg.py', 'two\n')
    assert repo.git('status', '--porcelain') == ''
    full2, targets2, _ = _ids(repo)
    assert targets2['a'] != targets['a'] and full2 != full
    repo.write('b/y.py', 'two\n')
    _, targets3, _ = _ids(repo)
    assert targets3['b'] != targets['b']
    (repo.path / 'a' / 'gone.py').unlink()  # assume-unchanged and absent = deleted
    _, _, entries4 = _ids(repo)
    assert 'a/gone.py' not in entries4 and 'b/sparse.py' in entries4

    changed = testing.changed_paths(repo.path, 'HEAD', None, None)
    assert changed is not None
    assert {'a/cfg.py', 'b/y.py', 'a/gone.py'} <= set(changed.paths)
    assert 'b/sparse.py' not in changed.paths


def test_hidden_index_entry_unchanged_is_not_listed(repo, simple_map):
    """Ledger L1: an assume-unchanged or present skip-worktree entry is a changed path only when its content on disk
    is not HEAD's (it was listed on every --since run: an over-select)."""
    repo.write_map(simple_map())
    repo.write('a/cfg.py', 'one\n')
    repo.write('b/y.py', 'one\n')
    repo.commit()
    repo.git('update-index', '--assume-unchanged', 'a/cfg.py')
    repo.git('update-index', '--skip-worktree', 'b/y.py')
    changed = testing.changed_paths(repo.path, 'HEAD', None, None)
    assert changed is not None and changed.paths == (), changed
    repo.write('a/cfg.py', 'two\n')
    repo.write('b/y.py', 'two\n')
    changed = testing.changed_paths(repo.path, 'HEAD', None, None)
    assert changed is not None and changed.paths == ('a/cfg.py', 'b/y.py'), changed


def test_full_on_change_keys_every_target_id(repo, simple_map):
    """Final review C1: a full_on file (lockfile, CI config) changes everything, so it keys every target id too."""
    repo.write_map(simple_map(full_on=['lock.txt']))
    repo.write('a/x.py')
    repo.write('b/y.py')
    repo.write('lock.txt', 'v1\n')
    repo.commit()
    _, before, _ = _ids(repo)
    repo.write('lock.txt', 'v2\n')
    _, after, _ = _ids(repo)
    assert all(after[name] != before[name] for name in before), (before, after)


def test_ignored_submodule_change_gives_no_id(make_repo, simple_map):
    """Review M2: `submodule.<name>.ignore all` must not hide a moved submodule from the ids."""
    source = make_repo('subsource')
    source.write('lib.py')
    source.commit()
    repo = make_repo('super')
    repo.write_map(simple_map())
    repo.write('a/x.py')
    repo.commit()
    repo.git('-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', source.path.as_posix(), 'sub')
    repo.commit()
    repo.git('config', 'submodule.sub.ignore', 'all')
    entries = testing.tree_entries(repo.path)
    assert entries is not None
    assert entries['sub'] == testing.entry_id('160000', repo.git('rev-parse', 'HEAD:sub'))
    sub = repo.path / 'sub'
    repo.git('-c', 'user.name=T', '-c', 'user.email=t@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'move',
             cwd=sub)
    assert testing.tree_entries(repo.path) is None


def test_main_root_when_old_git_echoes_the_flag(repo, monkeypatch):
    """Review M3: git < 2.31 prints `--path-format=absolute` back instead of refusing it: take the fallback."""
    real_git = testing._git

    def old_git(cwd, *args, stdin=None):
        if '--path-format=absolute' in args:
            return '--path-format=absolute\n.git\n'
        return real_git(cwd, *args, stdin=stdin)

    monkeypatch.setattr(testing, '_git', old_git)
    assert os.path.normcase(os.path.realpath(testing.main_root(repo.path))) == \
        os.path.normcase(os.path.realpath(repo.path))


TOOL_WITH_GRANDCHILD = '''import subprocess, sys, time
marker = sys.argv[1]
subprocess.Popen([sys.executable, "-c", "import sys, time; time.sleep(4); open(sys.argv[1], 'w').close()", marker],
                 stdout=sys.stdout, stderr=sys.stderr, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
time.sleep(30)
'''


def test_tool_timeout_kills_the_tree(repo, simple_map, monkeypatch, tmp_path):
    """Review M4: a tool_versions command past its timeout is killed with its children; a grandchild holding the
    output never hangs the ids."""
    script = tmp_path / 'tool.py'
    script.write_text(TOOL_WITH_GRANDCHILD)
    marker = tmp_path / 'grandchild-survived'
    repo.write_map(simple_map(tool_versions=[['{python}', str(script), str(marker)]]))
    monkeypatch.setattr(testing, 'TOOL_TIMEOUT_SECONDS', 1)
    config = testing.load_config(repo.path)
    started = time.monotonic()
    assert testing.extras_text(config, repo.path).endswith(' <error>')
    assert time.monotonic() - started < 3.5  # the grandchild lives 4 s: no wait on it
    time.sleep(max(0.0, started + 5.5 - time.monotonic()))
    assert not marker.exists()  # killed with the tree


def test_extras_join_the_id(repo, simple_map, monkeypatch):
    repo.write_map(simple_map(env_keys=['X', 'MISSING_KEY_6152'], tool_versions=[['{python}', '--version']]))
    repo.write('a/x.py')
    repo.commit()
    monkeypatch.delenv('MISSING_KEY_6152', raising=False)
    monkeypatch.setenv('X', '1')
    config = testing.load_config(repo.path)
    extras_one = testing.extras_text(config, repo.path)
    assert 'X=1' in extras_one and 'MISSING_KEY_6152=' in extras_one
    assert 'Python 3.' in extras_one
    full_one, targets_one, _ = _ids(repo)
    monkeypatch.setenv('X', '2')
    full_two, targets_two, _ = _ids(repo)
    assert full_one != full_two
    assert targets_one['a'] != targets_two['a']


def test_env_keys_read_like_every_env_read(repo, simple_map, monkeypatch):
    """Final review M7: env_keys reads through _env_get: on Windows `Path` and `PATH` are one name, so sessions
    exporting either give one id."""
    repo.write_map(simple_map(env_keys=['PATH']))
    config = testing.load_config(repo.path)
    with monkeypatch.context() as patch:  # undone before pytest reads the environment again
        patch.setattr(testing, 'WINDOWS', True)
        patch.setattr(testing_argv, 'WINDOWS', True)  # _env_get lives in testing_argv (j304 split)
        patch.setattr(testing.os, 'environ', {'Path': 'C:/tools'})
        text = testing.extras_text(config, repo.path)
    assert text == 'PATH=C:/tools'


def test_extras_tool_failure_is_text(repo, simple_map):
    repo.write_map(simple_map(tool_versions=[['no-such-program-xyz-6152', '--version'],
                                             ['{python}', '-c', 'import sys; sys.exit(3)']]))
    config = testing.load_config(repo.path)
    assert testing.extras_text(config, repo.path).count('<error>') == 2


def test_deleted_and_untracked(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/x.py')
    repo.write('a/gone.py')
    repo.commit()
    full, _, _ = _ids(repo)
    (repo.path / 'a' / 'gone.py').unlink()
    deleted, _, entries = _ids(repo)
    assert 'a/gone.py' not in entries
    assert deleted != full
    repo.write('a/gone.py')
    assert _ids(repo)[0] == full
    repo.write('a/new.py')
    untracked, _, entries = _ids(repo)
    assert 'a/new.py' in entries
    assert untracked != full


def test_removed_from_index_but_on_disk(repo, simple_map):
    """`git rm --cached` gives both `D  x` and `?? x`: the file is still on disk, so it stays in the entries."""
    repo.write_map(simple_map())
    repo.write('a/x.py', 'same\n')
    repo.commit()
    full, _, entries = _ids(repo)
    repo.git('rm', '-q', '--cached', 'a/x.py')
    full2, _, entries2 = _ids(repo)
    assert entries2['a/x.py'] == entries['a/x.py'] + testing.UNTRACKED_MARK  # still there, now marked untracked (j502)
    assert full2 != full


def test_a_new_file_changes_the_id_when_it_gets_tracked(repo, simple_map):
    """j502: a runner that lists tracked files only skips an untracked test: the pass from that run must not be reused
    after the commit. Staging alone already makes the file tracked."""
    repo.write_map(simple_map())
    repo.commit()
    repo.write('a/test_new.py', 'x = 1\n')
    untracked, targets_untracked, entries = _ids(repo)
    assert entries['a/test_new.py'].endswith(testing.UNTRACKED_MARK)
    repo.git('add', 'a/test_new.py')
    staged, targets_staged, entries = _ids(repo)
    assert not entries['a/test_new.py'].endswith(testing.UNTRACKED_MARK)
    assert staged != untracked and targets_staged['a'] != targets_untracked['a']
    repo.commit()
    assert _ids(repo)[0] == staged


def test_unborn_head(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/x.py')
    entries = testing.tree_entries(repo.path)
    assert entries is not None and set(entries) == {'.claude/tests.json', 'a/x.py'}


def test_a_tracked_file_past_the_windows_path_limit_is_not_a_change(repo):
    """A landing tree lies deeper than main: a file past 260 characters there read as deleted."""
    repo.git('config', 'core.fscache', 'true')  # Git for Windows' own default, off here: no system config
    path = 'a' * 100 + '/' + 'b' * 100 + '/' + 'c' * 100 + '.py'
    blob = repo.git('hash-object', '-w', str(repo.write('x.py')))
    repo.git('update-index', '--add', '--cacheinfo', f'100644,{blob},{path}')
    repo.git('commit', '-q', '-m', 'deep')
    (repo.path / 'x.py').unlink()
    repo.git('-c', 'core.longpaths=true', 'checkout', '-q', '--', path)
    assert testing._git(repo.path, 'status', '--porcelain') == ''


def test_git_failure_gives_no_entries(tmp_path):
    outside = tmp_path / 'norepo'
    outside.mkdir()
    (outside / 'x.py').write_text('x\n')
    assert testing.tree_entries(outside) is None
    assert testing.repo_root(outside) is None


def test_record_key_from_a_worktree_is_the_main_repo(repo, tmp_path):
    repo.write('sub/x.py')
    repo.commit()
    worktree = tmp_path / 'wt'
    repo.git('worktree', 'add', '-q', str(worktree))
    env = {'SINTER_TESTS_DIR': str(tmp_path / 'records')}

    from_main = testing.record_dir(testing.repo_root(repo.path), env)
    from_worktree_root = testing.repo_root(worktree)
    assert from_worktree_root is not None
    assert os.path.normcase(os.path.realpath(from_worktree_root)) == os.path.normcase(os.path.realpath(worktree))
    assert testing.record_dir(from_worktree_root, env) == from_main
    assert testing.record_dir(testing.repo_root(repo.path / 'sub'), env) == from_main
    assert testing.record_dir(testing.repo_root(worktree / 'sub'), env) == from_main
    assert os.path.normcase(os.path.realpath(testing.main_root(worktree))) == \
        os.path.normcase(os.path.realpath(repo.path))

    key = testing.record_key(repo.path)
    assert from_main == tmp_path / 'records' / key
    assert key and all(ch.isascii() and (ch.isalnum() or ch == '-') for ch in key)

    default = testing.record_dir(repo.path, {'CLAUDE_CONFIG_DIR': str(tmp_path / 'claude')})
    assert default == tmp_path / 'claude' / 'sinter' / 'tests' / key


def test_agent_worktrees_change_no_id(repo, simple_map):
    """A nested checkout under .claude/worktrees/ gave no id at all (a nested repository), so nothing was reused."""
    repo.write_map(simple_map())
    repo.write('a/x.py', 'same\n')
    repo.commit()
    full, _, entries = _ids(repo)
    repo.git('worktree', 'add', '-q', '-b', 'agent-x', '.claude/worktrees/agent-x')
    repo.write('.claude/worktrees/agent-x/a/new.py', 'agent work\n')
    repo.write('.claude/worktrees/plain/b/old.py', 'a plain folder\n')
    after, _, entries_after = _ids(repo)
    assert after == full
    assert entries_after == entries
