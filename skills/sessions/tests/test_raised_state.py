"""The install record and the machine label come from the state folder an old install left, until its state is moved.
Neutral names stand in for the product's (the reader logic must not depend on them)."""
import json

import sessions_raised as raised
import sessions_state


def use_neutral_names(monkeypatch):
    monkeypatch.setattr(raised, 'state_dir', lambda parent: sessions_state.state_dir(parent, 'newname', 'oldname'))
    monkeypatch.setattr(raised, 'RECORD_KEY', 'newkey')
    monkeypatch.setattr(raised, 'OLD_RECORD_KEY', 'oldkey')


def test_record_key_read_old_when_new_absent(tmp_path, monkeypatch):
    use_neutral_names(monkeypatch)
    old = tmp_path / 'oldname'
    old.mkdir()
    (old / 'installed.json').write_text(json.dumps({'oldkey': str(tmp_path / 'checkout')}), encoding='utf-8')
    assert raised.sinter_folder(tmp_path) == tmp_path / 'checkout'
    new = tmp_path / 'newname'
    new.mkdir()
    (new / '.migrated').write_text('', encoding='utf-8')
    (new / 'installed.json').write_text(json.dumps({'newkey': 'here', 'oldkey': 'there'}), encoding='utf-8')
    assert raised.sinter_folder(tmp_path) == raised.Path('here')  # the moved state wins, and its own key first


def test_record_missing_or_unreadable_is_none(tmp_path, monkeypatch):
    use_neutral_names(monkeypatch)
    assert raised.sinter_folder(tmp_path) is None
    (tmp_path / 'oldname').mkdir()
    (tmp_path / 'oldname' / 'installed.json').write_text('[1]', encoding='utf-8')
    assert raised.sinter_folder(tmp_path) is None


def test_machine_label_kept_in_the_old_folder_until_moved(tmp_path, monkeypatch):
    use_neutral_names(monkeypatch)
    (tmp_path / 'oldname').mkdir()
    label = raised.machine_label(tmp_path)
    assert (tmp_path / 'oldname' / raised.MACHINE_LABEL).read_text(encoding='utf-8').strip() == label
    assert not (tmp_path / 'newname').exists()
