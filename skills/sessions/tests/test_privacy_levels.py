"""Privacy levels (j277 T2; spec S1-S3, plan P1, P2, P10, P14): marks, floors, the store view, destination fields."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import outside_hook_honour as honour
import outside_hook_privacy as privacy
from sessions_privacy_paths import _disk_case
from outside_hook_privacy import Floor, NoTrustedStore, level_of, matches

pytestmark = pytest.mark.usefixtures('privacy_git')

SKILL = Path(__file__).resolve().parent.parent / 'skill'


class FakeStore:
    """A trusted store whose floors are keyed by real, case-normalised root paths."""

    def __init__(self, floors=None, trusted=True):
        self.trusted = trusted
        self.reason = None if trusted else 'absent'
        self.floors = {_key(root): Floor(dict(marks)) for root, marks in (floors or {}).items()}

    def trust_for_fields(self, fields):
        return 'open'

    def rule_for(self, level):
        return 'machine'

    def floor_for_root(self, root):
        return self.floors.get(_key(root))


def _key(root):
    return os.path.normcase(os.path.realpath(str(root)))


def _config(root, entries, **extra):
    (root / '.claude').mkdir(parents=True, exist_ok=True)
    private = [{'path': path, 'level': level} if level is not None else {'path': path} for path, level in entries]
    (root / privacy.CONFIG).write_text(json.dumps({'version': 1, 'private': private, **extra}), encoding='utf-8')
    return root


def _not_honoured(monkeypatch):
    """j325 T5: a present store is judged; here its honour check cannot read the folder, so `untrusted` (S4)."""
    def unreadable(path):
        raise OSError(5, 'Access is denied')
    monkeypatch.setattr(honour, 'ATTRIBUTES_OF', unreadable)


def _file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('x', encoding='utf-8')
    return path


def test_file_mark_inside_restricted_folder_is_restricted(tmp_path):
    root = _config(tmp_path / 'proj', [('/private/', 'restricted'), ('/private/a.xlsx', 'own')])
    store = FakeStore({root: {'/private/': 'restricted', '/private/a.xlsx': 'own'}})
    assert level_of(_file(root / 'private' / 'a.xlsx'), store) == 'restricted'


def test_folder_and_glob_in_two_projects_highest(tmp_path):
    workspace = _config(tmp_path / 'ws', [('*.xlsx', 'personal')])
    inner = _config(workspace / 'repo', [('/data/', 'own')])
    store = FakeStore({workspace: {'*.xlsx': 'personal'}, inner: {'/data/': 'own'}})
    assert level_of(_file(inner / 'data' / 't.xlsx'), store) == 'personal'
    assert level_of(_file(inner / 'data' / 't.csv'), store) == 'own'


def test_unconfirmed_own_counts_restricted(tmp_path):
    root = _config(tmp_path / 'proj', [('/data/', 'own')])
    assert level_of(_file(root / 'data' / 'x.csv'), FakeStore({root: {}})) == 'restricted'
    assert level_of(root / 'data' / 'x.csv', FakeStore()) == 'restricted'


def test_confirmed_own_is_own(tmp_path):
    root = _config(tmp_path / 'proj', [('/data/', 'own')])
    assert level_of(_file(root / 'data' / 'x.csv'), FakeStore({root: {'/data/': 'own'}})) == 'own'


def test_no_store_every_mark_restricted(tmp_path):
    root = _config(tmp_path / 'proj', [('/data/', 'own'), ('*.txt', 'personal')])
    store = NoTrustedStore('absent')
    assert level_of(_file(root / 'data' / 'x.csv'), store) == 'restricted'
    assert level_of(_file(root / 'notes.txt'), store) == 'restricted'
    assert store.trusted is False and store.reason == 'absent'
    assert store.trust_for_fields(None) == 'open' and store.rule_for('own') == 'machine'
    assert store.floor_for_root(root) is None


def test_folder_argument_takes_marks_below(tmp_path):
    root = _config(tmp_path / 'proj', [('/private/', 'own'), ('/private/clients/', 'restricted')])
    _file(root / 'private' / 'clients' / 'x.txt')
    _file(root / 'private' / 'other.txt')
    store = FakeStore({root: {'/private/': 'own', '/private/clients/': 'restricted'}})
    assert level_of(root / 'private', store) == 'restricted'
    assert level_of(root / 'private' / 'other.txt', store) == 'own'


def test_folder_argument_reads_nested_project_config(tmp_path):
    workspace = tmp_path / 'ws'
    app = _config(workspace / 'app', [('/data/', 'restricted')])
    _file(app / 'data' / 'f.csv')
    assert level_of(workspace, FakeStore({app: {'/data/': 'restricted'}})) == 'restricted'
    hidden = tmp_path / 'ws2'
    _file(_config(hidden / '.git' / 'modules' / 'x', [('/data/', 'restricted')]) / 'data' / 'f.csv')
    assert level_of(hidden, NoTrustedStore('absent')) is None


def _link(link, target):
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    except (ImportError, AttributeError, OSError):
        pytest.skip('the OS refuses both a symlink and a junction here')


def test_a_mark_covers_a_name_in_either_unicode_form(tmp_path):
    # Fault: the mark holds one form of an accented letter, the file's name the other, and the file reads as unmarked.
    one, two = 'caf\u00e9', 'cafe\u0301'
    for mark, name in ((one, two), (two, one)):
        assert all(matches(f'/{mark}/', f'{name}/s.txt', fold) for fold in (False, True))
        assert matches('/caf?/', f'{name}/s.txt', False)
    assert matches('/caf??/', f'{two}/s.txt', False) and matches('/cafe*/', f'{two}/s.txt', True)  # as git counts them
    root = _config(tmp_path / 'proj', [(f'/{two}/', 'personal')])
    _file(root / one / 's.txt')
    assert _disk_case(str(root), f'{two}/s.txt') == f'{one}/s.txt'  # the rule holds the name as listed
    assert level_of(root / one / 's.txt', FakeStore({root: {f'/{one}/': 'personal'}})) == 'personal'


def test_link_under_own_to_restricted_target_is_restricted(tmp_path):
    root = _config(tmp_path / 'proj', [('/own/', 'own'), ('/secret/', 'restricted')])
    _file(root / 'secret' / 's.txt')
    (root / 'own').mkdir()
    _link(root / 'own' / 'link', root / 'secret')
    store = FakeStore({root: {'/own/': 'own', '/secret/': 'restricted'}})
    assert level_of(root / 'own' / 'link' / 's.txt', store) == 'restricted'
    assert level_of(root / 'own' / 'link', store) == 'restricted'
    assert level_of(root / 'own', store) == 'restricted'


def test_unknown_level_value_is_restricted(tmp_path):
    for raw in ('Own', 'public', None, 3, ['own']):
        assert privacy.level_value(raw) == 'restricted'
    assert [privacy.level_value(level) for level in privacy.LEVELS] == ['own', 'personal', 'restricted']
    root = _config(tmp_path / 'proj', [('/a/', 'Own'), ('/b/', 'public'), ('/c/', None)])
    store = FakeStore({root: {'/a/': 'own', '/b/': 'own', '/c/': 'own'}})
    for folder in ('a', 'b', 'c'):
        assert level_of(_file(root / folder / 'x.txt'), store) == 'restricted'


def test_floor_wins_over_edited_config(tmp_path):
    lowered = _config(tmp_path / 'lowered', [('/data/', 'own')])
    assert level_of(_file(lowered / 'data' / 'x'), FakeStore({lowered: {'/data/': 'restricted'}})) == 'restricted'
    deleted = _config(tmp_path / 'deleted', [])
    assert level_of(_file(deleted / 'data' / 'x'), FakeStore({deleted: {'/data/': 'personal'}})) == 'personal'


def test_unmarked_path_is_none(tmp_path):
    root = _config(tmp_path / 'proj', [('/data/', 'restricted')])
    assert level_of(_file(root / 'other' / 'x.txt'), NoTrustedStore('absent')) is None
    assert level_of(_file(tmp_path / 'plain' / 'x.txt'), FakeStore()) is None


def test_glob_rules():
    assert matches('*.xlsx', 'a/b/c.xlsx', False)
    assert matches('data/*.csv', 'data/x.csv', False)
    assert not matches('data/*.csv', 'sub/data/x.csv', False)
    assert matches('private/', 'private/a/b', False)
    assert matches('/private/', 'private', False)
    assert not matches('/private/', 'sub/private/a', False)
    assert not matches('a*b', 'a/b', False)
    assert not matches('/x*.csv', 'x/y.csv', False)
    assert matches('**/x', 'x', False) and matches('**/x', 'a/b/x', False)
    assert matches('a/**/b', 'a/b', False) and matches('a/**/b', 'a/c/d/b', False)
    assert matches('/data/**', 'data/q/r', False) and not matches('/data/**', 'data', False)
    assert matches('?.csv', 'q.csv', False) and not matches('?.csv', 'qq.csv', False)
    assert matches('[ab].txt', 'x/a.txt', False) and not matches('[!ab].txt', 'a.txt', False)
    assert not matches('*.XLSX', 'c.xlsx', False) and matches('*.XLSX', 'C.xlsx', True)
    assert matches('**', 'anything/at/all', False)
    # a pattern covers the whole name it names, never a longer name that starts like it (j277 T5 review I1)
    assert not matches('/reports/', 'reports-old/x', False) and not matches('temp/', 'templates/x', False)
    assert not matches('.env', '.envrc', False) and not matches('tests/fixtures', 'tests/fixtures2/id_rsa', False)


def test_store_root_ignores_env_redirect(tmp_path, monkeypatch):
    real_program_data = tmp_path / 'program-data'
    (real_program_data / 'sinter').mkdir(parents=True)
    monkeypatch.setattr(privacy, 'KNOWN_FOLDER', lambda folder: real_program_data)
    before = {platform: privacy.store_root(platform) for platform in ('win32', 'darwin', 'linux')}
    redirect = tmp_path / 'redirect'
    redirect.mkdir()
    for name in ('ProgramData', 'ALLUSERSPROFILE', 'HOME', 'USERPROFILE', 'XDG_CONFIG_HOME'):
        monkeypatch.setenv(name, str(redirect))
    after = {platform: privacy.store_root(platform) for platform in ('win32', 'darwin', 'linux')}
    assert before == after == {'win32': real_program_data / 'sinter',
                               'darwin': Path('/Library/Application Support/sinter'), 'linux': Path('/etc/sinter')}
    _not_honoured(monkeypatch)
    assert privacy.open_store_view(privacy.store_root('win32'), 'win32').reason == 'untrusted'
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', privacy.store_root)
    assert privacy.current_store('win32').reason == 'untrusted'


def test_store_present_not_honoured_is_untrusted(tmp_path, monkeypatch):
    _not_honoured(monkeypatch)
    absent = privacy.open_store_view(tmp_path / 'none', 'win32')
    assert (absent.trusted, absent.reason) == (False, 'absent')
    (tmp_path / 'store').mkdir()
    present = privacy.open_store_view(tmp_path / 'store', 'win32')
    assert (present.trusted, present.reason) == (False, 'untrusted')
    assert privacy.current_store().reason == 'absent'  # conftest: the store root is an absent temp folder


def test_known_folder_failure_is_unjudged(monkeypatch):
    def fail(folder):
        raise OSError('no known folder')

    monkeypatch.setattr(privacy, 'KNOWN_FOLDER', fail)
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', privacy.store_root)
    view = privacy.current_store('win32')
    assert (view.trusted, view.reason) == (False, 'unjudged')


def _short_name(path):
    import ctypes
    size = ctypes.windll.kernel32.GetShortPathNameW(str(path), None, 0)
    buffer = ctypes.create_unicode_buffer(size)
    ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, size)
    return buffer.value


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows folds case and 8.3 names')
def test_level_case_and_short_name_folded_windows(tmp_path):
    root = _config(tmp_path / 'ProjectWithALongFolderName', [('/Data/', 'restricted')])
    target = _file(root / 'data' / 'x.csv')
    store = NoTrustedStore('absent')
    assert level_of(Path(str(target).upper()), store) == 'restricted'
    short = _short_name(root)
    if os.path.basename(short).casefold() == root.name.casefold():
        pytest.skip('8.3 names are off on this volume')
    assert level_of(Path(short) / 'DATA' / 'X.CSV', store) == 'restricted'


def test_unreadable_config_counts_root_restricted(tmp_path):
    broken = tmp_path / 'broken'
    (broken / '.claude').mkdir(parents=True)
    (broken / privacy.CONFIG).write_bytes(b'{not json')
    with pytest.raises(privacy.ConfigUnreadable):
        privacy.read_config(broken)
    assert level_of(_file(broken / 'any' / 'x.txt'), FakeStore({broken: {}})) == 'restricted'
    folder = tmp_path / 'folder'
    (folder / privacy.CONFIG).mkdir(parents=True)
    assert level_of(_file(folder / 'x.txt'), NoTrustedStore('absent')) == 'restricted'
    assert privacy.read_config(tmp_path / 'nothing') is None
    bad_range = _config(tmp_path / 'range', [('[z-a].txt', 'own')])  # review I1: a pattern that does not compile
    assert level_of(_file(bad_range / 'x' / 'b.txt'), FakeStore({bad_range: {'[z-a].txt': 'own'}})) == 'restricted'
    folded_range = _config(tmp_path / 'folded', [('[Z-a].txt', 'own')])  # compiles, but not once case-folded
    assert level_of(_file(folded_range / 'b.txt'), NoTrustedStore('absent'), platform='win32') == 'restricted'
    bad_floor = _config(tmp_path / 'floor', [])
    assert level_of(_file(bad_floor / 'b.txt'), FakeStore({bad_floor: {'[z-a]': 'own'}})) == 'restricted'


def test_pattern_with_backslash_or_dot_segment_counts_root_restricted(tmp_path):
    """Review M1, R1 N1 (empty middle name): a pattern no `/`-relative path can match would lower its files to the
    enclosing mark."""
    for index, odd in enumerate(('proj\\secret\\', './proj/secret/', 'proj/../proj/secret/', '.', 'proj//secret/')):
        root = _config(tmp_path / f'r{index}', [('/proj/', 'own'), (odd, 'restricted')])
        with pytest.raises(privacy.ConfigUnreadable):
            privacy.marks_at(root)
        store = FakeStore({root: {'/proj/': 'own', odd: 'restricted'}})
        assert level_of(_file(root / 'proj' / 'secret' / 's.txt'), store) == 'restricted', odd


def test_slashless_mark_covers_folder_contents_at_any_depth(tmp_path):
    """Review M2 ruling: gitignore cover-below for any pattern that matches a folder (S3: None would be restricted)."""
    assert matches('data', 'sub/data/x.txt', False)
    root = _config(tmp_path / 'proj', [('data', 'own')])
    assert level_of(_file(root / 'sub' / 'data' / 'x.txt'), FakeStore({root: {'data': 'own'}})) == 'own'


def test_level_case_folded_darwin(tmp_path):
    """Review I2: macOS volumes ignore case and realpath keeps the caller's, so darwin folds like win32."""
    root = _config(tmp_path / 'proj', [('/data/', 'restricted')])
    target = _file(root / 'DATA' / 'x.csv')
    assert level_of(target, NoTrustedStore('absent'), platform='darwin') == 'restricted'
    confirmed = _config(tmp_path / 'confirmed', [('/data/', 'own')])
    store = FakeStore({confirmed: {'/DATA/': 'own'}})
    assert level_of(_file(confirmed / 'DATA' / 'x.csv'), store, platform='darwin') == 'own'


