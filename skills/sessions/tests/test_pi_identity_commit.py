"""Pi worker commits carry the project's effective git identity: pi run records it (commitName, commitEmail; a fallback
when the project has none), the runner forces it with -c, pi land refuses a commit by anyone else. Temp git repos and
temp global configs only (GIT_CONFIG_GLOBAL): the machine's own git config is never read or written."""
from pathlib import Path

import pytest

import sessions_pi_state as pi_state
from test_pi_land import Rig as LandRig
from test_pi_land import git as land_git
from test_pi_land import write
from test_pi_run import Pi
from test_pi_runner import Rig as RunnerRig
from test_pi_runner import edit, git

FALLBACK = ('Pi worker', 'pi-worker@localhost')
PROJECT = ('Project Bot', 'project-bot@example.invalid')
GLOBAL = ('Global Person', 'global-person@example.invalid')
OTHER = ('Someone Else', 'someone-else@example.invalid')
WHO = '%an%x00%ae%x00%cn%x00%ce'


def config_text(identity):
    return f'[user]\n\tname = {identity[0]}\n\temail = {identity[1]}\n'


def global_config(tmp_path, monkeypatch, identity):
    """A temp global git config holding `identity`, made the one git reads."""
    path = tmp_path / 'global-identity.gitconfig'
    path.write_text(config_text(identity), encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(path))


def home_config(tmp_path, identity):
    """The runner keeps HOME only (its env is a whitelist): its global config = the temp home's .gitconfig."""
    (tmp_path / '.gitconfig').write_text(config_text(identity), encoding='utf-8')


def authors(folder, rev='HEAD'):
    """(author name, author email, committer name, committer email) of `rev`."""
    return tuple(git(folder, 'log', '-1', f'--format={WHO}', rev).split('\0'))


def by(identity):
    return ('-c', f'user.name={identity[0]}', '-c', f'user.email={identity[1]}')


# -- pi run records the identity --------------------------------------------------------------------------------------


@pytest.fixture
def pi(tmp_path, monkeypatch):
    rig = Pi(tmp_path, monkeypatch)
    yield rig
    rig.finish()


def test_run_records_the_projects_identity_over_the_global_one(pi, tmp_path, monkeypatch):
    global_config(tmp_path, monkeypatch, GLOBAL)
    git(pi.project, 'config', 'user.name', PROJECT[0])
    git(pi.project, 'config', 'user.email', PROJECT[1])
    assert pi.run(wait=True) == 0
    record = pi.record()
    assert (record['commitName'], record['commitEmail']) == PROJECT
    assert authors(Path(record['clone'])) == PROJECT * 2


def test_run_falls_back_when_the_project_has_no_identity(pi, tmp_path, monkeypatch):
    empty = tmp_path / 'empty-global.gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))  # pinned: no global identity, whatever the rig set
    assert git(pi.project, 'config', '--list', '--show-origin').find('user.') == -1
    assert pi.run(wait=True) == 0
    record = pi.record()
    assert (record['commitName'], record['commitEmail']) == FALLBACK
    assert authors(Path(record['clone'])) == FALLBACK * 2


def test_resume_keeps_the_resumed_runs_identity(tmp_path, monkeypatch):
    pi = Pi(tmp_path, monkeypatch, fix_rounds=0)
    try:
        git(pi.project, 'config', 'user.name', PROJECT[0])
        git(pi.project, 'config', 'user.email', PROJECT[1])
        pi.rounds([[edit('bad'), {'sample': True}], [edit('good'), {'sample': True}]])
        assert pi.run(wait=True) == 1 and pi.record()['state'] == 'failed'
        git(pi.project, 'config', 'user.name', OTHER[0])  # the project's identity changes between the runs
        git(pi.project, 'config', 'user.email', OTHER[1])
        assert pi.run(wait=True, extra=('--resume', 'j7-1')) == 0
        second = pi.record('j7-2')
        assert (second['commitName'], second['commitEmail']) == PROJECT
        assert authors(Path(second['clone'])) == PROJECT * 2
    finally:
        pi.finish()


@pytest.mark.parametrize('name', ['"Quoted"', 'Trailing,', 'Angle <x>', 'Two\nLines'])
def test_run_refuses_an_identity_git_would_clean(pi, capsys, name):
    git(pi.project, 'config', 'user.name', name)
    git(pi.project, 'config', 'user.email', PROJECT[1])
    capsys.readouterr()
    assert pi.run() == 2
    assert 'git would change' in capsys.readouterr().out and pi_state.read_run(pi.state, 'j7-1') is None


def test_run_keeps_a_name_ending_in_a_dot(pi):
    """git keeps '.' at a name's ends (initials, Jr.): such a name runs and is recorded as is."""
    git(pi.project, 'config', 'user.name', 'J. Smith Jr.')
    git(pi.project, 'config', 'user.email', PROJECT[1])
    assert pi.run(wait=True) == 0
    record = pi.record()
    assert (record['commitName'], record['commitEmail']) == ('J. Smith Jr.', PROJECT[1])
    assert authors(Path(record['clone'])) == ('J. Smith Jr.', PROJECT[1]) * 2


# -- the runner forces it ---------------------------------------------------------------------------------------------


