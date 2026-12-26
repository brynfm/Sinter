"""The map, globs, changed paths, selection, argv resolution and check-map."""
import copy
import os
import shutil
import sys

import pytest

import testing
import testing_argv

WINDOWS = os.name == 'nt'


def test_load_config_fills_defaults_and_resolves_inputs(repo, simple_map):
    data = simple_map(shared_inputs=['pyproject.toml'])
    data['targets'] = data['targets'][:1]
    repo.write_map(data)
    config = testing.load_config(repo.path)
    target = config.targets[0]
    assert target.name == 'a'
    assert target.paths == ('a/**',)
    assert target.inputs == target.paths + ('pyproject.toml',)
    assert target.command == ('{python}', '-c', 'pass')
    assert target.junit is False and target.budget_seconds is None and target.timeout_seconds is None
    assert config.slowest == 10
    assert config.reuse_max_age_hours == 24
    assert config.full.command is None and config.full.covers is None
    assert config.full.budget_minutes == 5
    assert config.tool_versions == () and config.env_keys == ()
    assert set(config.hashes) == {'a', 'full'}


def test_config_hash_per_entry(repo, simple_map):
    repo.write_map(simple_map())
    before = testing.load_config(repo.path).hashes
    data = simple_map()
    data['targets'][1]['command'] = ['{python}', '-c', 'print(1)']
    repo.write_map(data)
    after = testing.load_config(repo.path).hashes
    assert before['a'] == after['a']
    assert before['b'] != after['b']


def _bad_maps(simple_map):
    unknown = simple_map(colour='blue')
    bad_glob = simple_map()
    bad_glob['targets'][0]['paths'] = ['a/**b']
    missing_cover = simple_map(full={'budget_minutes': 5, 'command': ['{python}', '-c', 'pass'], 'covers': ['zz']})
    no_covers = simple_map(full={'budget_minutes': 5, 'command': ['{python}', '-c', 'pass']})
    junit = simple_map()
    junit['targets'][0]['junit'] = True
    no_budget = simple_map(full={})
    empty = simple_map(targets=[])
    return [
        (unknown, 'colour'),
        (bad_glob, 'a/**b'),
        (missing_cover, 'zz'),
        (no_covers, 'covers'),
        (junit, '{junit}'),
        (no_budget, 'budget_minutes'),
        (empty, 'no targets and no full command'),
    ]


def test_config_errors_exit_2(repo, simple_map):
    with pytest.raises(testing.ConfigError, match='no map: .claude/tests.json'):
        testing.load_config(repo.path)
    result = repo.cli('check-map')
    assert result.code == 2
    assert 'no map: .claude/tests.json' in result.err

    for data, reason in _bad_maps(simple_map):
        repo.write_map(data)
        with pytest.raises(testing.ConfigError) as caught:
            testing.load_config(repo.path)
        assert reason in str(caught.value), (reason, str(caught.value))
        result = repo.cli('check-map')
        assert result.code == 2, (reason, result)
        assert reason in result.err, (reason, result.err)


def test_config_errors_more(repo, simple_map):
    """Rules beyond the listed ones: version, reserved and duplicate names, {junit} needing junit, numbers, JSON."""
    def broken(mutate):
        data = copy.deepcopy(simple_map())
        mutate(data)
        repo.write_map(data)
        with pytest.raises(testing.ConfigError):
            testing.load_config(repo.path)

    broken(lambda d: d.update(version=2))
    broken(lambda d: d['targets'][0].update(name='full'))
    broken(lambda d: d['targets'][1].update(name='a'))
    broken(lambda d: d['targets'][0].update(name='a/b'))
    broken(lambda d: d['targets'][0].update(command=['x', '{junit}']))
    broken(lambda d: d['targets'][0].update(budget_seconds=True))
    broken(lambda d: d['targets'][0].update(command=[]))
    broken(lambda d: d['full'].update(covers='all'))
    broken(lambda d: d.update(no_tests=['/abs']))
    broken(lambda d: d.update(no_tests=['a\\b']))
    broken(lambda d: d['targets'][0].update(bogus=1))
    repo.write('.claude/tests.json', '{not json')
    with pytest.raises(testing.ConfigError):
        testing.load_config(repo.path)