def test_folder_outside_projects_counts_loose_files_restricted(tmp_path):
    """Review I3: a folder under no project config holding a file outside every nested project = restricted (S3)."""
    stuff = tmp_path / 'stuff'
    app = _config(stuff / 'app', [('/data/', 'own')])
    _file(app / 'data' / 'a.csv')
    (stuff / 'empty').mkdir()
    store = FakeStore({app: {'/data/': 'own'}})
    assert level_of(stuff, store) == 'own'
    _file(stuff / 'clients.xlsx')
    assert level_of(stuff, store) == 'restricted'


def test_nested_config_stat_error_counts_present(tmp_path, monkeypatch):
    """Review M3: a nested privacy.json a stat cannot see (POSIX `.claude` without execute) is never skipped."""
    root = _config(tmp_path / 'proj', [])
    sub = _config(root / 'sub', [('/data/', 'restricted')])
    _file(sub / 'data' / 'f.csv')
    hidden = os.path.normcase(os.path.normpath(str(sub / privacy.CONFIG)))
    real_lexists, real_lstat = os.path.lexists, os.lstat

    def is_hidden(path):
        return os.path.normcase(os.path.normpath(os.fspath(path))) == hidden

    def lstat(path, *args, **kwargs):
        if is_hidden(path):
            raise PermissionError(13, 'Permission denied')
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os.path, 'lexists', lambda path: False if is_hidden(path) else real_lexists(path))
    monkeypatch.setattr(os, 'lstat', lstat)
    assert level_of(root, FakeStore({root: {}, sub: {'/data/': 'own'}})) == 'restricted'


