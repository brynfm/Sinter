"""D23 private-run gate on a trusted store (j325 S1 T13; plan R8, R24; spec D1; PRIV S3, S4, m3): the trusted branch
judged through `trust set`'s own resolve (T11 resolve_destination), and the result folder taking the store the gate
judged (j277 T12 review M2).

Stores are tmp folders judged as on Windows through the honour stubs (test_trust_store.honoured); Pi is the fake one
(test_pi_private.local_setup, the rig). No real store, ACL, registry or git."""
import json
import sys

import outside_hook_privacy as privacy
import sessions_pi
import sessions_pi_private as private
import sessions_trust_cli as trust_cli
from outside_hook_privacy import NoTrustedStore
from test_pi_private import ABSENT, MODEL_ID, ORG, gate_on, local_setup, pi_models, private_run, refused
from test_pi_private import rig  # noqa: F401 - rig: the fake Pi run fixture
from test_pi_server import machine  # noqa: F401 - machine: the fake PC fixture the rig takes
from test_trust_store import PROJECT, RULES, _sddl, config, data_file, entry, honoured, write_store

MARKER = 'marker:' + 'c' * 32


def destination(name):
    """The fields `trust set <name>` confirms (T11): the gate's own resolve, so the key it looks up."""
    return trust_cli.resolve_destination(name, {})


def trusted_view(monkeypatch, tmp_path, trusts, rules=RULES, floors=(), root_sddl=None):
    """tmp store: trust.json from {DEST: level}, privacy-rules.json, floors; its view as the gate gets it (win32)."""
    trust = [entry(destination(name), level) for name, level in trusts.items()]
    root = write_store(tmp_path / 'machine-store', trust=trust, rules=rules, floors=floors)
    honoured(monkeypatch, root, root_sddl=root_sddl)
    return privacy.open_store_view(root, 'win32')


def project_with(tmp_path, pattern, level, floor=True):
    """tmp/proj: privacy.json marks `pattern` at `level`; the floor pins it at this root unless `floor` is False."""
    project = config(tmp_path / 'proj', [(pattern, level)])
    return project, ([(PROJECT, [project], {pattern: level})] if floor else [])


def below(level, rule, trust, model='orgm'):
    return private.BELOW_RULE.format(level=level, rule=rule, model=model, trust=trust)


# -- the trusted branch: trust for the resolved fields against the level's rule -------------------------------------


def test_gate_machine_entry_reads_restricted(monkeypatch, tmp_path, deny_settings):
    local_setup()
    project, floors = project_with(tmp_path, 'data/', 'restricted')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'machine'}, floors=floors)
    passed = gate_on(data_file(project), 'orgm', view, deny_settings)  # a cloud entry: S4 would refuse it
    assert (passed.level, passed.trust) == ('restricted', 'machine')
    assert passed.fields == destination('pi:orgm')  # one resolve: the fields judged are the ones trust set confirmed
    assert list(passed.provider_object['providers']) == [ORG]


def test_gate_org_entry_refused_restricted_named(monkeypatch, tmp_path, deny_settings):
    local_setup()
    project, floors = project_with(tmp_path, 'data/', 'restricted')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org'}, floors=floors)
    text = refused('refused-level', gate_on, data_file(project), 'orgm', view, deny_settings)
    assert text == below('restricted', 'machine', 'org')  # names the level and the model's trust


def test_gate_org_entry_reads_own(monkeypatch, tmp_path, deny_settings):
    local_setup()
    project, floors = project_with(tmp_path, 'data/', 'own')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org'}, floors=floors)
    passed = gate_on(data_file(project), 'orgm', view, deny_settings)
    assert (passed.level, passed.trust) == ('own', 'org')


