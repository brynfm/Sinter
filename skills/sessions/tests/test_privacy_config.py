"""j277 T4: privacy.json writer and commit identity checks (privacy_config; spec D6, Q1; plan P8). Fake names only:
Quillon (user list), Thornwick (run-time term); git only in repos under the temp folder."""
import json
import os
import stat
import subprocess
import sys

import pytest

import privacy_config
import privacy_scan
from outside_hook_privacy import CONFIG, ConfigUnreadable, read_config

pytestmark = pytest.mark.usefixtures('privacy_git')


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / 'project'
    folder.mkdir()
    git(folder, 'init', '-q')
    return folder


@pytest.fixture
def names(tmp_path):
    """The user list under the temp Claude config (conftest `privacy_roots` points LISTS_DIR_OF there)."""
    folder = tmp_path / '.claude' / 'sinter'
    folder.mkdir(parents=True)
    (folder / privacy_scan.USER_LIST).write_bytes(b'Quillon\n')


def git(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors='replace')
    return done.stdout.decode().strip()


def user_matcher(root, config):
    return privacy_scan.matcher(privacy_scan.load_lists(root, {}, config, required=False))


def pair(config):
    return f"{config['identity']['name']} <{config['identity']['email']}>"


def test_new_config_holds_no_name(repo, names):
    config = privacy_config.new_config('Lantern Works')
    assert set(config) == {'version', 'mode', 'id', 'identity', 'owner_only', 'shared', 'allow', 'private'}
    assert config['identity'] == {'name': 'Lantern Works', 'email': 'lantern-works@example.invalid'}
    assert privacy_scan.PROJECT_ID.fullmatch(config['id'])
    assert config['id'] != privacy_config.new_config('Lantern Works')['id']
    assert (config['version'], config['mode'], config['shared'], config['private']) == (1, False, False, [])
    assert config['allow'] == {'emails': [], 'binaries': [], 'paths': []}
    assert not user_matcher(repo, config).hits(json.dumps(config))


def test_identity_checked_against_lists(repo, names):
    config = privacy_config.new_config('Quillon')
    assert config['identity']['email'] == 'quillon@example.invalid'
    assert privacy_config.identity_refused(pair(config), user_matcher(repo, config), [])
    clean = privacy_config.new_config('Lantern Works')
    assert not privacy_config.identity_refused(pair(clean), user_matcher(repo, clean), [])
    terms = privacy_scan.run_time_terms({'USERNAME': 'Thornwick'}, repo, [], owner_terms=False)
    assert privacy_config.identity_refused('Thornwick <t@example.invalid>', user_matcher(repo, clean), terms)
    assert not privacy_config.identity_refused('Root <root@example.invalid>', user_matcher(repo, clean),
                                               [('user name', 'root')])  # a generic term leaks nothing


def test_real_identity_pair_accepted_only_with_flag(repo):
    config = privacy_config.new_config('Lantern Works')
    privacy_config.write_config(repo, config)
    privacy_config.set_identity(repo)
    assert (git(repo, 'config', '--local', 'user.name'), git(repo, 'config', '--local', 'user.email')) == (
        'Lantern Works', 'lantern-works@example.invalid')
    assert privacy_config.real_identity(repo) is None
    assert privacy_config.identity_ok(repo, pair(config))
    assert privacy_config.identity_ok(repo, pair(config) + ' 1700000000 +0100')  # `git var` form
    git(repo, 'config', '--local', 'user.name', 'Quillon')
    git(repo, 'config', '--local', 'user.email', 'q@x.invalid')
    assert privacy_config.real_identity(repo) is None
    assert not privacy_config.identity_ok(repo, 'Quillon <q@x.invalid>')
    git(repo, 'config', '--local', 'sinter.privacy.realIdentity', 'true')
    assert privacy_config.real_identity(repo) == 'Quillon <q@x.invalid>'
    assert privacy_config.identity_ok(repo, 'Quillon <q@x.invalid>')
    assert privacy_config.identity_ok(repo, pair(config))
    assert not privacy_config.identity_ok(repo, 'Quillon <other@x.invalid>')


def test_real_pair_not_refused_only_exact(repo, names):
    matcher = user_matcher(repo, None)
    accepted = 'Quillon <q@x.invalid>'
    assert not privacy_config.identity_refused(accepted, matcher, [], accepted=accepted)
    assert not privacy_config.identity_refused(accepted + ' 1700000000 +0000', matcher, [], accepted=accepted)
    assert privacy_config.identity_refused('Quillon <other@x.invalid>', matcher, [], accepted=accepted)
    assert privacy_config.identity_refused('Quillon Two <q@x.invalid>', matcher, [], accepted=accepted)
    assert privacy_config.identity_refused(accepted, matcher, [])


def test_colleague_identity_passes_refusal_check(repo, names):
    terms = [('user name', 'Thornwick'), ('git email', 'thornwick@lantern.example')]
    for ident in ('Dana Okafor <dana@example.com>', 'GitHub <noreply@github.com> 1700000000 +0000'):
        assert not privacy_config.identity_refused(ident, user_matcher(repo, None), terms)


def test_write_is_whole_file(repo):
    path = repo / CONFIG
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"old": "' + b'x' * 4000 + b'"}\r\n')
    config = privacy_config.new_config('Lantern Works')
    written = privacy_config.write_config(repo, config)
    assert path.read_bytes() == written
    assert b'\r' not in written and written.endswith(b'\n')
    assert read_config(repo) == config
    assert sorted(item.name for item in path.parent.iterdir()) == ['privacy.json']  # no temp file left
    assert privacy_config.write_config(repo / 'fresh', config) == (repo / 'fresh' / CONFIG).read_bytes()