def test_class_pattern_warns_nothing():
    """Review M5: `[[:alpha:]]` must not reach `re` as a nested set (FutureWarning on a hook's stderr)."""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        matches('[[:alpha:]]m5', 'a/[m5', False)
        matches('[a&&b]m5', 'x', False)


def _models(provider_entry):
    return {'providers': {'lab': provider_entry}}


def test_destination_fields_differ_by_billing():
    key = privacy.DestinationFields('pi', 'openai', 'https://example.org', 'api', (), 'same-account')
    plan = key._replace(billing='plan')
    assert key.billing == 'key' and key != plan
    assert key.account == plan.account == 'same-account'


@pytest.mark.parametrize('bad', ['unknown', 'other', '', 'KEY', 'plan ', False, 1, [], {}, None])
def test_invalid_billing_never_valid(bad):
    assert privacy.valid_billing(bad) is False
    assert privacy.valid_billing('key') and privacy.valid_billing('plan')


def test_resolve_fields_model_override_wins():
    models = _models({'baseUrl': 'http://127.0.0.1:8080/v1', 'api': 'openai-completions', 'apiKey': 'K',
                      'models': [{'id': 'm1', 'baseUrl': 'https://far.example.com/v1', 'api': 'other', 'name': 'M'},
                                 {'id': 'm2'}]})
    fields, model_file = privacy.resolve_fields('lab', 'm1', models)
    assert (fields.harness, fields.provider, fields.base_url, fields.api, fields.account) == (
        'pi', 'lab', 'https://far.example.com/v1', 'other', None)
    entry = model_file['providers']['lab']
    assert list(model_file['providers']) == ['lab']
    assert (entry['baseUrl'], entry['api'], entry['apiKey']) == ('https://far.example.com/v1', 'other', 'K')
    assert entry['models'] == [{'id': 'm1', 'name': 'M'}]
    assert models['providers']['lab']['models'][0]['baseUrl'] == 'https://far.example.com/v1'  # input untouched