def test_gate_unmarked_path_is_restricted(monkeypatch, tmp_path, deny_settings):
    """S3: under no mark, outside every project or inside one, the level is `restricted`."""
    local_setup()
    project, floors = project_with(tmp_path, 'data/', 'own')
    loose = project / 'notes' / 'a.csv'
    loose.parent.mkdir()
    loose.write_text('a\n1\n', encoding='utf-8')
    outside = tmp_path / 'private-data' / 'people.csv'
    outside.parent.mkdir()
    outside.write_text('name\nA\n', encoding='utf-8')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org', 'pi:qwen': 'machine'}, floors=floors)
    for source in (loose, outside):
        text = refused('refused-level', gate_on, source, 'orgm', view, deny_settings)
        assert text == below('restricted', 'machine', 'org')
        passed = gate_on(source, 'qwen', view, deny_settings)
        assert (passed.level, passed.trust) == ('restricted', 'machine')


def test_gate_url_change_is_open(monkeypatch, tmp_path, deny_settings):
    """The entry's address edited in Pi's models.json after `trust set`: another identity, so `open`."""
    local_setup()
    project, floors = project_with(tmp_path, 'data/', 'own')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'machine'}, floors=floors)
    assert gate_on(data_file(project), 'orgm', view, deny_settings).trust == 'machine'
    moved = 'https://org.example.net/v1'
    pi_models({ORG: {'baseUrl': moved, 'api': 'openai-completions', 'models': [{'id': MODEL_ID}]}})
    text = refused('refused-level', gate_on, data_file(project), 'orgm', view, deny_settings)
    assert text == below('own', 'org', 'open')


# -- no trusted store, or a bad file in a trusted one ---------------------------------------------------------------


def test_gate_untrusted_store_uses_s4(monkeypatch, tmp_path, deny_settings):
    """Store present, honour fails: S4 (local entries only, trust `machine`); its trust.json, floors count nothing."""
    local_setup()
    project, floors = project_with(tmp_path, 'data/', 'own')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'machine', 'pi:qwen': 'org'}, floors=floors,
                        root_sddl=_sddl('user_created.txt'))
    assert isinstance(view, NoTrustedStore) and view.reason == 'untrusted'
    text = refused('refused-local-only', gate_on, data_file(project), 'orgm', view, deny_settings)
    assert 'private data goes only to a local model' in text
    passed = gate_on(data_file(project), 'qwen', view, deny_settings)
    assert (passed.level, passed.trust) == ('restricted', 'machine')  # S4: every mark restricted, local entry machine


def test_gate_bad_rules_file_is_table_not_s4(monkeypatch, tmp_path, deny_settings):
    """PRIV m3: store honoured, rules file unparseable or a level's key missing -> rule `machine` (D1 table); trust
    still read from trust.json, so a cloud entry trusted `machine` passes where S4 would refuse it."""
    local_setup()
    project, floors = project_with(tmp_path, 'data/', 'own')
    for rules in ('{"schema": 1, "rules": ', json.dumps({'schema': 1, 'rules': {'personal': 'org'}})):
        view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org'}, rules=None, floors=floors)
        (view.root / 'privacy-rules.json').write_text(rules, encoding='utf-8')
        assert view.trusted and view.rule_for('own') == 'machine'
        text = refused('refused-level', gate_on, data_file(project), 'orgm', view, deny_settings)
        assert text == below('own', 'machine', 'org')
        view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'machine'}, rules=None, floors=floors)
        passed = gate_on(data_file(project), 'orgm', view, deny_settings)
        assert (passed.level, passed.trust) == ('own', 'machine')


def test_gate_unconfirmed_mark_needs_machine(monkeypatch, tmp_path, deny_settings):
    """A privacy.json mark the floor does not hold counts `restricted` (spec: an unconfirmed mark)."""
    local_setup()
    project, _ = project_with(tmp_path, 'data/', 'own', floor=False)
    floors = [(PROJECT, [project], {'notes/': 'own'})]  # a floor at this root, without data/
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org'}, floors=floors)
    assert refused('refused-level', gate_on, data_file(project), 'orgm', view, deny_settings) == \
        below('restricted', 'machine', 'org')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'machine'}, floors=floors)
    passed = gate_on(data_file(project), 'orgm', view, deny_settings)
    assert (passed.level, passed.trust) == ('restricted', 'machine')
    held = [(PROJECT, [project], {'notes/': 'own', 'data/': 'own'})]  # control: the same floor holding data/
    passed = gate_on(data_file(project), 'orgm', trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org'}, floors=held),
                     deny_settings)
    assert (passed.level, passed.trust) == ('own', 'org')


