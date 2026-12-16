"""j325 S1 T6: the store change file, the console text both helpers print, the helper choice (R19), the elevated launch
(ELEVATE is a fake in every test: conftest refuses the real one) and the kit bootstrap (run unelevated on tmp files)."""
import ast
import base64
import hashlib
import json
import ntpath
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import outside_hook_privacy as privacy
import outside_hook_store as store_reader
import sessions_trust_change as change_module
from store_vectors import VECTORS, vectors

WINDOWS, SYSTEM = 'C:\\Windows', 'C:\\Windows\\System32'
POWERSHELL = 'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe'
RULE = {'kind': 'rule', 'level': 'personal', 'old': None, 'new': 'org'}
FAKE_SHA = 'ab' * 32
LOCAL = privacy.DestinationFields('pi', 'local-llama', 'http://127.0.0.1:8080/v1', 'openai-completions',
                                  (('openai-organization', 'org-a'), ('openai-project', 'proj-b')), 'acct-c',
                                  (('http', 'http://proxy-one.example:3128'), ('https', 'http://proxy-two.example:8080')),
                                  ('C:\\llama\\server.exe', '--port', '8080'), True)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file(changes) -> dict:
    return {'schema': change_module.SCHEMA, 'changes': changes}


def _floor(path='docs/', old=None, new='own', project='git:' + 'a' * 40, root='C:\\Dev\\example') -> dict:
    return {'kind': 'floor', 'project': project, 'root': root, 'path': path, 'old': old, 'new': new}


def _load(folder: Path) -> object:
    return change_module.load_json((folder / 'change.json').read_text(encoding='utf-8'))


# --- validation -------------------------------------------------------------------------------------------------------

def test_vectors_validate():
    nested = False
    for folder in vectors('valid') + vectors('stale'):
        for change in change_module.validate_change(_load(folder)):
            fields = change.get('fields')
            if fields and any(len(fields[key]) == 1 for key in ('headers', 'proxy')) and \
                    any(isinstance(pair, list) for pair in fields['headers'] + fields['proxy']):
                nested = True
    assert nested, 'one vector carries nested fields with a one-element list'


@pytest.mark.parametrize('folder', vectors('bad'), ids=lambda path: path.name)
def test_bad_vectors_name_their_field(folder):
    reason = (folder / 'reason.txt').read_text(encoding='ascii').strip()
    with pytest.raises(ValueError) as refused:
        change_module.validate_change(_load(folder))
    assert reason in str(refused.value)


@pytest.mark.parametrize('name, escape', [('label_escape', '\\u001b'), ('label_carriage_return', '\\r'),
                                          ('label_bidi_override', '\\u202e'), ('path_line_separator', '\\u2028')])
def test_control_characters_refused(name, escape):
    text = (VECTORS / 'bad' / name / 'change.json').read_text(encoding='ascii')
    assert escape in text  # written as a JSON escape: the file itself is plain ASCII
    with pytest.raises(ValueError, match=r'character U\+'):
        change_module.validate_change(json.loads(text))
    for character in ('\x1b', '\r', '\u202e', '\u2028', '\u200b', '\ue000'):
        for where, change in (('root', _floor(root='C:\\Dev\\x' + character)),
                              ('path', _floor(path='docs' + character))):
            with pytest.raises(ValueError, match=rf'changes\[0\]\.{where}: character'):
                change_module.validate_change(_file([change]))
        trust = change_module.trust_change(LOCAL._replace(start=('server' + character,)), 'Local', None, 'org')
        with pytest.raises(ValueError, match=r'changes\[0\]\.fields\.start\[0\]: character'):
            change_module.validate_change(_file([trust]))


def test_unicode_path_accepted_printed_escaped():
    path = 'Aangifte \u00e9\u00e9n.pdf'
    checked = change_module.validate_change(_file([_floor(path=path)]))
    assert checked[0]['path'] == path
    lines = change_module.render_lines(checked)
    assert any('floor "Aangifte \\u00e9\\u00e9n.pdf": (unconfirmed) -> own' in line for line in lines)
    assert all(line.isascii() for line in lines)


def test_root_and_field_strings_capped():
    def checked(change):
        return change_module.validate_change(_file([change]))[0]
    assert checked(_floor(root='/' + 'r' * 4095))['root'] == '/' + 'r' * 4095
    for too_long in ('/' + 'r' * 4096, '/' + 'r' * 4094 + '\U0001f600'):  # UTF-16 units
        with pytest.raises(ValueError, match=r'changes\[0\]\.root: longer than 4096'):
            checked(_floor(root=too_long))
    with pytest.raises(ValueError, match=r'changes\[0\]\.new\[0\]: longer than 4096'):
        checked({'kind': 'floor-root', 'project': 'git:' + 'a' * 40, 'old': None, 'new': ['/' + 'r' * 4096]})
    assert checked(change_module.trust_change(LOCAL._replace(start=('s' * 2048,)), 'Local', None, 'org'))
    for where, fields in (('start[0]', LOCAL._replace(start=('s' * 2049,))),
                          ('headers[0]', LOCAL._replace(headers=(('openai-project', 'v' * 2049),))),
                          ('account', LOCAL._replace(account='a' * 2047 + '\U0001f600')),
                          ('baseUrl', LOCAL._replace(base_url='http://h/' + 'p' * 2040))):
        with pytest.raises(ValueError, match=rf'changes\[0\]\.fields\.{re.escape(where)}: longer than 2048'):
            checked(change_module.trust_change(fields, 'Local', None, 'org'))


