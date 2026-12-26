"""Store branch reader (j325 S1 T5; spec D1, D2; plan R8, R21, R23, rev 2.4 M4; T4 review M1, M4): the store's state,
the trusted branch's trust, rules and floors, the fail-closed table.

The conftest refuses every honour seam and GIT unless a test sets it: no real ACL, registry, token, sudo or git."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import outside_hook_honour as honour
import outside_hook_privacy as privacy
import outside_hook_store as store_reader
from outside_hook_privacy import DestinationFields, Floor, NoTrustedStore, identity_json, identity_of, level_of

pytestmark = pytest.mark.usefixtures('privacy_git')

SKILL = Path(__file__).resolve().parent.parent / 'skill'
SDDL = Path(__file__).resolve().parent / 'data' / 'sddl'
STORE_FILE = 'O:BAG:SYD:AI(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;ID;0x1200a9;;;BU)'  # a file inheriting the store ACL
USERS_MODIFY_FILE = 'O:BAG:SYD:AI(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;;0x1301bf;;;BU)'  # Users may change it
USERS_CREATE_ROOT = 'O:BAG:SYD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200af;;;BU)'  # Users add file/folder
DIRECTORY = 0x10
LOCAL = DestinationFields('pi', 'local', 'http://127.0.0.1:8080/v1', 'openai-completions', ())
CLOUD = DestinationFields('pi', 'lab', 'https://api.example.com/v1', 'openai-completions', ())
RULES = {'schema': 1, 'rules': {'own': 'org', 'personal': 'org', 'restricted': 'machine'}}
PROJECT = 'git:' + 'a' * 40


def _sddl(name):
    lines = (SDDL / name).read_text(encoding='utf-8').splitlines()
    return ''.join(line.strip() for line in lines if line.strip() and not line.startswith('#'))


def honoured(monkeypatch, root, own=None, root_sddl=None):
    """Honour seams for a win32 store at `root`: the root as setup creates it, everything inside it a file inheriting
    that ACL, every parent ProgramData's; `own` maps a path to its own SDDL. UAC on, caller not elevated."""
    own = {Path(path): sddl for path, sddl in (own or {}).items()}

    def sddl_of(path):
        if path in own:
            return own[path]
        if path == root:
            return root_sddl or _sddl('store_created.txt')
        return STORE_FILE if root in path.parents else _sddl('programdata.txt')
    monkeypatch.setattr(honour, 'SDDL_OF', sddl_of)
    monkeypatch.setattr(honour, 'ATTRIBUTES_OF', lambda path: DIRECTORY)
    monkeypatch.setattr(honour, 'TOKEN_ELEVATED', lambda: False)
    monkeypatch.setattr(honour, 'REGISTRY_DWORD', {'EnableLUA': 1, 'ConsentPromptBehaviorAdmin': 5}.get)
    monkeypatch.setattr(honour, 'BUILTIN_ADMIN', lambda: False)


def entry(fields, level, key=None):
    return {key or identity_of(fields): {'level': level, 'label': fields.provider, 'confirmedAt': '2026-12-12T09:00Z',
                                          'fields': json.loads(identity_json(fields))}}


def write_store(root, trust=None, rules=RULES, floors=()):
    """A store folder: trust.json from `trust` entries (None = no file), privacy-rules.json, one floor file each."""
    root.mkdir(parents=True, exist_ok=True)
    if trust is not None:
        destinations = {}
        for item in trust:
            destinations.update(item)
        (root / 'trust.json').write_text(json.dumps({'schema': 1, 'destinations': destinations}), encoding='utf-8')
    if rules is not None:
        (root / 'privacy-rules.json').write_text(json.dumps(rules), encoding='utf-8')
    for index, (project, roots, marks) in enumerate(floors):
        folder = root / 'privacy-floor'
        folder.mkdir(exist_ok=True)
        record = {'schema': 1, 'project': project, 'roots': [str(path) for path in roots], 'marks': marks}
        (folder / f'floor-{index}.json').write_text(json.dumps(record), encoding='utf-8')
    return root


def trusted_store(monkeypatch, tmp_path, **store):
    root = write_store(tmp_path / 'machine-store', **store)
    honoured(monkeypatch, root)
    view = privacy.open_store_view(root, 'win32')
    assert (view.trusted, view.reason) == (True, None)
    return view


