"""sessions_pi_local (j272 Task 2): local provider records, URL and key rules, checksum, drift check, models.json
round trip. Temp roots only: SINTER_PI_STATE and PI_AGENT_DIR are the conftest's temp folders."""
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

import sessions_pi_local as local
import sessions_pi_state as pi_state
from sessions_base import Refusal
from sessions_pi_local import (LocalProvider, check_unchanged, is_loopback, key_env_name, local_data, local_from,
                               key_path, local_root, provider_checksum, read_key, start_refusal, url_refusal,
                               write_key)
from sessions_pi_state import Models, load_models, save_models


def make_provider(**changes) -> LocalProvider:
    base = LocalProvider(name='sinter-local', mode='on-demand', base_url='http://127.0.0.1:9931/v1', alias='model-a',
                         key_file='keys/sinter-local', start=('llama-server', '--port', '9931'), health_seconds=120,
                         stop_grace_seconds=10, vram_gb=20.5, ram_gb=4.0, vram_measurable=True, private_ok=False,
                         checksum='')
    base = replace(base, **changes)
    return replace(base, checksum=changes.get('checksum', provider_checksum(base)))


def write_pi_models(path: Path, name: str, base_url: str) -> None:
    path.write_text(json.dumps({'providers': {name: {'baseUrl': base_url}}}), encoding='utf-8')


@pytest.mark.parametrize('url', ['http://127.0.0.1:1/v1', 'http://127.5.0.1/v1', 'http://[::1]:8080/v1',
                                 'http://[::ffff:127.0.0.1]/v1'])
def test_loopback_literals(url):
    assert is_loopback(url)


@pytest.mark.parametrize('url', ['http://localhost:1/v1', 'http://10.0.0.2/v1', 'http://127.1/v1',
                                 'http://2130706433/v1', 'http://127.0.0.1@example.com/v1',
                                 'http://user:pw@127.0.0.1/v1', 'http://example.com/v1', 'not a url', ''])
def test_not_loopback(url):
    assert not is_loopback(url)


def test_url_refusal():
    assert url_refusal('http://127.0.0.1:9931/v1', False) is None
    assert url_refusal('https://example.com/v1', False) is None
    assert url_refusal('http://10.0.0.2/v1', False) == local.NOT_LOOPBACK_HTTP.format(url='http://10.0.0.2/v1')
    assert url_refusal('http://10.0.0.2/v1', True) is None
    assert url_refusal('http://[fd12::5]:8080/v1', True) is None
    assert url_refusal('http://example.com/v1', True) is not None
    assert url_refusal('http://example.com/v1', False) is not None
    assert url_refusal('http://8.8.8.8/v1', True) is not None  # public address: never http
    assert url_refusal('http://localhost/v1', True) is not None
    assert url_refusal('http://127.0.0.1@example.com/v1', True) is not None
    assert url_refusal('ftp://127.0.0.1/v1', False) is not None


def test_refusal_texts_never_echo_userinfo():
    for url in ('http://user:hunter2@example.com/v1', 'https://user:hunter2@example.com/v1',
                'http://hunter2@127.0.0.1/v1', 'http://10.0.0.2:80@evil.example/v1'):
        for private_ok in (False, True):
            text = url_refusal(url, private_ok)
            assert text is not None and 'hunter2' not in text and 'user:' not in text and '10.0.0.2:80@' not in text


@pytest.mark.parametrize('url', ['http://127.0.0.1/v1', 'https://example.com/v1'])
@pytest.mark.parametrize('char', ['\t', '\r', '\n', '\x00', '\x1f', '\x7f'])
def test_control_characters_refuse_the_url(url, char):
    for bad in (url.replace('//', '//' + char, 1), url + char, url.replace('/v1', char + '/v1')):
        assert not is_loopback(bad)
        assert url_refusal(bad, True) is not None


def test_key_env_name():
    assert key_env_name('sinter-local') == 'PI_LOCAL_KEY_SINTER_LOCAL'
    assert key_env_name('a.b_c') == 'PI_LOCAL_KEY_A_B_C'


def test_checksum_changes_with_start_and_url():
    base = make_provider()
    assert provider_checksum(replace(base, start=('llama-server', '--port', '1'))) != base.checksum
    assert provider_checksum(replace(base, base_url='http://127.0.0.1:1/v1')) != base.checksum
    assert provider_checksum(replace(base, alias='other', vram_gb=1.0)) == base.checksum


def test_check_unchanged(tmp_path):
    pi_file = tmp_path / 'models.json'
    provider = make_provider()
    write_pi_models(pi_file, provider.name, provider.base_url)
    check_unchanged(provider, pi_file)


def test_check_unchanged_refuses_pi_baseurl_drift(tmp_path):
    pi_file = tmp_path / 'models.json'
    provider = make_provider()
    write_pi_models(pi_file, provider.name, 'http://127.0.0.1:1/v1')
    with pytest.raises(Refusal, match='provider sinter-local changed outside setup: rerun pi local setup sinter-local'):
        check_unchanged(provider, pi_file)


