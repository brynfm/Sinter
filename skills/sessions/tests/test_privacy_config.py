"""j277 T4: privacy.json writer and commit identity checks (privacy_config; spec D6, Q1; plan P8). Fake names only:
Quillon (user list), Thornwick (run-time term); git only in repos under the temp folder."""
import json
import subprocess

import pytest

import privacy_config
import privacy_scan
from outside_hook_privacy import CONFIG, read_config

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