def config(root, entries):
    (root / '.claude').mkdir(parents=True, exist_ok=True)
    private = [{'path': path, 'level': level} for path, level in entries]
    (root / privacy.CONFIG).write_text(json.dumps({'version': 1, 'private': private}), encoding='utf-8')
    return root


def data_file(root):
    path = root / 'data' / 'people.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('x', encoding='utf-8')
    return path


def porcelain(*paths):
    return ''.join(f'worktree {path}\nHEAD {"b" * 40}\nbranch refs/heads/main\n\n' for path in paths)


def test_absent_store_is_absent(tmp_path):
    assert store_reader.store_state(tmp_path / 'none', 'win32') == ('absent', None)
    view = privacy.open_store_view(tmp_path / 'none', 'win32')
    assert (view.trusted, view.reason) == (False, 'absent')


def test_untrusted_store_is_s4_branch(monkeypatch, tmp_path):
    root = write_store(tmp_path / 'machine-store', trust=[entry(LOCAL, 'machine')])
    honoured(monkeypatch, root, root_sddl=_sddl('user_created.txt'))
    state, why = store_reader.store_state(root, 'win32')
    assert state == 'untrusted' and 'not a trusted account' in why
    view = privacy.open_store_view(root, 'win32')
    assert isinstance(view, NoTrustedStore) and view.reason == 'untrusted'  # j277's gate takes S4 on it
    assert view.trust_for_fields(LOCAL) == view.trust_for_identity(identity_of(LOCAL)) == 'open'
    honoured(monkeypatch, root)
    monkeypatch.setattr(honour, 'REGISTRY_DWORD', {'EnableLUA': 1, 'ConsentPromptBehaviorAdmin': 0}.get)
    monkeypatch.setattr(store_reader, '_ELEVATION', {})
    state, why = store_reader.store_state(root, 'win32')
    assert state == 'untrusted' and 'without a prompt' in why  # elevation needs no person (R5)


def test_root_create_right_untrusted_though_files_pass(monkeypatch, tmp_path):
    """T4 review M1: role `file` passes create rights on its parents, the store root among them; the root is judged
    as `store` first, so a Users create right on it makes the store untrusted though every file passes."""
    root = write_store(tmp_path / 'machine-store', trust=[entry(LOCAL, 'machine')])
    honoured(monkeypatch, root, root_sddl=USERS_CREATE_ROOT)
    assert honour.windows_verdict(root / 'trust.json', 'file') is None
    state, why = store_reader.store_state(root, 'win32')
    assert state == 'untrusted' and 'write-class rights' in why
    direct = store_reader.open_store(root, 'win32')  # T9-T11 read again without store_state: still the table
    assert direct.trust_for_fields(LOCAL) == 'open' and direct.rule_for('own') == 'machine'


def test_bad_file_in_honoured_store_is_table_not_s4(monkeypatch, tmp_path):
    project = config(tmp_path / 'project', [('data/', 'own')])
    root = write_store(tmp_path / 'machine-store', trust=[entry(LOCAL, 'machine')],
                       floors=[(PROJECT, [project], {'data/': 'own'})])
    honoured(monkeypatch, root, own={root / 'trust.json': USERS_MODIFY_FILE,
                                     root / 'privacy-floor' / 'floor-0.json': USERS_MODIFY_FILE})
    view = privacy.open_store_view(root, 'win32')
    assert (view.trusted, view.reason) == (True, None)  # PRIV m3: the folder is honoured, so not S4
    assert view.trust_for_fields(LOCAL) == 'open' and view.rule_for('own') == 'org'
    assert view.floor_for_root(project) is None
    assert level_of(data_file(project), view, 'win32') == 'restricted'
    (root / 'privacy-rules.json').write_text('{"schema": 1, "rules": ', encoding='utf-8')  # unparseable
    honoured(monkeypatch, root, own={root / 'privacy-floor': USERS_MODIFY_FILE})  # the floor folder fails
    view = privacy.open_store_view(root, 'win32')
    assert view.trusted and view.trust_for_fields(LOCAL) == 'machine'
    assert [view.rule_for(level) for level in privacy.LEVELS] == ['machine'] * 3
    assert view.floor_for_root(project) is None
    for broken in ({'schema': 2, 'destinations': {}}, {'schema': True, 'destinations': {}}, {'schema': 1}, []):
        (root / 'trust.json').write_text(json.dumps(broken), encoding='utf-8')
        assert privacy.open_store_view(root, 'win32').trust_for_identity(identity_of(LOCAL)) == 'open', broken
    (root / 'trust.json').unlink()
    assert privacy.open_store_view(root, 'win32').trust_for_fields(LOCAL) == 'open'