def test_duplicate_keys_refused():
    with pytest.raises(ValueError, match='duplicate key `new`'):
        change_module.load_json('{"kind": "rule", "new": "org", "new": "open"}')
    assert change_module.load_json('{"a": {"b": 1}, "c": [{"b": 2}]}') == {'a': {'b': 1}, 'c': [{'b': 2}]}
    change = change_module.trust_change(LOCAL, 'Local', None, 'org')
    canonical = change['canonical'].replace('{"account":', '{"account":"hidden","account":', 1)
    forged = dict(change, canonical=canonical, identity=_sha(canonical.encode()))
    assert json.loads(canonical) == change['fields']  # last-wins parse would pass the key check
    with pytest.raises(ValueError, match=r'changes\[0\]\.canonical: '):
        change_module.validate_change(_file([forged]))


def test_label_spaces_collapsed_and_capped():
    def label(text):
        change = change_module.trust_change(LOCAL, text, None, 'org')
        return change_module.validate_change(_file([change]))[0]['label']
    assert label('  Local   llama  ') == 'Local llama'
    assert label('Local\u3000\u00a0 \u2003llama') == 'Local llama'  # every Zs run is one space
    assert label('a' + ' ' * 200 + 'b') == 'a b'
    assert label('x' * 60) == 'x' * 60
    for too_long in ('x' * 61, 'x' * 59 + '\U0001f600'):  # UTF-16 units, as PowerShell counts
        with pytest.raises(ValueError, match=r'changes\[0\]\.label: longer than 60'):
            label(too_long)
    with pytest.raises(ValueError, match=r'changes\[0\]\.label: empty'):
        label('   ')


def test_duplicate_target_and_both_null_refused():
    with pytest.raises(ValueError, match=r'changes\[1\]: a second change'):
        change_module.validate_change(_file([_floor(new='own'), _floor(new='personal')]))
    with pytest.raises(ValueError, match=r'changes\[0\]\.new: old and new both null'):
        change_module.validate_change(_file([_floor(new=None)]))


def test_helper_update_text_rule():
    text = 'line one\r\n\tindented\n'
    update = {'kind': 'helper-update', 'oldSha256': None, 'newSha256': _sha(text.encode()), 'text': text}
    assert change_module.validate_change(_file([update]))[0]['text'] == text
    lone = 'line\rfake\n'
    with pytest.raises(ValueError, match=r'changes\[0\]\.text: character U\+000D'):
        change_module.validate_change(_file([dict(update, text=lone, newSha256=_sha(lone.encode()))]))


# --- order and console ------------------------------------------------------------------------------------------------

def test_display_order_s8():
    text = 'Write-Output 1\n'
    lowered_trust = change_module.trust_change(LOCAL, 'Local', 'org', 'machine')
    removed = change_module.trust_change(LOCAL._replace(provider='other'), 'Other', 'org', None)
    changes = [
        _floor(path='confirm-restricted', new='restricted'),
        {'kind': 'reset', 'file': 'trust.json', 'oldSha256': FAKE_SHA},
        _floor(path='confirm-own', new='own'),
        _floor(path='unmark', old='personal', new=None),
        {'kind': 'floor-root', 'project': 'git:' + 'a' * 40, 'old': None, 'new': ['C:\\Dev\\example']},
        _floor(path='lower', old='restricted', new='personal'),
        {'kind': 'rule', 'level': 'own', 'old': 'machine', 'new': 'open'},
        removed,
        lowered_trust,
        {'kind': 'helper-update', 'oldSha256': None, 'newSha256': _sha(text.encode()), 'text': text},
    ]
    ordered = change_module.display_order(change_module.validate_change(_file(changes)))
    names = [change.get('path') or change.get('label') or change['kind'] for change in ordered]
    assert names == ['helper-update', 'Local', 'rule', 'lower', 'floor-root', 'unmark', 'confirm-own',
                     'confirm-restricted', 'reset', 'Other']


@pytest.mark.parametrize('folder', vectors('valid') + vectors('stale'), ids=lambda path: path.name)
def test_render_matches_vector_lines(folder):
    expected = (folder / 'expected_lines.txt').read_text(encoding='ascii').splitlines()
    assert change_module.render_lines(change_module.validate_change(_load(folder))) == expected


def test_render_shows_every_identity_field():
    change = change_module.trust_change(LOCAL, 'Local', None, 'machine')
    lines = [line.strip() for line in change_module.render_lines(change_module.validate_change(_file([change])))]
    assert lines[1] == '[1/1] lowers protection: trust "Local": (none) -> machine'
    for line in (f'identity: {privacy.identity_of(LOCAL)}', 'harness: "pi"', 'provider: "local-llama"',
                 'URL: "http://127.0.0.1:8080/v1"', 'API kind: "openai-completions"',
                 'header: "openai-organization"="org-a"', 'header: "openai-project"="proj-b"',
                 'proxy: "http"="http://proxy-one.example:3128"', 'proxy: "https"="http://proxy-two.example:8080"',
                 'start argv: "C:\\llama\\server.exe"', 'start argv: "--port"', 'start argv: "8080"', 'keyless: yes',
                 'account: "acct-c"'):
        assert line in lines


def test_floor_line_shows_project_and_root():
    lines = change_module.render_lines(change_module.validate_change(_file([_floor(old='restricted', new='own')])))
    assert lines[1:] == ['[1/1] lowers protection: floor "docs/": restricted -> own', '    project: git:' + 'a' * 40,
                         '    root: "C:\\Dev\\example"']