def test_resolve_fields_missing_model_refused():
    models = _models({'baseUrl': 'http://127.0.0.1:8080/v1', 'models': [{'id': 'm1'}]})
    with pytest.raises(privacy.ResolveRefused):
        privacy.resolve_fields('lab', 'absent-model', models)
    with pytest.raises(privacy.ResolveRefused):
        privacy.resolve_fields('nobody', 'm1', models)
    with pytest.raises(privacy.ResolveRefused):
        privacy.resolve_fields('lab', 'm1', {'providers': []})


def test_non_routing_header_dropped(monkeypatch):
    models = _models({'baseUrl': 'http://h/v1', 'headers': {'X-Route': 'eu', 'X-Trace': 't'},
                      'models': [{'id': 'm1'}]})
    fields, _ = privacy.resolve_fields('lab', 'm1', models)
    assert fields.headers == ()
    monkeypatch.setattr(privacy, 'ROUTING_HEADERS', frozenset({'x-route'}))
    fields, _ = privacy.resolve_fields('lab', 'm1', models)
    assert fields.headers == (('x-route', 'eu'),)


def test_model_file_dict_keeps_provider_headers_verbatim():
    models = _models({'baseUrl': 'http://h/v1', 'headers': {'X-Api-Key': '$KEY', 'X-Route': 'eu'},
                      'models': [{'id': 'm1', 'headers': {'x-route': 'us', 'X-Extra': '1'}}]})
    _, model_file = privacy.resolve_fields('lab', 'm1', models)
    entry = model_file['providers']['lab']
    assert entry['headers'] == {'X-Api-Key': '$KEY', 'x-route': 'us', 'X-Extra': '1'}
    assert 'headers' not in entry['models'][0]


