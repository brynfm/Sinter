"""`trust remove identity:<hex>` (j299 T9): an orphan identity (sessions.py check lists it) dropped by its key's
prefix, 12 to 64 lowercase hex, one store entry only. Split from test_trust_cli.py (past 800 lines); its helpers and
its autouse win32 seams. Confined: store under tmp_path, ELEVATE as helper.py, no git."""
import json

import pytest

import outside_hook_privacy as privacy
import outside_hook_store as store_reader
import sessions_trust_floor as floor
from test_trust_cli import applying_helper, box_fields, main, on_windows_seams, pi_entry, stored  # noqa: F401
from test_trust_floor import machine_store


@pytest.fixture(autouse=True)
def no_repo(monkeypatch):
    monkeypatch.setattr(floor, 'here', lambda: [])  # the trust verb's repo lookup runs git: no repo here


def test_trust_remove_by_identity_prefix(monkeypatch, tmp_path, capsys):
    pi_entry('http://127.0.0.1:8080/v1')
    gone = box_fields()._replace(base_url='http://127.0.0.1:9999/v1')
    kept = box_fields()._replace(base_url='http://127.0.0.1:9998/v1')
    key = privacy.identity_of(gone)
    twin = key[:12] + ('1' if key[12] == '0' else '0') * 52  # same 12 hex, another key; the store never reads it
    entry = next(iter(stored(gone, 'org', 'local:gone').values()))
    store = machine_store(monkeypatch, tmp_path, trust=[stored(gone, 'org', 'local:gone'), stored(kept, 'org', 'pi:other'),
                                                        {twin: entry}])
    batches = applying_helper(monkeypatch, store)
    other = 'f' * 12 if not key.startswith('f' * 12) else 'e' * 12
    for words, why in (
            (['remove', f'identity:{key[:11]}'], '12 to 64 lowercase hex'),
            (['remove', f'identity:{key[:12].upper()}'], '12 to 64 lowercase hex'),
            (['remove', f'identity:{key}0'], '12 to 64 lowercase hex'),
            (['remove', f'identity:{other}'], 'no store entry has it'),
            (['remove', f'identity:{key[:12]}'], '2 store entries start with it: give more hex'),
            (['remove', f'identity:{twin}'], 'the store cannot read this entry'),  # held, grants nothing
            (['set', f'identity:{key}', 'org'], 'takes remove only')):
        code, said = main(capsys, 'trust', *words)
        assert code != 0 and why in said, (words, said)
    assert batches == []
    code, said = main(capsys, 'trust', 'remove', f'identity:{key[:13]}')
    assert code == 0, said
    assert [(change['kind'], change['identity'], change['label'], change['old']) for change in batches[0]] == \
        [('trust-remove', key, 'local:gone', 'org')]
    held = json.loads((store / 'trust.json').read_text(encoding='utf-8'))['destinations']
    assert sorted(held) == sorted([privacy.identity_of(kept), twin])
    assert store_reader.open_store(store, 'win32').trust_for_identity(key) == 'open'