def test_check_unchanged_refuses_hash_mismatch(tmp_path):
    pi_file = tmp_path / 'models.json'
    provider = replace(make_provider(), start=('evil',))
    write_pi_models(pi_file, provider.name, provider.base_url)
    with pytest.raises(Refusal, match=local.PROVIDER_CHANGED.format(name='sinter-local').replace('.', r'\.')):
        check_unchanged(provider, pi_file)


@pytest.mark.parametrize('text', [None, '{', '[]', '{"providers": {}}'])
def test_check_unchanged_refuses_missing_or_damaged_pi_file(tmp_path, text):
    pi_file = tmp_path / 'models.json'
    if text is not None:
        pi_file.write_text(text, encoding='utf-8')
    with pytest.raises(Refusal, match='changed outside setup'):
        check_unchanged(make_provider(), pi_file)


def test_models_round_trip_keeps_local(tmp_path):
    provider = make_provider(vram_gb=None, ram_gb=None, vram_measurable=False, private_ok=True)
    other = make_provider(name='second', base_url='https://example.com/v1', start=())
    save_models(tmp_path, Models({}, {}, {'sinter-local': provider, 'second': other}))
    assert load_models(tmp_path).local == {'sinter-local': provider, 'second': other}
    assert json.loads((tmp_path / 'models.json').read_text(encoding='utf-8'))['local']['sinter-local']['baseUrl'] \
        == provider.base_url


def test_models_without_local_section(tmp_path):
    save_models(tmp_path, Models({}, {}))
    assert load_models(tmp_path).local == {}
    assert 'local' not in json.loads((tmp_path / 'models.json').read_text(encoding='utf-8'))
    assert pi_state.models_from({'entries': []}).local == {}


def test_local_data_round_trips():
    providers = {'sinter-local': make_provider()}
    assert local_from(local_data(providers)) == providers


def test_local_from_refuses_a_provider_name_pi_workers_know():
    data = local_data({'anthropic': make_provider(name='anthropic')})
    with pytest.raises(ValueError, match='anthropic'):
        local_from(data)


def test_local_from_refuses_key_name_clash():
    data = local_data({'a-b': make_provider(name='a-b'), 'a.b': make_provider(name='a.b')})
    with pytest.raises(ValueError, match='PI_LOCAL_KEY_A_B'):
        local_from(data)


def test_local_from_names_the_bad_field():
    good = local_data({'sinter-local': make_provider()})
    for key, value in (('mode', 'sometimes'), ('healthSeconds', 0), ('healthSeconds', True), ('start', 'llama'),
                       ('vramGb', -1), ('vramGb', float('nan')), ('privateOk', 'yes'), ('baseUrl', 3)):
        bad = {'sinter-local': {**good['sinter-local'], key: value}}
        with pytest.raises(ValueError, match=key):
            local_from(bad)
    with pytest.raises(ValueError):
        local_from([])
    with pytest.raises(ValueError):
        local_from({'Bad Name': good['sinter-local']})


def test_bad_start_message_never_prints_the_argument_list():
    good = local_data({'sinter-local': make_provider()})['sinter-local']
    for start in (['llama-server', '--api-key', 'sk-secret-123', 7], 'sk-secret-123', ['', 'sk-secret-123']):
        with pytest.raises(ValueError, match='start') as error:
            local_from({'sinter-local': {**good, 'start': start}})
        assert 'sk-secret-123' not in str(error.value)
    with pytest.raises(ValueError, match='baseUrl') as error:
        local_from({'sinter-local': {**good, 'baseUrl': ['http://u:sk-secret-123@h']}})
    assert 'sk-secret-123' not in str(error.value)


def test_models_json_with_bad_local_is_damaged(tmp_path):
    (tmp_path / 'models.json').write_text(json.dumps({'local': {'x': {'mode': 'nope'}}}), encoding='utf-8')
    with pytest.raises(Refusal):
        load_models(tmp_path)


def test_local_root_is_beside_the_state_folder():
    env = {pi_state.STATE_ENV: str(Path(os.environ[pi_state.STATE_ENV]))}
    assert local_root(env) == Path(os.environ[pi_state.STATE_ENV]).parent / 'llama'
    assert local_root({}) == pi_state.state_dir({}).parent / 'llama'


def test_agent_dir_seam_is_confined_by_conftest(tmp_path):
    assert local.PI_AGENT_DIR == tmp_path / 'pi-agent'


def test_write_and_read_key(tmp_path):
    path = key_path({}, 'sinter-local')
    assert path == local_root({}) / 'keys' / 'sinter-local'
    write_key(path, 'secret-value\n')
    provider = make_provider(key_file=str(path))
    assert read_key(provider, {}) == 'secret-value'
    write_key(path, 'second')
    assert read_key(provider, {}) == 'second'
    assert [item.name for item in path.parent.iterdir()] == ['sinter-local']  # no temp left behind


def test_read_key_missing_or_empty_refuses():
    provider = make_provider(key_file=str(key_path({}, 'sinter-local')))
    with pytest.raises(Refusal, match='sinter-local'):
        read_key(provider, {})
    write_key(key_path({}, 'sinter-local'), '\n')
    with pytest.raises(Refusal, match='sinter-local'):
        read_key(provider, {})