def test_credential_header_dropped_even_if_listed(monkeypatch):
    monkeypatch.setattr(privacy, 'ROUTING_HEADERS', frozenset({'x-api-key'}))
    models = _models({'baseUrl': 'http://h/v1', 'headers': {'X-API-Key': 'secret'}, 'models': [{'id': 'm1'}]})
    fields, _ = privacy.resolve_fields('lab', 'm1', models)
    assert fields.headers == ()
    for name in ('Authorization', 'proxy-authorization', 'Cookie', 'api-key', 'X-Session-Id', 'x-signature',
                 'X-Bearer', 'my-PWD', 'x-credential', 'x-passphrase', 'X-Token'):
        assert privacy.is_credential_header(name), name
    assert not privacy.is_credential_header('x-route')


def test_canonical_url_forms():
    assert privacy.canonical_url('HTTP://LocalHost:8080/v1/') == 'http://localhost:8080/v1'
    assert privacy.canonical_url('https://API.example.com') == 'https://api.example.com:443'
    assert privacy.canonical_url('http://api.example.com/') == 'http://api.example.com:80'
    assert privacy.canonical_url('http://[::1]/v1') == 'http://[::1]:80/v1'
    assert privacy.canonical_url('http://user:pw@Host:9/v1') == 'http://host:9/v1'
    assert privacy.canonical_url('http://h:80/v1') == privacy.canonical_url('http://h/v1/')
    for broken in ('https://h:99999', 'https://h:abc', 'http://[::1/'):  # review M4
        with pytest.raises(privacy.ResolveRefused):
            privacy.canonical_url(broken)


def test_module_imports_no_sessions():
    code = ('import sys; sys.path.insert(0, sys.argv[1]); import outside_hook_privacy; '
            'print(sorted(m for m in sys.modules if m == "sessions" or m.startswith("sessions_")))')
    ran = subprocess.run([sys.executable, '-I', '-c', code, str(SKILL)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == '[]'
