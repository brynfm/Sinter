"""j325 T22. Real store reader and guard list writer, entirely fictional roots and policy."""
import hashlib
import json
from types import SimpleNamespace

import pytest

import outside_hook_core as core
import outside_hook_high_water as high_water
import outside_hook_honour as honour
import outside_hook_privacy as privacy
import outside_hook_store as reader
import sessions_trust_check as check
import sessions_trust_floor as floor


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')


def marks(project, *names):
    write(project / privacy.CONFIG, {'private': [{'path': name, 'level': 'own'} for name in names]})


@pytest.fixture
def sample(tmp_path, monkeypatch):
    config, store, project = tmp_path / 'config', tmp_path / 'machine', tmp_path / 'one'
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setattr(floor, 'PLATFORM', 'win32')
    monkeypatch.setattr(floor, 'here', lambda: [project])
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', lambda platform: store)
    monkeypatch.setattr(high_water, 'root', lambda: tmp_path / 'water')
    monkeypatch.setattr(reader, 'honour_verdict', lambda path, role, platform: None)
    monkeypatch.setattr(honour, 'elevation_verdict', lambda platform, data: None)
    monkeypatch.setattr(reader, '_ELEVATION', {})
    kit = tmp_path / 'kit'
    kit.mkdir()
    (kit / 'helper.ps1').write_text('kit helper\n', encoding='utf-8')  # a built Windows helper unless a test removes it
    monkeypatch.setattr(floor, 'KIT', kit)
    return SimpleNamespace(config=config, env={'CLAUDE_CONFIG_DIR': str(config)}, store=store, project=project, kit=kit)


def test_check_untrusted_says_why(sample, monkeypatch):
    sample.store.mkdir()
    monkeypatch.setattr(honour, 'elevation_verdict', lambda *_: 'UAC is off (EnableLUA 0)')
    lines = check.store_check_lines(sample.env)
    assert 'store: untrusted (UAC is off)' in lines
    assert 'elevation: UAC is off' in lines
    assert not any('matches' in line for line in lines)


@pytest.mark.parametrize('platform,name', [('win32', 'helper.ps1'), ('linux', 'helper.py')])
def test_check_helper_hash_mismatch(sample, monkeypatch, platform, name):
    monkeypatch.setattr(floor, 'PLATFORM', platform)
    sample.store.mkdir()
    digest = hashlib.sha256(b'fixture').hexdigest()
    (sample.store / name).write_bytes(b'fixture')
    sidecar = sample.store / 'helper.sha256'
    sidecar.write_text(digest, encoding='ascii')
    installed = sample.config / core.OLD_STATE_NAME / 'installed.json'
    assert 'helper: no recorded release hash' in check.store_check_lines(sample.env)
    write(installed, {'storeHelper': {name: 'a' * 64}})
    assert 'helper: hash differs from recorded release' in check.store_check_lines(sample.env)
    write(installed, {'storeHelper': {name: digest}})
    assert 'helper: hash matches recorded release' in check.store_check_lines(sample.env)
    sidecar.write_text('b' * 64, encoding='ascii')
    assert 'helper: hash differs from helper.sha256' in check.store_check_lines(sample.env)
    monkeypatch.setattr(reader, 'honour_verdict', lambda path, *_: 'blocked' if path == sidecar else None)
    assert 'helper: file not trusted' in check.store_check_lines(sample.env)


def test_check_rewrites_guard_paths(sample):
    marks(sample.project, '/fictional/')
    path = floor.guard_paths_file(sample.env)
    write(path, {'marked': ['obsolete']})
    lines = check.store_check_lines(sample.env)
    data = json.loads(path.read_text(encoding='utf-8'))
    assert 'guard paths: refreshed' in lines and 'store: absent' in lines
    assert sample.project.as_posix() + '/fictional' in data['marked'] and 'obsolete' not in data['marked']
    assert path.as_posix() in data['writeProtected']
    assert not any(line.startswith('guard paths have no entries') for line in lines)


def test_check_says_empty_guard_list(sample, monkeypatch):
    """Review part 2 G6: no marked path after the write -> said, never a bare `refreshed`."""
    empty = 'guard paths have no entries: no path marked private'
    monkeypatch.setattr(floor, 'here', lambda: [])
    lines = check.store_check_lines(sample.env)
    assert empty in lines and json.loads(floor.guard_paths_file(sample.env).read_text(encoding='utf-8'))['marked'] == []
    monkeypatch.setattr(floor, 'here', lambda: [sample.project])
    write(sample.project / privacy.CONFIG, {'private': []})
    assert empty in check.store_check_lines(sample.env)
    marks(sample.project, '/fictional/')
    assert empty not in check.store_check_lines(sample.env)


def test_check_guard_write_failure_is_not_fresh(sample, monkeypatch):
    def refused(*args):
        raise PermissionError('private input')

    monkeypatch.setattr(floor, 'write_guard_paths', refused)
    lines = check.store_check_lines(sample.env)
    assert 'guard paths: refresh failed' in lines and 'guard paths: refreshed' not in lines
    assert 'private input' not in str(lines)


@pytest.mark.parametrize('plugins,off', [({}, True), ({'guard@sinter-mods': False}, True),
                                        ({'guard@sinter-mods': 1}, True), ({'guard@other': True}, True),
                                        ({'guard@sinter-mods': True}, False), ({'guard@cide-mods': True}, False)])