def test_duplicate_key_file_fails_closed(monkeypatch, tmp_path):
    """T8 review M5: a store file holding a key twice (any depth) is unparseable here, as to the helper (which then
    takes only a reset): the fail-closed table, never the last value."""
    project = config(tmp_path / 'project', [('data/', 'own')])
    root = write_store(tmp_path / 'machine-store', trust=[entry(LOCAL, 'machine')],
                       floors=[(PROJECT, [project], {'data/': 'own'})])
    honoured(monkeypatch, root)
    view = privacy.open_store_view(root, 'win32')
    assert view.trust_for_fields(LOCAL) == 'machine' and view.rule_for('own') == 'org'
    assert view.floor_for_root(project) == Floor({'data/': 'own'})
    trust = (root / 'trust.json').read_text(encoding='utf-8')
    (root / 'trust.json').write_text(trust.replace('{"schema": 1, ', '{"schema": 1, "destinations": {}, ', 1),
                                     encoding='utf-8')
    (root / 'privacy-rules.json').write_text('{"schema": 1, "rules": {"own": "machine", "own": "org"}}',
                                             encoding='utf-8')
    floor = root / 'privacy-floor' / 'floor-0.json'
    floor.write_text(floor.read_text(encoding='utf-8').replace('{"data/": "own"}', '{"data/": "own", "data/": "own"}'),
                     encoding='utf-8')
    view = privacy.open_store_view(root, 'win32')
    assert view.trust_for_fields(LOCAL) == 'open'
    assert [view.rule_for(level) for level in privacy.LEVELS] == ['machine'] * 3
    assert view.floor_for_root(project) is None
    (root / 'store.json').write_text('{"schema": 1, "sudoTimestamp": "global", "sudoTimestamp": "tty"}',
                                     encoding='utf-8')
    assert store_reader._parsed(root / 'store.json') is None  # POSIX elevation reads it the same way


def test_unknown_identity_open(monkeypatch, tmp_path):
    view = trusted_store(monkeypatch, tmp_path, trust=[entry(LOCAL, 'machine')])
    assert view.trust_for_fields(LOCAL._replace(base_url='http://127.0.0.1:8081/v1')) == 'open'
    assert view.trust_for_fields(CLOUD) == 'open'
    assert view.trust_for_identity('0' * 64) == 'open'


def test_missing_rule_machine(monkeypatch, tmp_path):
    view = trusted_store(monkeypatch, tmp_path, rules={'schema': 1, 'rules': {'own': 'open', 'personal': 'all',
                                                                               'Own': 'open', 'restricted': ['org']}})
    assert [view.rule_for(level) for level in privacy.LEVELS] == ['open', 'machine', 'machine']
    view = trusted_store(monkeypatch, tmp_path / 'second', rules=None)
    assert [view.rule_for(level) for level in privacy.LEVELS] == ['machine'] * 3


def test_trust_for_fields_matches_identity(monkeypatch, tmp_path):
    view = trusted_store(monkeypatch, tmp_path, trust=[entry(LOCAL, 'machine'), entry(CLOUD, 'org')])
    assert view.trust_for_fields(LOCAL) == 'machine' and view.trust_for_fields(CLOUD) == 'org'
    assert view.trust_for_fields(LOCAL._replace(base_url='HTTP://127.0.0.1:8080/v1/?q=1')) == 'machine'  # one form
    assert view.trust_for_fields(LOCAL._replace(start=('llama-server', '--port', '8080'))) == 'open'
    assert view.trust_for_fields(LOCAL._replace(base_url='http://127.0.0.1:99999/v1')) == 'open'  # unreadable port


def test_trust_for_identity_matches_entry(monkeypatch, tmp_path):
    view = trusted_store(monkeypatch, tmp_path, trust=[entry(CLOUD, 'org')])
    assert view.trust_for_identity(identity_of(CLOUD)) == 'org'
    assert NoTrustedStore('absent').trust_for_identity(identity_of(CLOUD)) == 'open'  # R23 recipients