# -- T4 review M1: fail-closed and exactness paths --------------------------------------------------------------------

def test_identity_compare_is_case_exact(repo):
    config = privacy_config.new_config('Lantern Works')
    privacy_config.write_config(repo, config)
    git(repo, 'config', '--local', 'user.name', 'Quillon')
    git(repo, 'config', '--local', 'user.email', 'q@x.invalid')
    git(repo, 'config', '--local', 'sinter.privacy.realIdentity', 'true')
    for ident in ('quillon <q@x.invalid>', 'Quillon <Q@x.invalid>', 'lantern works <lantern-works@example.invalid>',
                  'Lantern Works <LANTERN-WORKS@example.invalid>'):
        assert not privacy_config.identity_ok(repo, ident), ident


@pytest.mark.parametrize('value', ['false', 'no', 'off', '0', '', 'True1', 'enabled'])
def test_real_identity_off_unless_flag_reads_true(repo, value):
    git(repo, 'config', '--local', 'user.name', 'Quillon')
    git(repo, 'config', '--local', 'user.email', 'q@x.invalid')
    git(repo, 'config', '--local', 'sinter.privacy.realIdentity', value)
    assert privacy_config.real_identity(repo) is None
    assert not privacy_config.identity_ok(repo, 'Quillon <q@x.invalid>')


@pytest.mark.parametrize('content', [None, b'{"version": 1}', b'{"identity": {"name": "Lantern Works"}}',
                                     b'{"identity": {"name": "", "email": "a@example.invalid"}}'])
def test_no_identity_accepts_only_the_flagged_real_pair(repo, content):
    if content is not None:
        (repo / CONFIG).parent.mkdir(parents=True)
        (repo / CONFIG).write_bytes(content)
    with pytest.raises(privacy_config.IdentityMissing):
        privacy_config.set_identity(repo)
    with pytest.raises(privacy_config.IdentityMissing):
        privacy_config.config_identity(repo)
    assert not privacy_config.identity_ok(repo, 'Lantern Works <lantern-works@example.invalid>')
    git(repo, 'config', '--local', 'user.name', 'Quillon')
    git(repo, 'config', '--local', 'user.email', 'q@x.invalid')
    assert not privacy_config.identity_ok(repo, 'Quillon <q@x.invalid>')
    git(repo, 'config', '--local', 'sinter.privacy.realIdentity', 'true')
    assert privacy_config.identity_ok(repo, 'Quillon <q@x.invalid>')
    assert not privacy_config.identity_ok(repo, 'Lantern Works <lantern-works@example.invalid>')


@pytest.mark.parametrize('content', [b'{not json', b'["a list"]', b'\xff\xfe'])
def test_unreadable_config_propagates(repo, content):
    (repo / CONFIG).parent.mkdir(parents=True)
    (repo / CONFIG).write_bytes(content)
    for call in (lambda: privacy_config.identity_ok(repo, 'Quillon <q@x.invalid>'),
                 lambda: privacy_config.set_identity(repo), lambda: privacy_config.config_identity(repo)):
        with pytest.raises(ConfigUnreadable):
            call()


def test_git_failure_raises_scan_failed(repo, monkeypatch):
    def failed(*args, **kwargs):
        return subprocess.CompletedProcess(args, 128, b'', b'fatal: bad config line 1\n')

    def missing(*args, **kwargs):
        raise FileNotFoundError('git')

    for fake in (failed, missing):
        monkeypatch.setattr(privacy_config.subprocess, 'run', fake)
        with pytest.raises(privacy_scan.ScanFailed):
            privacy_config.real_identity(repo)
        with pytest.raises(privacy_scan.ScanFailed):
            privacy_config.identity_ok(repo, 'Quillon <q@x.invalid>')


# -- T4 review M4: privacy.json keeps a readable mode -----------------------------------------------------------------

def test_mode_kept_from_old_file_else_umask_default(repo, monkeypatch):
    monkeypatch.setattr(privacy_config.os, 'umask', lambda mask: 0o027)
    assert privacy_config.file_mode(repo / 'absent.json') == 0o640
    old = repo / 'old.json'
    old.write_bytes(b'{}')
    assert privacy_config.file_mode(old) == stat.S_IMODE(old.stat().st_mode)


def test_write_applies_the_chosen_mode(repo, monkeypatch):
    chosen = []
    real_chmod = os.chmod
    monkeypatch.setattr(privacy_config.os, 'chmod', lambda path, mode: (chosen.append(mode), real_chmod(path, mode)))
    privacy_config.write_config(repo, privacy_config.new_config('Lantern Works'))
    assert chosen == [privacy_config.file_mode(repo / 'absent.json')]


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX file modes')
def test_written_file_mode_on_posix(repo):
    mask = os.umask(0o022)
    try:
        privacy_config.write_config(repo, privacy_config.new_config('Lantern Works'))
        assert stat.S_IMODE((repo / CONFIG).stat().st_mode) == 0o644
        (repo / CONFIG).chmod(0o640)
        privacy_config.write_config(repo, privacy_config.new_config('Lantern Works'))
        assert stat.S_IMODE((repo / CONFIG).stat().st_mode) == 0o640
    finally:
        os.umask(mask)