def test_a_target_reading_nothing_is_refused(repo, simple_map):
    """Final review M1: a target whose input set (paths + inputs + shared_inputs) is empty has a constant id: it
    would be REUSED forever. Exit 2."""
    data = simple_map()
    data['targets'][0]['paths'] = []
    repo.write_map(data)
    with pytest.raises(testing.ConfigError, match='target a: paths is empty'):
        testing.load_config(repo.path)
    result = repo.cli('check-map')
    assert result.code == 2 and 'target a: paths is empty' in result.err, result
    data['targets'][0]['inputs'] = ['lib/**']  # reads files outside its own: it has an input set
    repo.write_map(data)
    assert testing.load_config(repo.path).target('a').inputs == ('lib/**',)
    del data['targets'][0]['inputs']
    data['shared_inputs'] = ['conftest.py']
    repo.write_map(data)
    assert testing.load_config(repo.path).target('a').inputs == ('conftest.py',)


def test_an_always_target_defaults_to_every_path_and_refuses_tier_full_and_fallback(repo, simple_map):
    """j294: `always: true` runs on every change its paths match (default `**`); tier full and fallback contradict it."""
    data = simple_map()
    data['targets'].append({'name': 'scan', 'command': ['{python}', '-c', 'pass'], 'always': True})
    repo.write_map(data)
    scan = testing.load_config(repo.path).target('scan')
    assert scan.always is True and scan.paths == ('**',) and scan.inputs == ('**',)
    assert testing.load_config(repo.path).target('a').always is False
    for extra, reason in (({'tier': 'full'}, 'tier full never does'), ({'fallback': True}, 'fallback')):
        broken = copy.deepcopy(data)
        broken['targets'][-1].update(extra)
        repo.write_map(broken)
        with pytest.raises(testing.ConfigError, match=reason):
            testing.load_config(repo.path)
    data['targets'][-1]['always'] = 'yes'
    repo.write_map(data)
    with pytest.raises(testing.ConfigError, match='must be true or false'):
        testing.load_config(repo.path)
    del data['targets'][-1]['always']  # paths stays required without always
    repo.write_map(data)
    with pytest.raises(testing.ConfigError, match='paths is required'):
        testing.load_config(repo.path)


def test_batch_shared_is_a_target_flag_the_runner_accepts(repo, simple_map):
    """j500 A2: `batch_shared` is read by `sessions.py batch` alone; the map keeps loading with it, true or false only."""
    data = simple_map()
    data['targets'][0]['batch_shared'] = True
    repo.write_map(data)
    assert testing.load_config(repo.path).target('a').name == 'a'
    data['targets'][0]['batch_shared'] = 'yes'
    repo.write_map(data)
    with pytest.raises(testing.ConfigError, match='batch_shared: must be true or false'):
        testing.load_config(repo.path)


def test_side_by_side_and_alone_are_flags_outside_every_hash(repo, simple_map):
    """Lanes opt-in: full.side_by_side and a target's alone are true or false, default false; neither changes a
    config hash, so toggling them keeps reuse."""
    repo.write_map(simple_map())
    before = testing.load_config(repo.path)
    assert before.full.side_by_side is False and before.target('a').alone is False
    data = simple_map()
    data['full']['side_by_side'] = True
    data['targets'][0]['alone'] = True
    repo.write_map(data)
    after = testing.load_config(repo.path)
    assert after.full.side_by_side is True and after.target('a').alone is True
    assert after.hashes == before.hashes
    for place, key in ((lambda d: d['full'], 'side_by_side'), (lambda d: d['targets'][0], 'alone')):
        broken = copy.deepcopy(data)
        place(broken)[key] = 'yes'
        repo.write_map(broken)
        with pytest.raises(testing.ConfigError, match=f'{key}: must be true or false'):
            testing.load_config(repo.path)


def test_a_target_note_is_free_text_outside_every_hash(repo, simple_map):
    """A target's `note` says why it is set as it is (an `alone`, a target kept targeted); it changes no hash."""
    repo.write_map(simple_map())
    before = testing.load_config(repo.path)
    data = simple_map()
    data['targets'][0]['note'] = 'alone: its tests bind one fixed port'
    repo.write_map(data)
    assert testing.load_config(repo.path).hashes == before.hashes


def test_full_covers_resolved(repo, simple_map):
    repo.write_map(simple_map(full={'budget_minutes': 5, 'command': ['{python}', '-c', 'pass'], 'covers': 'all'}))
    assert testing.load_config(repo.path).full.covers == ('a', 'b')
    repo.write_map(simple_map(full={'budget_minutes': 5, 'command': ['{python}', '-c', 'pass'], 'covers': []}))
    assert testing.load_config(repo.path).full.covers == ()