def test_d7_legacy_key_does_not_depend_on_display_metadata():
    item = {'level': 'org', 'fields': json.loads(identity_json(CLOUD))}
    assert store_reader._entry_trust(identity_of(CLOUD), item) == 'org'
    item['fields']['billing'] = 'key'
    assert store_reader._entry_trust(identity_of(CLOUD), item) == 'org'
    item['fields']['billing'] = 'unknown'
    assert store_reader._entry_trust(identity_of(CLOUD), item) is None


def test_d7_key_digest_is_legacy_and_plan_needs_its_own_grant(tmp_path, monkeypatch):
    fields = DestinationFields('pi', 'openai', 'https://example.org:443/v1', 'api', (), 'owner',
                               (('https', 'https://proxy.example.org:443/v1'),), ('serve',), True)
    legacy = ('{"account":"owner","api":"api","baseUrl":"https://example.org:443/v1","harness":"pi",'
              '"headers":[],"keyless":true,"provider":"openai","proxy":[["https","https://proxy.example.org:443/v1"]],'
              '"start":["serve"]}')
    assert identity_json(fields) == legacy
    assert store_reader.fields_from_record(json.loads(legacy)) == fields
    assert store_reader.fields_from_record(dict(json.loads(legacy), billing='key')) == fields
    plan = fields._replace(billing='plan')
    assert json.loads(identity_json(plan)) == dict(json.loads(legacy), billing='plan')
    assert store_reader.fields_from_record(json.loads(identity_json(plan))) == plan
    assert identity_of(plan) != identity_of(fields)
    view = trusted_store(monkeypatch, tmp_path, trust=[entry(fields, 'machine'), entry(plan, 'org')])
    assert view.trust_for_fields(fields) == 'machine'
    assert view.trust_for_fields(plan) == 'org'
    for changed in (plan._replace(proxy=()), plan._replace(start=()), plan._replace(keyless=False),
                    plan._replace(account=None)):
        assert view.trust_for_fields(changed) == 'open'


@pytest.mark.parametrize('bad', [None, 'unknown', 'other', '', 'KEY', False, 1, [], {}])
def test_d7_malformed_billing_never_inherits_a_grant(monkeypatch, tmp_path, bad):
    stored = entry(CLOUD, 'machine')
    stored[identity_of(CLOUD)]['fields']['billing'] = bad
    view = trusted_store(monkeypatch, tmp_path, trust=[stored, entry(LOCAL, 'org')])
    assert view.trust_for_fields(CLOUD) == 'open'
    assert view.trust_for_identity(identity_of(CLOUD)) == 'open'
    assert view.trust_for_fields(LOCAL) == 'org'
    assert view.trust_for_fields(LOCAL._replace(billing=bad)) == 'open'
    with pytest.raises(privacy.ResolveRefused):
        identity_of(LOCAL._replace(billing=bad))


@pytest.mark.parametrize('where, extra', [('fields', {'billing': 'plan'}), ('fields', {'Billing': 'plan'}),
                                          ('entry', {'billing': 'plan'}), ('fields', {'extra': True})])
def test_d7_wrong_digest_or_extra_fields_never_grant(monkeypatch, tmp_path, where, extra):
    stored = entry(CLOUD, 'machine')
    record = stored[identity_of(CLOUD)]
    (record['fields'] if where == 'fields' else record).update(extra)
    view = trusted_store(monkeypatch, tmp_path, trust=[stored])
    assert view.trust_for_fields(CLOUD) == 'open'
    assert view.trust_for_fields(CLOUD._replace(billing='plan')) == 'open'


def test_d7_plan_grant_with_billing_stripped_cannot_be_reused(monkeypatch, tmp_path):
    plan = CLOUD._replace(provider='openai', billing='plan')
    raw = entry(plan, 'machine')
    del raw[identity_of(plan)]['fields']['billing']
    view = trusted_store(monkeypatch, tmp_path, trust=[raw])
    assert view.trust_for_fields(plan) == view.trust_for_fields(plan._replace(billing='key')) == 'open'


def test_d7_duplicate_billing_fails_closed(monkeypatch, tmp_path):
    plan = CLOUD._replace(provider='openai', billing='plan')
    root = write_store(tmp_path / 'machine-store', trust=[entry(plan, 'machine')])
    honoured(monkeypatch, root)
    path = root / 'trust.json'
    raw = path.read_text(encoding='utf-8')
    assert raw.count('"billing": "plan"') == 1
    path.write_text(raw.replace('"billing": "plan"', '"billing": "key", "billing": "plan"'), encoding='utf-8')
    assert privacy.open_store_view(root, 'win32').trust_for_fields(plan) == 'open'