def test_check_warns_guard_off_without_mod(sample, plugins, off):
    write(sample.project / '.claude/settings.json', {'enabledPlugins': {'guard@sinter-mods': True}})
    write(sample.config / 'settings.json', {'enabledPlugins': plugins})
    assert ('guard off: guard mod not enabled' in check.store_check_lines(sample.env)) is off


@pytest.mark.parametrize('managed,user,off', [(True, None, False), (True, False, False), (False, True, True),
                                              (None, True, False)])
def test_check_guard_reads_managed_settings_first(sample, monkeypatch, tmp_path, managed, user, off):
    """The admin kit enables the guard in managed settings, which the user file need not repeat; a managed value
    wins over the user's (final review M2)."""
    import sessions_setup
    folder = tmp_path / 'managed'
    monkeypatch.setattr(sessions_setup, 'managed_folders', lambda: [folder])
    if managed is not None:
        write(folder / 'managed-settings.json', {'enabledPlugins': {'guard@sinter-mods': managed}})
    if user is not None:
        write(sample.config / 'settings.json', {'enabledPlugins': {'guard@sinter-mods': user}})
    assert ('guard off: guard mod not enabled' in check.store_check_lines(sample.env)) is off


def test_check_missing_or_ambiguous_settings_do_not_enable_guard(sample):
    warning = 'guard off: guard mod not enabled'
    assert warning in check.store_check_lines(sample.env)
    path = sample.config / 'settings.json'
    for text in ('[', '[]', '{"enabledPlugins":[]}',
                 '{"enabledPlugins":{},"enabledPlugins":{"guard@sinter-mods":true}}'):
        path.write_text(text, encoding='utf-8')
        assert warning in check.store_check_lines(sample.env)


def test_board_unconfirmed_line(sample, tmp_path, monkeypatch):
    other = tmp_path / 'other'
    marks(other, '/elsewhere/')
    marks(sample.project, '/first/', '/second/', '/second/')
    monkeypatch.chdir(other)
    assert check.board_store_lines(sample.env, project=sample.project) == ['2 marks unconfirmed']
    assert check.board_store_lines(sample.env) == ['1 mark unconfirmed']
    write(sample.store / reader.FLOOR_DIR / 'record.json', {
        'schema': 1, 'project': 'marker:' + '1' * 32, 'roots': [str(sample.project)], 'marks': {'/first/': 'own'}})
    assert check.board_store_lines(sample.env, project=sample.project) == ['1 mark unconfirmed']
    assert not sample.config.exists()


def test_board_says_windows_helper_not_built(sample):
    """No helper.ps1 in the kit: one line saying the marks stay restricted, never 'unconfirmed' (no verb clears it)."""
    marks(sample.project, '/first/', '/second/')
    (sample.kit / 'helper.ps1').unlink()
    assert check.board_store_lines(sample.env, project=sample.project) == [
        '2 marks restricted: the Windows store helper is not built yet']


def test_board_untrusted_store_why_line(sample, monkeypatch):
    sample.store.mkdir()
    marks(sample.project, '/fictional/')
    monkeypatch.setattr(reader, 'honour_verdict', lambda *_: 'sensitive location: reparse point (junction or symlink)')
    monkeypatch.setattr(floor, 'unconfirmed', lambda *_: pytest.fail('untrusted store used'))
    assert check.board_store_lines(sample.env) == ['store ignored: reparse point']
    assert not sample.config.exists()


def test_board_never_visits_another_projects_marks_or_writes_the_guard_list(sample, tmp_path, monkeypatch):
    other = tmp_path / 'elsewhere'
    marks(other, '/one/', '/two/')
    write(sample.store / reader.FLOOR_DIR / 'record.json', {
        'schema': 1, 'project': 'marker:' + '2' * 32, 'roots': [str(other)], 'marks': {'/one/': 'own'}})
    path = floor.guard_paths_file(sample.env)
    write(path, {'writeProtected': [(other / privacy.CONFIG).as_posix()]})
    before = path.read_bytes()
    reads = []
    monkeypatch.setattr(floor, 'marks_at', lambda root: reads.append(root) or [])
    monkeypatch.setattr(floor, 'write_guard_paths', lambda *_: pytest.fail('board refreshed the guard paths list'))
    monkeypatch.chdir(other)
    assert check.board_store_lines(sample.env, project=sample.project) == []
    assert reads == [sample.project] and path.read_bytes() == before


def test_untrusted_store_never_compares_a_helper_or_repeats_policy_input(sample, monkeypatch):
    sample.store.mkdir()
    monkeypatch.setattr(honour, 'elevation_verdict',
                        lambda *_: 'sudo ticket shared across terminals or unknown (sudoTimestamp "sensitive")')
    monkeypatch.setattr(check.change, 'recorded_helper_hash', lambda *_: pytest.fail('helper checked'))
    line = 'sudo ticket shared across terminals or unknown'
    assert check.board_store_lines(sample.env) == ['store ignored: ' + line]
    assert 'elevation: ' + line in check.store_check_lines(sample.env)


def test_board_no_marks_stays_quiet_and_bad_config_never_prints_input(sample):
    assert check.board_store_lines(sample.env) == []
    marks(sample.project, '../sensitive/')
    assert check.board_store_lines(sample.env) == ['marks unreadable: treated as restricted']
    assert not sample.config.exists()


def test_lookup_failure_is_not_absence(sample, monkeypatch):
    def missing(platform):
        raise OSError('sensitive location')

    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', missing)
    assert check.board_store_lines(sample.env) == ['store ignored: location unavailable']
    assert 'store: untrusted (location unavailable)' in check.store_check_lines(sample.env)