def test_globs():
    m = testing.matches
    assert m(['skills/**'], 'skills/a/b.py')
    assert not m(['skills/**'], 'skills')
    assert not m(['skills/**'], 'other/skills/a.py')
    assert m(['**/*.md'], 'x.md')
    assert m(['**/*.md'], 'a/b/x.md')
    assert not m(['**/*.md'], 'a/b/x.mdx')
    assert m(['*.py'], 'x.py')
    assert not m(['*.py'], 'a/x.py')
    assert m(['docs/**'], 'docs/a/b')
    assert m(['a/**/b'], 'a/b') and m(['a/**/b'], 'a/x/y/b') and not m(['a/**/b'], 'a/xb')
    assert m(['?.py'], 'x.py')
    assert not m(['a?b'], 'a/b')
    assert not m(['?.py'], 'xy.py')
    assert m(['a+b(c).txt'], 'a+b(c).txt')
    assert not m([], 'x.py')
    assert m(['x.py', 'y.py'], 'y.py')
    assert m(['skills/*.py'], 'Skills/A.PY') == WINDOWS
    with pytest.raises(testing.ConfigError):
        testing.compile_glob('a/**b')
    with pytest.raises(testing.ConfigError):
        testing.compile_glob('')
    assert testing.compile_glob('a/*.py').fullmatch('a/x.py')


def _config(repo, data):
    repo.write_map(data)
    return testing.load_config(repo.path)


def test_select_order(repo, simple_map):
    config = _config(repo, simple_map(full_on=['setup.cfg', 'a/conf/**'],
                                      targets=[{'name': 'a', 'paths': ['a/**', 'shared/**'], 'command': ['x']},
                                               {'name': 'b', 'paths': ['b/**', 'shared/**'], 'command': ['x']},
                                               {'name': 'c', 'paths': ['c/**'], 'command': ['x']}]))
    full_on = testing.select(config, ['a/conf/x.ini'])
    assert full_on.full and full_on.forced_full_by == ()

    both = testing.select(config, ['shared/util.py'])
    assert not both.full
    assert both.targets == ('a', 'b')
    assert set(both.not_running) == {'c'} and both.not_running['c']

    docs = testing.select(config, ['docs/readme.md'])
    assert not docs.full and docs.targets == ()
    assert set(docs.not_running) == {'a', 'b', 'c'}

    unmatched = testing.select(config, ['b/x.py', 'stray/file.txt'])
    assert not unmatched.full and unmatched.forced_full_by == ()  # an unmatched path no longer forces the full tier
    assert unmatched.uncovered == ('stray/file.txt',)
    assert unmatched.targets == ('b',) and set(unmatched.not_running) == {'a', 'c'}

    ordered = testing.select(config, ['c/x.py', 'a/x.py'])
    assert ordered.targets == ('a', 'c')
    assert testing.select(config, []).targets == ()


def test_changed_since_includes_dirty_deleted_and_untracked(repo):
    repo.write('.gitignore', '*.log\n')
    repo.write('has space.txt', 'one\n')
    repo.write('kept.txt', 'same\n')
    repo.write('gone.txt')
    base = repo.commit()
    (repo.path / 'gone.txt').unlink()
    repo.write('has space.txt', 'two\n')
    repo.write('é/café.txt', 'new\n')
    repo.write('build.log', 'ignored\n')
    changed = testing.changed_paths(repo.path, base, None, None)
    assert changed is not None
    assert set(changed.paths) == {'has space.txt', 'é/café.txt', 'gone.txt'}
    assert base in changed.source

    head = repo.commit()
    after = testing.changed_paths(repo.path, base, None, None)
    assert after is not None and set(after.paths) == {'has space.txt', 'é/café.txt', 'gone.txt'}
    assert testing.changed_paths(repo.path, head, None, None).paths == ()

    repo.write('kept.txt', 'edited\n')
    last = testing.changed_paths(repo.path, None, None, head)
    assert last is not None and last.paths == ('kept.txt',)


def test_changed_files_normalised(repo, monkeypatch):
    repo.write('sub/x.py')
    repo.commit()
    monkeypatch.chdir(repo.path)
    forms = ['sub\\x.py', 'sub/x.py', str(repo.path / 'sub' / 'x.py'), './sub/../sub/x.py']
    if WINDOWS:
        forms.append('SUB/X.PY')
    for form in forms:
        changed = testing.changed_paths(repo.path, None, [form], None)
        assert changed is not None and changed.paths == ('sub/x.py',), form
        assert changed.source == 'files'
    monkeypatch.chdir(repo.path / 'sub')
    assert testing.changed_paths(repo.path, None, ['x.py'], None).paths == ('sub/x.py',)
    both = testing.changed_paths(repo.path, None, ['x.py', str(repo.path / 'sub' / 'x.py')], None)
    assert both.paths == ('sub/x.py',)