def test_entry_key_not_matching_fields_is_open(monkeypatch, tmp_path):
    stolen = entry(LOCAL._replace(base_url='http://127.0.0.1:9999/v1'), 'machine', key=identity_of(LOCAL))
    malformed = entry(CLOUD, 'machine')
    malformed[identity_of(CLOUD)]['fields']['start'] = 'llama-server'  # not a list
    bad_level = entry(LOCAL._replace(api='ollama'), 'everything')
    view = trusted_store(monkeypatch, tmp_path, trust=[stolen, malformed, bad_level,
                                                       entry(LOCAL._replace(keyless=True), 'org')])
    assert view.trust_for_fields(LOCAL) == 'open' and view.trust_for_identity(identity_of(LOCAL)) == 'open'
    assert view.trust_for_fields(LOCAL._replace(base_url='http://127.0.0.1:9999/v1')) == 'open'
    assert view.trust_for_fields(CLOUD) == 'open' and view.trust_for_fields(LOCAL._replace(api='ollama')) == 'open'
    assert view.trust_for_fields(LOCAL._replace(keyless=True)) == 'org'  # a good entry beside them still counts


def test_env_cannot_move_store(monkeypatch, tmp_path):
    program_data = tmp_path / 'program-data'
    root = write_store(program_data / 'sinter', trust=[entry(LOCAL, 'machine')])
    redirect = write_store(tmp_path / 'redirect' / 'sinter', trust=[entry(LOCAL, 'open')])
    monkeypatch.setattr(privacy, 'KNOWN_FOLDER', lambda folder: program_data)
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', privacy.store_root)
    honoured(monkeypatch, root)
    for name in ('ProgramData', 'ALLUSERSPROFILE', 'SINTER_STORE', 'SINTER_STORE_ROOT', 'SINTER_HOME', 'SINTER_STATE'):
        monkeypatch.setenv(name, str(redirect.parent))
    view = privacy.current_store('win32')
    assert view.trusted and view.root == root and view.trust_for_fields(LOCAL) == 'machine'


def test_open_store_view_returns_trusted_branch(monkeypatch, tmp_path):
    root = write_store(tmp_path / 'machine-store', trust=[entry(LOCAL, 'machine')])
    honoured(monkeypatch, root)
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', lambda platform: root)
    view = privacy.current_store('win32')
    assert isinstance(view, store_reader.TrustedStore) and (view.trusted, view.reason) == (True, None)
    assert view.trust_for_fields(LOCAL) == 'machine' and view.rule_for('own') == 'org'


def test_floor_at_pinned_root(monkeypatch, tmp_path):
    project = config(tmp_path / 'project', [('data/', 'own')])
    view = trusted_store(monkeypatch, tmp_path, floors=[(PROJECT, [project], {'data/': 'own', 'notes/': 'personal'})])
    assert view.floor_for_root(project) == Floor({'data/': 'own', 'notes/': 'personal'})
    assert view.floor_for_root(Path(str(project).upper())) == Floor({'data/': 'own', 'notes/': 'personal'})  # folded
    assert view.floor_for_root(project / 'data') is None
    assert level_of(data_file(project), view, 'win32') == 'own'


def test_identity_forged_root_stays_restricted(monkeypatch, tmp_path):
    project = config(tmp_path / 'project', [('data/', 'own')])
    (project / '.sinter-project').write_text('marker:' + 'c' * 32, encoding='utf-8')
    view = trusted_store(monkeypatch, tmp_path, floors=[('marker:' + 'c' * 32, [project], {'data/': 'own'})])
    forged = config(tmp_path / 'forged', [('data/', 'own')])
    (forged / '.sinter-project').write_bytes((project / '.sinter-project').read_bytes())
    assert view.floor_for_root(forged) is None
    assert level_of(data_file(forged), view, 'win32') == 'restricted'


def test_recorded_root_keeps_floor_after_marker_edit(monkeypatch, tmp_path):
    project = config(tmp_path / 'project', [('data/', 'own')])
    (project / '.sinter-project').write_text('marker:' + 'c' * 32, encoding='utf-8')
    view = trusted_store(monkeypatch, tmp_path, floors=[('marker:' + 'c' * 32, [project], {'data/': 'own'})])
    (project / '.sinter-project').write_text('marker:' + 'd' * 32, encoding='utf-8')
    assert view.floor_for_root(project) == Floor({'data/': 'own'})
    assert level_of(data_file(project), view, 'win32') == 'own'