def _raw_trust(**fields) -> dict:
    """A `trust` change over any fields (identity_json would drop a non-routing header name)."""
    merged = json.loads(privacy.identity_json(LOCAL)) | fields
    canonical = json.dumps(merged, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    return {'kind': 'trust', 'identity': _sha(canonical.encode()), 'label': 'Local', 'fields': merged,
            'canonical': canonical, 'old': None, 'new': 'org'}


def _detail(change: dict, prefix: str) -> list[str]:
    lines = change_module.render_lines(change_module.validate_change(_file([change])))
    return [line.strip() for line in lines if line.strip().startswith(prefix)]


@pytest.mark.parametrize('new', ['machine', None])
def test_d7_change_and_confirmation_separate_plan_and_key(new):
    key = privacy.DestinationFields('pi', 'openai', 'https://fixture.invalid/v1', 'api', (), account='plan')
    plan = key._replace(billing='plan')
    records = [change_module.trust_change(fields, 'pi:demo', 'org', new) for fields in (key, plan)]
    approved = change_module.validate_change(_file(records))
    assert 'billing' not in approved[0]['fields']
    assert approved[1]['fields'] == dict(approved[0]['fields'], billing='plan')
    assert approved[0]['identity'] != approved[1]['identity']
    for record, kind in zip(approved, ('key', 'plan')):
        assert _detail(record, 'billing:') == [f'billing: "{kind}"']
        assert _detail(record, 'account:') == ['account: "plan"']
    for part in ('identity', 'fields', 'canonical'):
        forged = dict(records[0])
        forged[part] = records[1][part]
        with pytest.raises(ValueError):
            change_module.validate_change(_file([forged]))


@pytest.mark.parametrize('bad', ['key', 'unknown', 'PLAN', 'teams-premium', '', None, False, 1, [], {}])
def test_d7_proof_rejects_noncanonical_billing(bad):
    with pytest.raises(ValueError):
        change_module.validate_change(_file([_raw_trust(provider='openai', billing=bad)]))


def test_d7_account_is_not_pi_billing():
    account = _raw_trust(harness='claude', provider='anthropic', account='plan')
    assert _detail(account, 'billing:') == []
    with pytest.raises(ValueError):
        change_module.validate_change(_file([_raw_trust(harness='claude', provider='anthropic', billing='plan')]))


def test_d7_plan_change_only_for_supported_pi_providers():
    from sessions_pi_state import PLAN_PROVIDERS
    for provider in PLAN_PROVIDERS:
        change = _raw_trust(provider=provider, billing='plan')
        assert change_module.validate_change(_file([change])) == [change]
    with pytest.raises(ValueError):
        change_module.validate_change(_file([_raw_trust(provider='lab', billing='plan')]))


def test_console_text_one_to_one():
    """Distinct values never print alike: absent vs literal sentinel text, `\\u` text vs the unit it names, `=` and
    `: a -> b` inside free text (T7/T8 freeze this format)."""
    def trust(**fields):
        return change_module.trust_change(LOCAL._replace(**fields), 'Local', None, 'org')
    pairs = [(trust(account=None), trust(account='(none)'), 'account:'),
             (trust(start=()), trust(start=('(none)',)), 'start argv:'),
             (trust(provider=''), trust(provider='(empty)'), 'provider:'),
             (_raw_trust(headers=[['a=b', 'c']]), _raw_trust(headers=[['a', 'b=c']]), 'header:'),
             (change_module.trust_change(LOCAL, 'caf\\u00e9', None, 'org'),
              change_module.trust_change(LOCAL, 'caf\u00e9', None, 'org'), '[1/1]'),
             (_floor(root='C:\\users\\x'), _floor(root='C:\\\\u0075sers\\x'), 'root:')]
    for first, second, prefix in pairs:
        shown_first, shown_second = _detail(first, prefix), _detail(second, prefix)
        assert shown_first and shown_first != shown_second, (shown_first, shown_second)
    assert _detail(trust(account=None), 'account:') == ['account: (none)']
    assert _detail(trust(provider=''), 'provider:') == ['provider: ""']
    assert _detail(trust(provider='say "hi"'), 'provider:') == ['provider: "say \\u0022hi\\u0022"']
    assert _detail(change_module.trust_change(LOCAL, 'caf\\u00e9', None, 'org'), '[1/1]') == [
        '[1/1] lowers protection: trust "caf\\u005cu00e9": (none) -> org']
    assert _detail(_floor(root='C:\\Users\\x'), 'root:') == ['root: "C:\\Users\\x"']  # only `\` before `u` escaped
    label = change_module.trust_change(LOCAL, 'Local: (none) -> machine', None, 'org')
    assert _detail(label, '[1/1]') == ['[1/1] lowers protection: trust "Local: (none) -> machine": (none) -> org']
    old_absent = {'kind': 'floor-root', 'project': 'git:' + 'a' * 40, 'old': None, 'new': ['/x']}
    assert _detail(old_absent, 'old root:') == ['old root: (no record)']
    assert _detail(dict(old_absent, old=[]), 'old root:') == ['old root: (none)']
    text = 'path \\users\\x\n'
    update = {'kind': 'helper-update', 'oldSha256': None, 'newSha256': _sha(text.encode()), 'text': text}
    assert _detail(update, '|') == ['| path \\u005cusers\\x']


def test_lines_numbered_with_summary():
    changes = [RULE, _floor(path='a', old='own', new='restricted'),
               {'kind': 'reset', 'file': 'privacy-rules.json', 'oldSha256': FAKE_SHA}]
    lines = change_module.render_lines(change_module.validate_change(_file(changes)))
    assert lines[0] == 'Store changes: 3. Lower protection: 1. Raise protection: 1. Resets: 1.'
    heads = [line for line in lines if line.startswith('[')]
    assert [head.split(']')[0] for head in heads] == ['[1/3', '[2/3', '[3/3']


def test_padding_escaped_in_values():
    lines = change_module.render_lines(change_module.validate_change(_file([_floor(path='a  b ')])))
    assert 'floor "a\\u0020\\u0020b\\u0020": (unconfirmed) -> own' in lines[1]


def _json_or_none(path: Path):
    try:
        return json.loads(path.read_bytes().decode('utf-8'))
    except (OSError, ValueError):
        return None


def _current(change: dict, store: Path):
    """What a helper re-reads as `old` (test-side reader for the vectors)."""
    kind = change['kind']
    if kind in ('trust', 'trust-remove'):
        entry = ((_json_or_none(store / 'trust.json') or {}).get('destinations') or {}).get(change['identity'])
        return entry['level'] if entry else None
    if kind == 'rule':
        return ((_json_or_none(store / 'privacy-rules.json') or {}).get('rules') or {}).get(change['level'])
    if kind == 'reset':
        return _sha((store / change['file']).read_bytes())
    records = [_json_or_none(path) for path in sorted((store / 'privacy-floor').glob('*.json'))]
    record = next((item for item in records if item and item.get('project') == change['project']), None)
    if kind == 'floor':
        return record['marks'].get(change['path']) if record else None
    return record['roots'] if record else None


def _old(change: dict):
    return change['oldSha256'] if change['kind'] == 'reset' else change['old']


def _applies(change: dict, store: Path, batch: list[dict]) -> bool:
    """A helper applies the change: `old` matches the store, and a floor's root is one of its project's roots after
    this batch (the batch's `floor-root` new, else the record's roots; no record -> stale)."""
    if _current(change, store) != _old(change):
        return False
    if change['kind'] != 'floor':
        return True
    repoint = next((item for item in batch if item['kind'] == 'floor-root' and item['project'] == change['project']),
                   None)
    roots = repoint['new'] if repoint else _current(dict(change, kind='floor-root'), store)
    return roots is not None and change['root'] in roots


def _tree(folder: Path) -> dict:
    return {path.relative_to(folder).as_posix(): _json_or_none(path) for path in folder.rglob('*') if path.is_file()}


@pytest.mark.parametrize('folder', vectors('valid'), ids=lambda path: path.name)
def test_valid_vectors_old_matches_before(folder):
    changes = change_module.validate_change(_load(folder))
    for change in changes:
        assert _applies(change, folder / 'before', changes), change['kind']


def test_stale_old_refused_vector_present():
    stale = vectors('stale')
    assert {'two_terminals', 'floor_root_not_pinned'} <= {folder.name for folder in stale}
    for folder in stale:
        changes = change_module.validate_change(_load(folder))
        matched = [_applies(change, folder / 'before', changes) for change in changes]
        assert not all(matched) and any(matched), 'one change still applies, a later one does not'
        assert _tree(folder / 'expected') == _tree(folder / 'before')


def test_stale_floor_root_not_pinned():
    """The floor's `old` still matches; its root is not one the record pins: the whole batch is stale (exit 3)."""
    folder = VECTORS / 'stale' / 'floor_root_not_pinned'
    changes = change_module.validate_change(_load(folder))
    floor = next(change for change in changes if change['kind'] == 'floor')
    assert _current(floor, folder / 'before') == floor['old'] and not _applies(floor, folder / 'before', changes)


# --- change file and trust change -------------------------------------------------------------------------------------

def test_write_change_file_hash_and_order(tmp_path):
    changes = [_floor(path='confirm', new='restricted'), RULE | {'old': 'machine', 'new': 'open'}]
    path, digest = change_module.write_change_file(changes, tmp_path / 'changes')
    data = path.read_bytes()
    assert path.parent == tmp_path / 'changes' and digest == _sha(data) and data.isascii()
    written = json.loads(data)
    assert [change['kind'] for change in written['changes']] == ['rule', 'floor']
    assert change_module.validate_change(written) == written['changes']
    assert change_module.write_change_file(changes, tmp_path / 'changes')[0] != path
    with pytest.raises(ValueError):
        change_module.write_change_file([_floor(path='../x')], tmp_path / 'changes')


def test_change_carries_canonical_fields():
    fields = LOCAL._replace(headers=LOCAL.headers + (('Authorization', 'Bearer sk-live'),),
                            start=LOCAL.start + ('--api-key', 'sk-live'))
    change = change_module.trust_change(fields, 'Local', None, 'org')
    assert change['canonical'] == privacy.identity_json(fields)
    assert change['identity'] == privacy.identity_of(fields) == _sha(change['canonical'].encode())
    assert change['fields'] == json.loads(change['canonical'])
    assert privacy.identity_of(store_reader.fields_from_record(change['fields'])) == change['identity']
    assert 'sk-live' not in json.dumps(change)
    assert change_module.validate_change(_file([change]))[0]['fields'] == change['fields']
    removed = change_module.trust_change(fields, 'Local', 'org', None)
    assert removed['kind'] == 'trust-remove' and 'new' not in removed


# --- helper choice and launch (R19) -----------------------------------------------------------------------------------

@pytest.fixture
def honour(monkeypatch):
    """The honour check by path: absent from the dict = honoured."""
    verdicts: dict[str, str] = {}
    monkeypatch.setattr(store_reader, 'honour_verdict', lambda path, role, platform: verdicts.get(str(path)))
    return verdicts


@pytest.fixture
def elevated(monkeypatch):
    calls: list[tuple[list[str], dict[str, str]]] = []

    def fake(argv, env):
        calls.append((list(argv), dict(env)))
        return 0
    monkeypatch.setattr(change_module, 'ELEVATE', fake)
    monkeypatch.setattr(change_module, 'SYSTEM_FOLDERS', lambda: (WINDOWS, SYSTEM))
    return calls


def _kit(tmp_path: Path, name: str = 'helper.ps1', text: bytes = b'kit helper\n') -> tuple[Path, str]:
    kit = tmp_path / 'kit' / name
    kit.parent.mkdir(parents=True, exist_ok=True)
    kit.write_bytes(text)
    return kit, _sha(text)


def _store(tmp_path: Path, name: str = 'helper.ps1', helper: bytes | None = b'store helper\n',
           recorded: str | None = 'match') -> Path:
    store = tmp_path / 'store'
    store.mkdir()
    if helper is not None:
        (store / name).write_bytes(helper)
    if recorded is not None:
        (store / 'helper.sha256').write_text((_sha(helper or b'') if recorded == 'match' else recorded) + '\n')
    return store


def _change(tmp_path: Path) -> tuple[Path, str]:
    return change_module.write_change_file([RULE], tmp_path / 'changes')


def test_launch_prefers_honoured_store_helper(tmp_path, honour, elevated):
    store = _store(tmp_path)
    kit, release = _kit(tmp_path)
    choice = change_module.choose_helper(store, kit, release, 'win32')
    assert choice == ('store', store / 'helper.ps1')
    path, digest = _change(tmp_path)
    assert change_module.launch_helper(path, digest, choice, release, 'win32') == 0
    argv = elevated[0][0]
    assert argv[4:6] == ['-File', str(store / 'helper.ps1')] and '-EncodedCommand' not in argv


@pytest.mark.parametrize('case', ['no store', 'helper missing', 'sha file missing', 'mismatch', 'helper failing',
                                  'sha file failing'])
def test_launch_kit_when_store_helper_missing_or_mismatched(tmp_path, honour, elevated, case):
    kit, release = _kit(tmp_path)
    store = tmp_path / 'store'
    if case == 'helper missing':
        _store(tmp_path, helper=None, recorded=FAKE_SHA)
    elif case == 'sha file missing':
        _store(tmp_path, recorded=None)
    elif case == 'mismatch':
        _store(tmp_path, recorded=FAKE_SHA)
    elif case == 'helper failing':
        _store(tmp_path)
        honour[str(store / 'helper.ps1')] = 'Users may write'
    elif case == 'sha file failing':
        _store(tmp_path)
        honour[str(store / 'helper.sha256')] = 'Users may write'
    assert change_module.choose_helper(store, kit, release, 'win32') == ('kit', kit)
    path, digest = _change(tmp_path)
    change_module.launch_helper(path, digest, ('kit', kit), release, 'win32')
    argv = elevated[0][0]
    assert argv[4] == '-EncodedCommand' and len(argv) == 6
    text = base64.b64decode(argv[5]).decode('utf-16-le')
    assert text == change_module.kit_bootstrap(kit, release, 'win32', ['-ChangeFile', str(path), '-ChangeSha256',
                                                                       digest])


def test_windows_helper_not_built_says_so(tmp_path, honour, elevated):
    """No helper.ps1 in the kit (Windows helper not built): never the publish-install-setup loop; marks restricted."""
    missing = tmp_path / 'kit' / 'helper.ps1'
    with pytest.raises(ValueError, match='Windows store helper is not built yet') as raised:
        change_module.choose_helper(tmp_path / 'store', missing, None, 'win32')
    assert 'publish' not in str(raised.value) and 'restricted' in str(raised.value)
    with pytest.raises(ValueError, match='unreadable'):  # install recorded a hash: one shipped, the file went missing
        change_module.choose_helper(tmp_path / 'store', missing, FAKE_SHA, 'win32')
    path, digest = _change(tmp_path)
    with pytest.raises(ValueError, match='Windows store helper is not built yet'):
        change_module.launch_helper(path, digest, ('kit', missing), None, 'win32')
    with pytest.raises(ValueError, match='publish, install, then store setup'):  # POSIX ships helper.py: unchanged
        change_module.choose_helper(tmp_path / 'store', tmp_path / 'kit' / 'helper.py', None, 'linux')
    assert elevated == []


def test_launch_kit_needs_release_hash(tmp_path, honour, elevated):
    kit, release = _kit(tmp_path)
    with pytest.raises(ValueError, match='publish, install, then store setup'):
        change_module.choose_helper(tmp_path / 'store', kit, None, 'win32')
    with pytest.raises(ValueError, match='not the recorded release hash'):
        change_module.choose_helper(tmp_path / 'store', kit, _sha(b'released other bytes'), 'win32')
    _store(tmp_path, recorded=FAKE_SHA)  # a planted helper, not at its recorded hash, is never adopted
    with pytest.raises(ValueError, match='publish, install, then store setup'):
        change_module.choose_helper(tmp_path / 'store', kit, None, 'win32')
    path, digest = _change(tmp_path)
    with pytest.raises(ValueError, match='publish, install, then store setup'):
        change_module.launch_helper(path, digest, ('kit', kit), None, 'win32')
    assert elevated == []


def test_unreadable_kit_refused(tmp_path, honour, elevated):
    for kit in (tmp_path / 'absent' / 'helper.ps1', tmp_path):  # missing; a folder
        with pytest.raises(ValueError, match='unreadable'):
            change_module.choose_helper(tmp_path / 'no-store', kit, FAKE_SHA, 'win32')
    assert elevated == []


def test_launch_makes_helper_paths_absolute(tmp_path, honour, elevated, monkeypatch):
    """The elevated process starts in another folder: a relative helper path would read the wrong file."""
    store = _store(tmp_path)
    kit, release = _kit(tmp_path)
    path, digest = _change(tmp_path)
    monkeypatch.chdir(tmp_path)
    change_module.launch_helper(path, digest, ('store', Path('store') / 'helper.ps1'), None, 'win32')
    assert elevated[0][0][4:6] == ['-File', str(store / 'helper.ps1')]
    change_module.launch_helper(path, digest, ('kit', Path('kit') / 'helper.ps1'), release, 'win32')
    text = base64.b64decode(elevated[1][0][5]).decode('utf-16-le')
    assert text == change_module.kit_bootstrap(kit, release, 'win32', ['-ChangeFile', str(path), '-ChangeSha256',
                                                                       digest])


def test_launch_refuses_unhonoured_store_folder(tmp_path, honour, elevated):
    store = _store(tmp_path)
    kit, release = _kit(tmp_path)
    honour[str(store)] = 'owner S-1-5-21-1 is not trusted'
    with pytest.raises(ValueError, match='fails the honour check') as refused:
        change_module.choose_helper(store, kit, release, 'win32')
    assert str(store) in str(refused.value) and 'removes the folder' in str(refused.value)
    assert elevated == []


def test_launch_env_is_allowlist(tmp_path, honour, elevated, monkeypatch):
    for name in ('PATH', 'SystemRoot', 'PSModulePath', 'COR_ENABLE_PROFILING', 'TEMP'):
        monkeypatch.setenv(name, str(tmp_path / 'poison'))
    store = _store(tmp_path)
    path, digest = _change(tmp_path)
    change_module.launch_helper(path, digest, ('store', store / 'helper.ps1'), None, 'win32')
    assert elevated[0][1] == {'SystemRoot': WINDOWS, 'windir': WINDOWS, 'ComSpec': SYSTEM + '\\cmd.exe',
                              'PATHEXT': change_module.PATHEXT, 'PATH': SYSTEM}
    assert change_module.elevation_env('linux') == {'PATH': '/usr/bin:/bin'}


@pytest.mark.skipif(sys.platform != 'win32', reason='the Windows folder calls exist on Windows only')
def test_system_folders_ignore_env(tmp_path, monkeypatch):
    monkeypatch.setenv('SystemRoot', str(tmp_path))
    monkeypatch.setenv('windir', str(tmp_path))
    windows, system = change_module._system_folders()
    assert Path(windows).is_dir() and Path(system).is_dir() and str(tmp_path) not in (windows, system)


def test_launch_passes_change_sha256(tmp_path, honour, elevated):
    store = _store(tmp_path)
    path, digest = _change(tmp_path)
    change_module.launch_helper(path, digest, ('store', store / 'helper.ps1'), None, 'win32')
    assert elevated[0][0][-4:] == ['-ChangeFile', str(path), '-ChangeSha256', digest]
    path.write_bytes(path.read_bytes().replace(b'"org"', b'"open"'))  # swapped after the hash was taken
    with pytest.raises(ValueError, match='changed since written'):
        change_module.launch_helper(path, digest, ('store', store / 'helper.ps1'), None, 'win32')
    assert len(elevated) == 1


def test_launch_uses_full_system_path(tmp_path, honour, elevated):
    store = _store(tmp_path)
    path, digest = _change(tmp_path)
    change_module.launch_helper(path, digest, ('store', store / 'helper.ps1'), None, 'win32')
    argv = elevated[0][0]
    assert argv[:4] == [POWERSHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass'] and ntpath.isabs(argv[0])


def test_posix_launch_sudo_k_full_path(tmp_path, honour, elevated, monkeypatch):
    assert change_module.INTERPRETERS == {'linux': '/usr/bin/python3',
                                          'darwin': '/Library/Developer/CommandLineTools/usr/bin/python3'}
    assert change_module.SUDO == '/usr/bin/sudo'
    interpreter = tmp_path / 'bin' / 'python3'
    interpreter.parent.mkdir()
    interpreter.write_bytes(b'')
    monkeypatch.setattr(change_module, 'INTERPRETERS', {'linux': str(interpreter), 'darwin': str(interpreter)})
    store = _store(tmp_path, name='helper.py')
    kit, release = _kit(tmp_path, 'helper.py')
    path, digest = _change(tmp_path)
    change_module.launch_helper(path, digest, ('store', store / 'helper.py'), None, 'linux')
    change_module.launch_helper(path, digest, ('kit', kit), release, 'linux')
    tail = [str(path), '--change-sha256', digest]
    assert elevated[0][0] == ['/usr/bin/sudo', '-k', str(interpreter), '-I', str(store / 'helper.py'), *tail]
    assert elevated[1][0] == ['/usr/bin/sudo', '-k', str(interpreter), '-I', '-c',
                              change_module.kit_bootstrap(kit, release, 'linux'), str(kit), *tail]
    assert elevated[0][1] == {'PATH': '/usr/bin:/bin'}
    honour[str(interpreter.parent)] = 'group may write'
    with pytest.raises(ValueError, match='fails the honour check'):
        change_module.launch_helper(path, digest, ('kit', kit), release, 'linux')
    monkeypatch.setattr(change_module, 'INTERPRETERS', {'darwin': str(tmp_path / 'absent'), 'linux': ''})
    with pytest.raises(ValueError, match='xcode-select --install'):
        change_module.launch_helper(path, digest, ('kit', kit), release, 'darwin')
    assert len(elevated) == 2


def test_posix_interpreter_every_symlink_hop_checked(tmp_path, honour, elevated, monkeypatch):
    """Debian: /usr/bin/python3 -> /etc/alternatives/python3 -> python3.11: the folder holding each link is checked."""
    interpreter = tmp_path / 'bin' / 'python3'
    interpreter.parent.mkdir()
    interpreter.write_bytes(b'')
    links = {str(interpreter): str(tmp_path / 'alternatives' / 'python3'),
             str(tmp_path / 'alternatives' / 'python3'): os.path.join('..', 'lib', 'python3.11'),
             str(tmp_path / 'lib'): 'real-lib'}  # a folder link on the way
    monkeypatch.setattr(change_module, '_link_of', lambda path: links.get(str(path)))
    monkeypatch.setattr(change_module, 'INTERPRETERS', {'linux': str(interpreter)})
    folders, real = change_module._symlink_walk(str(interpreter))
    assert folders == [tmp_path / 'bin', tmp_path / 'alternatives', tmp_path]
    assert real == tmp_path / 'real-lib' / 'python3.11'
    store = _store(tmp_path, name='helper.py')
    path, digest = _change(tmp_path)
    for hop in (tmp_path / 'alternatives', tmp_path, real):
        honour[str(hop)] = 'group may write'
        with pytest.raises(ValueError, match='fails the honour check'):
            change_module.launch_helper(path, digest, ('store', store / 'helper.py'), None, 'linux')
        del honour[str(hop)]
    change_module.launch_helper(path, digest, ('store', store / 'helper.py'), None, 'linux')
    assert len(elevated) == 1
    links[str(tmp_path / 'lib')] = 'lib'  # a loop
    with pytest.raises(ValueError, match='symlinks'):
        change_module.launch_helper(path, digest, ('store', store / 'helper.py'), None, 'linux')


def test_matches_expected_confirmed_at():
    """expected/ trust.json `confirmedAt` "*" = a present UTC ISO-8601 time string; nothing else passes."""
    def entry(**extra):
        return {'destinations': {'x': {'level': 'org', **extra}}}
    expected = entry(confirmedAt='*')
    for good in ('2026-12-12T09:00Z', '2026-12-12T09:00:05Z', '2026-12-12T09:00:05.1234567Z',
                 '2026-12-12T09:00:05.123456+00:00'):
        assert change_module.matches_expected(expected, entry(confirmedAt=good)), good
    for bad in (entry(), entry(confirmedAt=None), entry(confirmedAt=1765530000), entry(confirmedAt='yesterday'),
                entry(confirmedAt='2026-12-12T09:00+01:00'), entry(confirmedAt='2026-12-12T09:00Z', extra=1)):
        assert not change_module.matches_expected(expected, bad), bad
    assert not change_module.matches_expected({'label': '*'}, {'label': 'x'})  # "*" only for confirmedAt
    assert not change_module.matches_expected({'keyless': 1}, {'keyless': True})  # type-exact
    assert change_module.matches_expected([{'a': [1, None]}], [{'a': [1, None]}])
    assert not change_module.matches_expected([1, 2], [1])


def test_recorded_helper_hash(tmp_path):
    installed = tmp_path / 'installed.json'
    installed.write_text(json.dumps({'storeHelper': {'helper.ps1': FAKE_SHA, 'helper.py': None}}))
    assert change_module.recorded_helper_hash(installed, 'win32') == FAKE_SHA
    assert change_module.recorded_helper_hash(installed, 'linux') is None
    installed.write_text(json.dumps({'storeHelper': {'helper.ps1': 'not hex'}}))
    assert change_module.recorded_helper_hash(installed, 'win32') is None
    assert change_module.recorded_helper_hash(tmp_path / 'absent.json', 'win32') is None


def test_elevate_seam_refused_in_tests():
    with pytest.raises(AssertionError, match='sessions_trust_change.ELEVATE'):
        change_module.ELEVATE(['x'], {})


def test_elevate_runs_argv_with_env_only(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, 'run', lambda command, **options: seen.append((command, options)) or
                        subprocess.CompletedProcess(command, 3))
    assert change_module._elevate(['tool', 'a b'], {'PATH': 'x'}) == 3
    command, options = seen[0]
    assert options['env'] == {'PATH': 'x'}
    if sys.platform == 'win32':
        assert command[:4] == [sys.executable, '-I', '-c', change_module._RUNAS_SOURCE] and command[4:] == ['tool', 'a b']
        compile(change_module._RUNAS_SOURCE, 'runas', 'exec')
    else:
        assert command == ['tool', 'a b']


# --- kit bootstrap ----------------------------------------------------------------------------------------------------

PY_KIT = '''import sys
from pathlib import Path
assert __name__ == '__main__'
with open(sys.argv[0], 'rb') as handle:
    same = handle.read() == SELF_TEXT
Path(sys.argv[1]).write_text(repr((same, sys.argv[2:])))
sys.exit(5)
'''
PS_KIT = '''param([string]$SelfText, [string]$ChangeFile, [string]$ChangeSha256)
[IO.File]::WriteAllText($ChangeFile, ('self=' + $SelfText.Length + ' sha=' + $ChangeSha256))
exit 5
'''


def _run_python_bootstrap(text: str, kit: Path, marker: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-I', '-c', text, str(kit), str(marker), '--change-sha256', FAKE_SHA],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def _powershell() -> str:
    return ntpath.join(change_module._system_folders()[1], 'WindowsPowerShell', 'v1.0', 'powershell.exe')


def _run_powershell_bootstrap(text: str) -> subprocess.CompletedProcess:
    payload = base64.b64encode(text.encode('utf-16-le')).decode('ascii')
    return subprocess.run([_powershell(), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                           '-EncodedCommand', payload], capture_output=True, text=True, timeout=120,
                          stdin=subprocess.DEVNULL)


def test_bootstrap_wrong_hash_runs_nothing(tmp_path):
    kit, release = _kit(tmp_path, 'helper.py', PY_KIT.encode())
    marker = tmp_path / 'ran.txt'
    wrong = _run_python_bootstrap(change_module.kit_bootstrap(kit, _sha(b'other'), 'linux'), kit, marker)
    assert wrong.returncode == 2 and not marker.exists() and 'nothing run' in wrong.stderr
    right = _run_python_bootstrap(change_module.kit_bootstrap(kit, release, 'linux'), kit, marker)
    assert right.returncode == 5, right.stderr
    assert marker.read_text() == repr((True, ['--change-sha256', FAKE_SHA]))
    crash = PY_KIT.replace('sys.exit(5)', "raise RuntimeError('boom')").encode()
    kit.write_bytes(crash)
    crashed = _run_python_bootstrap(change_module.kit_bootstrap(kit, _sha(crash), 'linux'), kit, marker)
    assert crashed.returncode == 2 and 'helper failed' in crashed.stderr, crashed.stderr  # never 1 = declined


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows PowerShell exists on Windows only')
def test_bootstrap_wrong_hash_runs_nothing_powershell(tmp_path):
    kit, release = _kit(tmp_path / "kit's folder", 'helper.ps1', PS_KIT.encode())
    marker = tmp_path / "it's here" / 'ran.txt'
    marker.parent.mkdir()
    helper_args = ['-ChangeFile', str(marker), '-ChangeSha256', FAKE_SHA]
    wrong = _run_powershell_bootstrap(change_module.kit_bootstrap(kit, _sha(b'other'), 'win32', helper_args))
    assert wrong.returncode == 2 and not marker.exists()
    right = _run_powershell_bootstrap(change_module.kit_bootstrap(kit, release, 'win32', helper_args))
    assert right.returncode == 5, right.stderr
    assert marker.read_text() == f'self={len(PS_KIT)} sha={FAKE_SHA}'


def test_bootstrap_reads_kit_once(tmp_path):
    kit = tmp_path / "kit's folder" / 'helper.py'
    tree = ast.parse(change_module.kit_bootstrap(kit, FAKE_SHA, 'linux'))
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    names = [func.id if isinstance(func, ast.Name) else func.attr for func in calls if isinstance(func, (ast.Name,
                                                                                                         ast.Attribute))]
    assert names.count('open') == 1 and names.count('read') == 1
    assert not {'read_bytes', 'read_text', 'readline', 'readlines', 'readinto', 'fdopen'} & set(names)
    constants = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)]
    assert constants.count(str(kit)) == 1


PS_ANALYZER = r'''param([string]$Path, [string]$Kit)
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseInput([IO.File]::ReadAllText($Path), [ref]$tokens, [ref]$errors)
$members = @($ast.FindAll({ param($n) $n -is [Management.Automation.Language.InvokeMemberExpressionAst] }, $true) |
    ForEach-Object { $_.Member.Value })
$strings = @($ast.FindAll({ param($n) $n -is [Management.Automation.Language.StringConstantExpressionAst] }, $true) |
    Where-Object { $_.Value -ceq $Kit })
$commands = @($ast.FindAll({ param($n) $n -is [Management.Automation.Language.CommandAst] }, $true) |
    ForEach-Object { $_.GetCommandName() } | Where-Object { $_ })
ConvertTo-Json -Compress @{ errors = @($errors).Count; members = $members; kit = $strings.Count; commands = $commands }
'''


def _listed(value) -> list:
    return [] if value is None else value if isinstance(value, list) else [value]


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows PowerShell exists on Windows only')
def test_bootstrap_reads_kit_once_powershell(tmp_path):
    kit = tmp_path / "kit's \u2019folder" / 'helper.ps1'
    text = change_module.kit_bootstrap(kit, FAKE_SHA, 'win32', ['-ChangeFile', 'C:\\x y\\c.json', '-ChangeSha256',
                                                                FAKE_SHA])
    (tmp_path / 'bootstrap.ps1').write_text(text, encoding='utf-8-sig')
    (tmp_path / 'analyze.ps1').write_text(PS_ANALYZER, encoding='utf-8')
    ran = subprocess.run([_powershell(), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
                          str(tmp_path / 'analyze.ps1'), '-Path', str(tmp_path / 'bootstrap.ps1'), '-Kit', str(kit)],
                         capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    found = json.loads(ran.stdout)
    assert found['errors'] == 0
    reads = [name for name in _listed(found['members']) if name.startswith(('Read', 'Open'))]
    assert reads == ['ReadAllBytes'] and _listed(found['commands']) == []
    assert found['kit'] == 1


@pytest.mark.skipif(sys.platform == 'win32', reason='FIFOs are POSIX')
def test_bootstrap_fifo_one_shot(tmp_path):
    text = PY_KIT.replace("with open(sys.argv[0], 'rb') as handle:\n    same = handle.read() == SELF_TEXT",
                          'same = isinstance(SELF_TEXT, bytes)').encode()
    kit = tmp_path / 'helper.py'
    os.mkfifo(kit)

    def feed():
        with open(kit, 'wb') as handle:  # written once: a second open would wait for a writer that never comes
            handle.write(text)
    threading.Thread(target=feed, daemon=True).start()
    marker = tmp_path / 'ran.txt'
    ran = subprocess.run([sys.executable, '-I', '-c', change_module.kit_bootstrap(kit, _sha(text), 'linux'), str(kit),
                          str(marker), '--change-sha256', FAKE_SHA], capture_output=True, text=True, timeout=10,
                         stdin=subprocess.DEVNULL)
    assert ran.returncode == 5, ran.stderr
    assert marker.read_text() == repr((True, ['--change-sha256', FAKE_SHA]))