def test_gate_identity_only_floor_needs_machine(monkeypatch, tmp_path, deny_settings):
    """R8: a floor matching by identity only (moved folder, copied marker) lowers nothing until re-pointed."""
    local_setup()
    old = tmp_path / 'old-place'
    moved = config(tmp_path / 'new-place', [('data/', 'own')])
    (moved / '.sinter-project').write_text(MARKER, encoding='utf-8')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org'}, floors=[(MARKER, [old], {'data/': 'own'})])
    assert refused('refused-level', gate_on, data_file(moved), 'orgm', view, deny_settings) == \
        below('restricted', 'machine', 'org')
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'machine'}, floors=[(MARKER, [old], {'data/': 'own'})])
    assert gate_on(data_file(moved), 'orgm', view, deny_settings).level == 'restricted'
    view = trusted_view(monkeypatch, tmp_path, {'pi:orgm': 'org'}, floors=[(MARKER, [old, moved], {'data/': 'own'})])
    passed = gate_on(data_file(moved), 'orgm', view, deny_settings)  # re-pointed through the helper
    assert (passed.level, passed.trust) == ('own', 'org')


# -- the result folder takes the store the gate judged (R24) --------------------------------------------------------


def floor_only_project(tmp_path):
    """tmp/proj: a git project with no privacy.json; data/people.csv and data/sub/x.csv."""
    root = tmp_path / 'proj'
    (root / '.git').mkdir(parents=True)
    (root / 'data' / 'sub').mkdir(parents=True)
    (root / 'data' / 'sub' / 'x.csv').write_text('a\n1\n', encoding='utf-8')
    return root, data_file(root)


def test_result_dir_floor_only_mark_inside_floor_folder(monkeypatch, tmp_path):
    root, source = floor_only_project(tmp_path)
    view = trusted_view(monkeypatch, tmp_path, {}, floors=[(PROJECT, [root], {'data/': 'own'})])
    assert not (root / privacy.CONFIG).exists()
    assert private.result_dir(source, 'j7-1', view) == root / 'data' / 'pi-out' / 'j7-1'
    assert private.result_dir(root / 'data' / 'sub' / 'x.csv', 'j7-2', view) == root / 'data' / 'pi-out' / 'j7-2'
    text = refused('refused-out', private.result_dir, source, 'j7-1', ABSENT)  # without the store: under no mark
    assert 'under no mark' in text
    pattern = [(PROJECT, [root], {'data/people.csv': 'own'})]  # a floor-only file pattern: no folder for the result
    text = refused('refused-out', private.result_dir, source, 'j7-3', trusted_view(monkeypatch, tmp_path, {},
                                                                                     floors=pattern))
    assert 'by file or pattern only' in text


def test_result_dir_uses_the_gate_store(rig, tmp_path, monkeypatch, capsys):
    """One store per run: the store read again after prepare_private (here: gone) leaves the result folder as gated."""
    root, source = floor_only_project(tmp_path)
    gated = trusted_view(monkeypatch, tmp_path, {'pi:qwen': 'org'}, floors=[(PROJECT, [root], {'data/': 'own'})])
    where = [gated.root]
    monkeypatch.setattr(privacy, 'current_store',
                        lambda platform=sys.platform: privacy.open_store_view(where[0], 'win32'))
    original = sessions_pi.prepare_private

    def gate_then_swap(*args):
        prep = original(*args)
        where[0] = tmp_path / 'machine-store-moved'  # absent: the floor no longer seen
        return prep

    monkeypatch.setattr(sessions_pi, 'prepare_private', gate_then_swap)
    assert private_run(rig, want='result', out=False, source=source) == 0, capsys.readouterr().out
    config_file = json.loads((rig.state / 'runs' / 'j7-1.private.json').read_text(encoding='utf-8'))
    assert config_file['resultDir'] == str(root / 'data' / 'pi-out' / 'j7-1')
    record = rig.record()
    assert (record['level'], record['trust'], record['want']) == ('own', 'org', 'result')