def test_moved_project_restricted_until_repointed(monkeypatch, tmp_path):
    old = tmp_path / 'old-place'
    moved = config(tmp_path / 'new-place', [('data/', 'own')])
    view = trusted_store(monkeypatch, tmp_path, floors=[(PROJECT, [old], {'data/': 'own'})])
    assert view.floor_for_root(moved) is None
    assert level_of(data_file(moved), view, 'win32') == 'restricted'
    record = view.floor_by_identity(PROJECT)  # the re-point offer finds it; nothing lowers by identity
    assert record == store_reader.FloorRecord(PROJECT, (str(old),), {'data/': 'own'})
    assert view.floor_by_identity('git:' + 'f' * 40) is None
    view = trusted_store(monkeypatch, tmp_path, floors=[(PROJECT, [old, moved], {'data/': 'own'})])  # re-pointed
    assert level_of(data_file(moved), view, 'win32') == 'own'


def test_worktree_listed_at_pinned_root_matches(monkeypatch, tmp_path):
    """Ruling T5 I1 (interim): a worktree matched only through `git worktree list` keeps the floor's patterns, each
    raised to `restricted` (git's list rests on user-writable files); only the pinned root itself lowers."""
    project = config(tmp_path / 'project', [('data/', 'own')])
    worktree = config(tmp_path / 'worktree', [('data/', 'own')])
    (worktree / '.git').write_text(f'gitdir: {project}/.git/worktrees/worktree\n', encoding='utf-8')
    view = trusted_store(monkeypatch, tmp_path, floors=[(PROJECT, [project], {'data/': 'own'})])
    calls = []

    def git(argv):
        calls.append(argv)
        return porcelain(project.as_posix(), worktree.as_posix())
    monkeypatch.setattr(store_reader, 'GIT', git)
    assert view.floor_for_root(worktree) == Floor({'data/': 'restricted'})
    assert level_of(data_file(worktree), view, 'win32') == 'restricted'
    assert calls == [['-C', str(project), 'worktree', 'list', '--porcelain']]  # once per pinned root per view
    assert view.floor_for_root(project) == Floor({'data/': 'own'})
    assert level_of(data_file(project), view, 'win32') == 'own'


def test_listed_forged_or_stale_worktree_stays_restricted(monkeypatch, tmp_path):
    """T5 review I1 probes: a forged `.git/worktrees/*/gitdir` makes git list any folder X; a folder made again at a
    stale (prunable) worktree path W is listed too. Both borrow the floor's patterns only as `restricted`."""
    project = config(tmp_path / 'project', [('data/', 'own')])
    forged = config(tmp_path / 'forged', [('data/', 'own')])
    stale = config(tmp_path / 'stale', [('data/', 'own')])
    for folder in (forged, stale):
        (folder / '.git').write_text(f'gitdir: {project}/.git/worktrees/{folder.name}\n', encoding='utf-8')
    view = trusted_store(monkeypatch, tmp_path, floors=[(PROJECT, [project], {'data/': 'own', 'notes/': 'personal'})])
    listing = porcelain(project.as_posix(), forged.as_posix()) + \
        f'worktree {stale.as_posix()}\nHEAD {"b" * 40}\ndetached\nprunable gitdir file points to non-existent location\n\n'
    monkeypatch.setattr(store_reader, 'GIT', lambda argv: listing)
    for folder in (forged, stale):
        assert view.floor_for_root(folder) == Floor({'data/': 'restricted', 'notes/': 'restricted'}), folder.name
        assert level_of(data_file(folder), view, 'win32') == 'restricted', folder.name
    assert level_of(data_file(project), view, 'win32') == 'own'


def test_several_floor_files_for_one_project_fail_closed(monkeypatch, tmp_path):
    """T5 review M4: one floor file per project (T8 writes it so); two for one project -> neither counts."""
    project = config(tmp_path / 'project', [('data/', 'own')])
    other = config(tmp_path / 'other', [('data/', 'own')])
    floors = [(PROJECT, [project], {'data/': 'own'}), (PROJECT, [project], {'notes/': 'own'}),
              ('git:' + 'e' * 40, [other], {'data/': 'own'})]
    view = trusted_store(monkeypatch, tmp_path, floors=floors)
    assert view.floor_for_root(project) is None
    assert level_of(data_file(project), view, 'win32') == 'restricted'
    assert view.floor_by_identity(PROJECT) is None
    assert view.floor_for_root(other) == Floor({'data/': 'own'})  # a project with one file keeps its floor