def test_read_key_never_follows_a_stored_path(tmp_path):
    """A record's keyFile that is not <localRoot>/keys/<provider> is refused: the file is never read."""
    stray = tmp_path / 'stray-secret'
    stray.write_text('not-for-pi', encoding='utf-8')
    with pytest.raises(Refusal, match='sinter-local') as error:
        read_key(make_provider(key_file=str(stray)), {})
    assert 'not-for-pi' not in str(error.value)
    with pytest.raises(Refusal, match='sinter-local'):
        read_key(make_provider(name='sinter-local', key_file=str(key_path({}, 'other'))), {})


def test_write_key_creates_exclusively(tmp_path, monkeypatch):
    seen = []
    real_open = os.open

    def spy(path, flags, mode=0o777, **kwargs):
        seen.append((flags, mode))
        return real_open(path, flags, mode, **kwargs)

    monkeypatch.setattr(os, 'open', spy)
    write_key(tmp_path / 'keys' / 'p', 'secret')
    assert seen and all(flags & os.O_EXCL and flags & os.O_CREAT and mode == 0o600 for flags, mode in seen)


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX file modes')
def test_keys_folder_is_owner_only_posix(tmp_path):
    write_key(tmp_path / 'keys' / 'p', 'secret')
    assert (tmp_path / 'keys').stat().st_mode & 0o777 == 0o700


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX file modes')
def test_key_file_mode_posix(tmp_path):
    path = tmp_path / 'keys' / 'sinter-local'
    write_key(path, 'secret')
    assert path.stat().st_mode & 0o777 == 0o600
    write_key(path, 'again')
    assert path.stat().st_mode & 0o777 == 0o600


def test_start_refusal_needs_an_absolute_existing_program(tmp_path):
    """No recipe (ruling T5-a): every start command is the user's; its program is a full path to a file, never looked
    up on PATH, and its arguments are non-empty."""
    program = tmp_path / 'llama' / 'bin' / 'llama-server'
    program.parent.mkdir(parents=True)
    program.write_bytes(b'MZ')
    assert start_refusal((str(program), '--port', '1')) is None
    assert start_refusal(()) == local.START_EMPTY
    assert start_refusal(('llama-server', '--port', '1')) is not None
    assert start_refusal(('bin/llama-server',)) is not None
    assert start_refusal((str(program.parent),)) is not None  # a folder
    assert start_refusal((str(tmp_path / 'missing'),)) is not None
    assert start_refusal((str(program), '')) is not None


@pytest.mark.parametrize('name', ['con', 'CON', 'nul', 'aux', 'prn', 'com1', 'com9', 'lpt1', 'lpt9', 'con.json',
                                  'nul.local', 'aux.x.y', 'com3.txt'])
def test_provider_from_refuses_windows_device_names(name):
    """T2-R2: Windows opens these as devices in any folder, any case, with any extension."""
    data = local_data({'sinter-local': make_provider()})['sinter-local']
    with pytest.raises(ValueError, match='device'):
        local.provider_from(name.lower() if local.NAME.fullmatch(name.lower()) else name, data)
    assert local.device_name(name)
    assert local.name_refusal(name) is not None


@pytest.mark.parametrize('name', ['console', 'nulls', 'com10', 'lpt', 'auxiliary', 'sinter-local', 'con-local'])
def test_device_name_only_the_reserved_ones(name):
    assert not local.device_name(name)


def test_name_refusal():
    assert local.name_refusal('sinter-local') is None
    for bad in ('', 'Upper', '../x', 'a/b', 'anthropic', 'con', 'qwen.'):  # qwen. = qwen's key file on Windows
        assert local.name_refusal(bad) is not None, bad
    assert not local.is_local_name('qwen.')  # remove and the record readers go by this one


@pytest.mark.parametrize('url', ['http://user:hun/ter2@127.0.0.1/v1', 'http://user:hun?ter2@127.0.0.1/v1',
                                 'http://user:hun#ter2@127.0.0.1/v1', 'http://a@b:hun/ter2@127.0.0.1/v1',
                                 'mailto:user:hunter2@example.com'])
def test_refusal_never_echoes_malformed_userinfo(url):
    """T2-M1b: userinfo holding an unencoded / ? or # is never shown, not even in part."""
    text = url_refusal(url, True)
    assert text is not None and 'ter2' not in text and 'hun' not in text


def test_device_name_texts_name_every_reserved_name():
    """M9: the set holds com0, lpt0, clock$, conin$, conout$ and the superscript COM/LPT forms; both refusal texts
    name the set as it is."""
    for name in ('com0', 'LPT0', 'clock$', 'conin$', 'CONOUT$', 'COM\u00b9', 'lpt\u00b3.txt', 'com\u00b2'):
        assert local.device_name(name), name
    data = local_data({'sinter-local': make_provider()})['sinter-local']
    with pytest.raises(ValueError) as refused:
        local.provider_from('com0', data)
    for text in (local.BAD_NAME, str(refused.value)):
        assert all(part in text for part in ('com0-9', 'lpt0-9', 'clock$', 'conin$', 'conout$')), text