def test_changed_default_and_failures(repo, tmp_path):
    repo.write('x.txt')
    repo.commit()
    assert testing.changed_paths(repo.path, None, None, None) is None
    assert testing.changed_paths(repo.path, 'no-such-ref', None, None) is None
    assert testing.changed_paths(repo.path, '--output=x', None, None) is None
    assert testing.changed_paths(repo.path, None, None, '0' * 40) is None
    outside = tmp_path / 'outside'
    outside.mkdir()
    assert testing.changed_paths(outside, 'HEAD', None, None) is None


def test_since_takes_one_commit(repo):
    """Review I1: a range diffs two commits and drops dirty files; --since takes one commit, else cannot tell."""
    repo.write('a/x.py', 'one\n')
    repo.write('b/y.py', 'one\n')
    first = repo.commit()
    repo.write('a/x.py', 'two\n')
    repo.commit()
    repo.write('b/y.py', 'two\n')
    both = ('a/x.py', 'b/y.py')
    assert testing.changed_paths(repo.path, first, None, None).paths == both
    assert testing.changed_paths(repo.path, 'HEAD~1', None, None).paths == both
    assert testing.changed_paths(repo.path, 'main~1', None, None).paths == both
    assert testing.changed_paths(repo.path, None, None, first).paths == both
    for ranged in (f'{first}..HEAD', f'{first}...HEAD', 'HEAD^!', 'HEAD~1..'):
        assert testing.changed_paths(repo.path, ranged, None, None) is None, ranged
        assert 'range' in testing.no_changes_reason(repo.path, ranged, None, None), ranged
    assert testing.changed_paths(repo.path, 'HEAD^{tree}', None, None) is None
    assert 'not one commit' in testing.no_changes_reason(repo.path, 'no-such-ref', None, None)
    assert 'not one commit' in testing.no_changes_reason(repo.path, '--output=x', None, None)
    assert 'passed full run' in testing.no_changes_reason(repo.path, None, None, None)


def test_resolve_argv(monkeypatch, tmp_path):
    env = dict(os.environ)
    resolved = testing.resolve_argv(['{python}', '-c', 'pass'], env, None)
    assert resolved is not None
    argv, extra = resolved
    assert os.path.normcase(argv[0]) == os.path.normcase(sys.executable)
    assert argv[1:] == ['-c', 'pass'] and extra == {}

    junit = tmp_path / 'j.xml'
    argv, _ = testing.resolve_argv(['{python}', '--junitxml={junit}'], env, junit)
    assert argv[1] == f'--junitxml={junit}'
    assert testing.resolve_argv(['{python}', '{junit}'], env, None) is None

    node_env = dict(env, SINTER_NODE=sys.executable)
    argv, extra = testing.resolve_argv(['{node}', 'x.mjs'], node_env, None)
    assert os.path.normcase(argv[0]) == os.path.normcase(sys.executable) and extra == {}

    assert testing.resolve_argv(['no-such-program-xyz-6152'], env, None) is None

    real_which = shutil.which
    monkeypatch.setattr(testing.shutil, 'which', lambda cmd, mode=os.F_OK | os.X_OK, path=None: None)
    monkeypatch.setattr(testing_argv, 'NODE_FALLBACKS', ())
    assert testing.resolve_argv(['{node}', 'x.mjs'], env, None) is None

    # The VS Code fallback: found by absolute path, runs as node only with ELECTRON_RUN_AS_NODE.
    monkeypatch.setattr(testing.shutil, 'which',
                        lambda cmd, mode=os.F_OK | os.X_OK, path=None:
                        real_which(cmd, mode, path) if os.path.isabs(cmd) else None)
    monkeypatch.setattr(testing_argv, 'NODE_FALLBACKS', (str(tmp_path / 'missing.exe'), sys.executable))
    argv, extra = testing.resolve_argv(['{node}', 'x.mjs'], env, None)
    assert os.path.normcase(argv[0]) == os.path.normcase(sys.executable)
    assert extra == {'ELECTRON_RUN_AS_NODE': '1'}


def test_basetemp_placeholder_expands_and_is_needed(tmp_path):
    env = dict(os.environ)
    base = tmp_path / 'tmp' / 'a'
    argv, _ = testing.resolve_argv(['{python}', '--basetemp', '{basetemp}'], env, None, basetemp=base)
    assert argv[1:] == ['--basetemp', str(base)]
    assert testing.resolve_argv(['{python}', '{basetemp}'], env, None) is None


def test_basetemp_is_refused_in_tool_versions(repo, simple_map):
    data = simple_map()
    data['tool_versions'] = [['{python}', '--basetemp', '{basetemp}']]
    repo.write_map(data)
    with pytest.raises(testing.ConfigError, match='basetemp'):
        testing.load_config(repo.path)