def with_identity(rig, identity):
    record = pi_state.read_run(rig.state, 'j7-1').record
    pi_state.write_record(rig.state, 'j7-1', {**record, 'commitName': identity[0], 'commitEmail': identity[1]})


def test_runner_commits_as_the_record_not_the_clones_config(tmp_path):
    home_config(tmp_path, GLOBAL)
    rig = RunnerRig(tmp_path, [[edit('good'), {'sample': True}]])
    git(rig.clone, 'config', 'user.name', OTHER[0])  # worker-writable clone config
    git(rig.clone, 'config', 'user.email', OTHER[1])
    with_identity(rig, PROJECT)
    record = rig.run()
    assert record['state'] == 'done' and record['commit'] == git(rig.clone, 'rev-parse', 'HEAD')
    assert authors(rig.clone) == PROJECT * 2


def test_runner_commits_as_the_record_over_author_and_committer_keys(tmp_path):
    rig = RunnerRig(tmp_path, [[edit('good'), {'sample': True}]])
    for key, value in (('author.name', OTHER[0]), ('author.email', OTHER[1]), ('committer.name', GLOBAL[0]),
                       ('committer.email', GLOBAL[1])):
        git(rig.clone, 'config', key, value)  # git ranks these over user.*
    with_identity(rig, PROJECT)
    record = rig.run()
    assert record['state'] == 'done' and authors(rig.clone) == PROJECT * 2


def test_runner_falls_back_for_an_old_record(tmp_path):
    home_config(tmp_path, GLOBAL)
    rig = RunnerRig(tmp_path, [[edit('good'), {'sample': True}]])
    record = rig.run()
    assert 'commitName' not in record and record['state'] == 'done'
    assert authors(rig.clone) == FALLBACK * 2


# -- pi land checks it ------------------------------------------------------------------------------------------------


@pytest.fixture
def land(tmp_path, monkeypatch):
    rig = LandRig(tmp_path, monkeypatch)
    rig.record = {**rig.record, 'commitName': PROJECT[0], 'commitEmail': PROJECT[1]}
    pi_state.write_record(rig.state, 'j7-1', rig.record)
    return rig


def commit_as(rig, files, *identity_args, message='pi j7-1: work'):
    write(rig.clone, files)
    land_git(rig.clone, 'add', '-A')
    land_git(rig.clone, *identity_args, 'commit', '-q', '-m', message)
    commit = land_git(rig.clone, 'rev-parse', 'HEAD')
    rig.record = {**rig.record, 'commit': commit}
    pi_state.write_record(rig.state, 'j7-1', rig.record)
    return commit


def refused(rig, capsys, commit, who):
    head = rig.head()
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert out.startswith(f'IDENTITY j7-1: commit {commit} is by {who}, not the run identity ') and 'Rejected.' in out
    rig.unchanged(head)
    assert (rig.project / 'app.txt').read_text(encoding='utf-8') == 'old\n'
    return out


def test_land_refuses_a_commit_by_another_identity(land, capsys):
    commit = commit_as(land, {'app.txt': 'new\n'}, *by(OTHER))
    out = refused(land, capsys, commit, f'{OTHER[0]} <{OTHER[1]}>')
    assert f'{PROJECT[0]} <{PROJECT[1]}>' in out


def test_land_refuses_a_committer_that_differs(land, capsys):
    commit_as(land, {'app.txt': 'new\n'}, *by(OTHER))
    land_git(land.clone, *by(OTHER), 'commit', '-q', '--amend', '--no-edit', f'--author={PROJECT[0]} <{PROJECT[1]}>')
    commit = land_git(land.clone, 'rev-parse', 'HEAD')
    land.record = {**land.record, 'commit': commit}
    pi_state.write_record(land.state, 'j7-1', land.record)
    refused(land, capsys, commit, f'{OTHER[0]} <{OTHER[1]}>')


def test_land_refuses_any_bad_commit_in_the_range(land, capsys):
    first = commit_as(land, {'app.txt': 'new\n'}, *by(OTHER))
    commit_as(land, {'other.txt': 'more\n'}, *by(PROJECT))
    refused(land, capsys, first, f'{OTHER[0]} <{OTHER[1]}>')


def test_land_takes_the_run_identity(land, capsys):
    commit = commit_as(land, {'app.txt': 'new\n'}, *by(PROJECT))
    assert land.verdict() == 0
    capsys.readouterr()
    assert land.land() == 0 and capsys.readouterr().out.startswith('LANDED')
    assert land.head() == commit and (land.project / 'app.txt').read_text(encoding='utf-8') == 'new\n'


def test_land_old_record_wants_the_fallback(land, capsys):
    land.record = {key: value for key, value in land.record.items() if key not in ('commitName', 'commitEmail')}
    pi_state.write_record(land.state, 'j7-1', land.record)
    commit = commit_as(land, {'app.txt': 'new\n'}, *by(PROJECT))
    refused(land, capsys, commit, f'{PROJECT[0]} <{PROJECT[1]}>')
    land_git(land.clone, *by(FALLBACK), 'commit', '-q', '--amend', '--no-edit', '--reset-author')
    commit = land_git(land.clone, 'rev-parse', 'HEAD')
    land.record = {**land.record, 'commit': commit}
    pi_state.write_record(land.state, 'j7-1', land.record)
    assert land.verdict() == 0
    capsys.readouterr()
    assert land.land() == 0 and land.head() == commit