@pytest.mark.skipif(os.name != 'nt', reason='only Windows looks for a program in the folder it runs in')
def test_a_git_program_in_the_project_is_not_the_one_that_runs(monkeypatch, tmp_path):
    shutil.copyfile(Path(os.environ['SYSTEMROOT'], 'System32', 'whoami.exe'), tmp_path / 'git.exe')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('NoDefaultCurrentDirectoryInExePath', '')  # taken back after the test
    monkeypatch.delenv('NoDefaultCurrentDirectoryInExePath')
    assert store_reader._git(['--version']).startswith('git version')


def test_forged_gitdir_borrows_nothing(monkeypatch, tmp_path):
    project = tmp_path / 'project'
    worktree = tmp_path / 'worktree'
    forged = config(tmp_path / 'forged', [('data/', 'own')])
    (forged / '.git').write_text(f'gitdir: {project}/.git/worktrees/worktree\n', encoding='utf-8')
    plain = config(tmp_path / 'plain', [('data/', 'own')])
    view = trusted_store(monkeypatch, tmp_path, floors=[(PROJECT, [project], {'data/': 'own'})])
    monkeypatch.setattr(store_reader, 'GIT', lambda argv: porcelain(project.as_posix(), worktree.as_posix()))
    assert view.floor_for_root(forged) is None
    assert level_of(data_file(forged), view, 'win32') == 'restricted'

    def failing_git(argv):
        raise subprocess.CalledProcessError(128, 'git')
    monkeypatch.setattr(store_reader, 'GIT', failing_git)
    assert store_reader.open_store(view.root, 'win32').floor_for_root(forged) is None  # git fails: nothing borrowed
    monkeypatch.setattr(store_reader, 'GIT', lambda argv: pytest.fail('no .git file: git never runs'))
    assert view.floor_for_root(plain) is None


def test_elevation_verdict_once_per_process(monkeypatch, tmp_path):
    """T4 review M4: no sudo spawn per guard call; the files stay uncached (a second open reads them again)."""
    root = write_store(tmp_path / 'machine-store', trust=[entry(LOCAL, 'machine')])
    (root / 'store.json').write_text(json.dumps({'schema': 1, 'sudoTimestamp': 'tty'}), encoding='utf-8')
    probes = []
    monkeypatch.setattr(honour, 'posix_verdict', lambda path, stat_of=None: None)
    monkeypatch.setattr(honour, 'TOKEN_ELEVATED', lambda: False)
    monkeypatch.setattr(honour, 'SUDO_PROBE', lambda: probes.append(1) or 1)
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', lambda platform: root)
    assert privacy.current_store('linux').trust_for_fields(LOCAL) == 'machine'
    write_store(root, trust=[entry(LOCAL, 'org')])
    assert privacy.current_store('linux').trust_for_fields(LOCAL) == 'org'
    assert probes == [1]


def test_store_module_imports_no_sessions_module():
    code = ('import sys; sys.path.insert(0, sys.argv[1]); before = set(sys.modules); import outside_hook_store; '
            'print(sorted(m for m in set(sys.modules) - before if m.split(".")[0] not in sys.stdlib_module_names '
            'and not m.startswith("outside_hook_")))')
    ran = subprocess.run([sys.executable, '-I', '-c', code, str(SKILL)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == '[]'


def test_conftest_refuses_real_seams(tmp_path):
    for seam in ('SDDL_OF', 'ATTRIBUTES_OF', 'REGISTRY_DWORD', 'TOKEN_ELEVATED', 'BUILTIN_ADMIN', 'SUDO_PROBE'):
        with pytest.raises(AssertionError, match=f'outside_hook_honour.{seam}'):
            getattr(honour, seam)(tmp_path)
    with pytest.raises(AssertionError, match='outside_hook_store.GIT'):
        store_reader.GIT(['--version'])
    assert store_reader._ELEVATION == {}
    assert privacy.current_store('win32').reason == 'absent'  # the conftest root: an absent temp folder
    os.makedirs(privacy.STORE_ROOT_OF('win32'))
    with pytest.raises(AssertionError, match='touched the real outside_hook_honour'):
        privacy.current_store('win32')