def _mapped_repo(repo, simple_map, **overrides):
    repo.write_map(simple_map(**overrides))
    repo.write('a/x.py')
    repo.write('b/y.py')
    repo.write('docs/readme.md')
    repo.commit()


def test_check_map_lists_unmatched_and_exits_1(repo, simple_map):
    _mapped_repo(repo, simple_map)
    repo.write('other/deep/one.txt')
    repo.write('other/deep/two.txt')
    repo.write('other/deep/er/three.txt')
    repo.write('loose.txt')
    repo.commit()
    result = repo.cli('check-map')
    assert result.code == 1
    assert 'unmatched 4' in result.out
    assert 'other/deep/' in result.out and '3 paths' in result.out
    assert 'loose.txt' in result.out


def test_check_map_tracked_ignores_untracked(repo, simple_map):
    _mapped_repo(repo, simple_map)
    repo.write('scratch/notes.txt')
    assert repo.cli('check-map').code == 1
    tracked = repo.cli('check-map', '--tracked')
    assert tracked.code == 0, tracked.out
    assert 'unmatched 0' in tracked.out


def test_check_map_clean_exits_0(repo, simple_map):
    _mapped_repo(repo, simple_map)
    repo.write('a/new.py')
    result = repo.cli_process('check-map')
    assert result.code == 0, (result.out, result.err)
    assert 'unmatched 0' in result.out
    assert 'a 2' in result.out
    sub = repo.cli('check-map', cwd=repo.path / 'a')
    assert sub.code == 0 and 'unmatched 0' in sub.out


def test_check_map_keeps_unmatched_beside_an_always_target(repo, simple_map):
    """j294: an always `**` target maps no path: check-map still lists the unmatched file and names it apart."""
    _mapped_repo(repo, simple_map)
    data = simple_map()
    data['targets'].append({'name': 'scan', 'command': ['{python}', '-c', 'pass'], 'always': True})
    repo.write_map(data)
    repo.write('loose.txt')
    repo.commit()
    result = repo.cli('check-map')
    assert result.code == 1 and 'unmatched 1' in result.out and 'loose.txt' in result.out, result.out
    assert 'scan 0' in result.out and ['always', 'scan'] in [line.split()[:2] for line in result.out.splitlines()], result.out


def test_check_map_names_targets_run_beside_the_full_command(repo, simple_map):
    _mapped_repo(repo, simple_map, full={'budget_minutes': 5, 'command': ['{python}', '-c', 'pass'], 'covers': ['a']})
    result = repo.cli('check-map')
    assert result.code == 0
    assert 'beside the full command: b' in result.out


def test_parser_has_every_subcommand():
    parser = testing.build_parser()
    args = parser.parse_args(['run', '--since', 'HEAD', '--fresh', '--plan', '--no-record', '--json'])
    assert args.command == 'run' and args.since == 'HEAD' and args.fresh and args.plan and args.no_record
    assert parser.parse_args(['run', '--files', 'a', 'b']).files == ['a', 'b']
    assert parser.parse_args(['run', '--full']).full
    with pytest.raises(SystemExit):
        parser.parse_args(['run', '--full', '--since', 'HEAD'])
    status = parser.parse_args(['status', '--json', '--all'])
    assert status.json and status.all
    assert parser.parse_args(['check-map', '--tracked']).tracked
    assert parser.parse_args(['checked']).command == 'checked'


def plant_agent_worktree(repo):
    """What an Agent call with isolation "worktree" leaves: a nested checkout, untracked, under .claude/worktrees/."""
    repo.git('worktree', 'add', '-q', '-b', 'agent-x', '.claude/worktrees/agent-x')
    repo.write('.claude/worktrees/agent-x/a/new.py', 'agent work\n')
    repo.write('.claude/worktrees/plain/b/old.py', 'a plain folder under the same parent\n')


def test_agent_worktrees_are_not_changed_paths(repo):
    repo.write('a/x.py', 'one\n')
    base = repo.commit()
    plant_agent_worktree(repo)
    repo.write('a/x.py', 'two\n')
    since = testing.changed_paths(repo.path, base, None, None)
    assert since is not None and since.paths == ('a/x.py',)
    last = testing.changed_paths(repo.path, None, None, base)
    assert last is not None and last.paths == ('a/x.py',)
    folder = testing.changed_paths(repo.path, None, ['.claude'], None)
    assert folder is not None and not [path for path in folder.paths if path.startswith('.claude/worktrees/')]
    listed = testing._listed_paths(repo.path, True)
    assert listed is not None and not [path for path in listed if path.startswith('.claude/worktrees/')]
