"""docs/third-party/sources.json: what a batch may trust in it and what it may change."""
import json
from pathlib import Path

import pytest

from helpers import ROOT
from sinterlib.config import Refusal
from sinterlib.outside_sources import Seen, covers, is_carried, load, pin, pin_hash, seen_since, updated

LIST = ROOT / 'docs' / 'third-party' / 'sources.json'
PAGES = ROOT / 'skills' / 'toolbox' / 'skill' / 'tools'
COPIED_AS = {'blender-skills': 'blender'}  # a page about a copy Sinter keeps under another name
OLD, NEW = 'a' * 40, 'b' * 40
ROW = {'name': 'x', 'carried': 'copy', 'channel': 'git', 'upstream': 'https://x.example/x', 'asset': '', 'pin_file': 'page.md',
       'pin_pattern': 'checkout ([0-9a-f]{40})', 'hash_pattern': '', 'pin': '', 'shipped': ['.'],
       'not_carried': [], 'red_flag_paths': [], 'with_packages': [], 'move_steps': [], 'smoke': '', 'held_for': '', 'seen': [{'version': OLD, 'hash': OLD, 'date': '2026-01-01'}],
       'verdict': '', 'verdict_version': '', 'verdict_date': '', 'last_turn': '', 'held_since': '', 'held_count': 0, 'files_seen': {}, 'places': {}}
CAPS = {'packet_tokens': 1, 'batch_tokens': 1, 'large_tokens': 1, 'min_age_days': 1}


def text(*rows: dict) -> str:
    return json.dumps({'caps': CAPS, 'sources': list(rows)}, indent=2) + '\n'


def loaded(tmp_path: Path, **more):
    path = tmp_path / 'sources.json'
    path.write_text(text({**ROW, **more}), encoding='utf-8')
    return load(path)[1][0]


@pytest.mark.skipif(not LIST.exists(), reason='a clone of shared holds no docs/')
def test_the_committed_list_loads_covers_every_source_and_finds_each_pin():
    _, rows = load(LIST)
    for row in rows:
        assert pin(row, ROOT)
        assert bool(pin_hash(row, ROOT)) == (row.channel not in ('git', 'plugin'))
        # without it each batch reads the whole plugin as new; only `--record` writes one, by hand it would pass for read
        assert row.channel != 'plugin' or row.places.get(pin(row, ROOT))
    expected = {path.name for path in (ROOT / 'third-party').iterdir() if path.is_dir()}
    expected |= {COPIED_AS.get(path.stem, path.stem) for path in PAGES.glob('*.md')}
    assert expected <= {row.name for row in rows}
    whole = LIST.read_text(encoding='utf-8')
    assert updated(whole, {}) == whole


@pytest.mark.parametrize('field, value', [
    ('carried', 'borrowed'), ('channel', 'ftp'), ('upstream', 'http://x.example'), ('asset', 'x.zip'), ('shipped', []),
    ('shipped', 'skills'), ('pin_pattern', 'no group'), ('pin_pattern', '('), ('hash_pattern', 'no group'), ('pin_file', '../page.md'), ('pin', '1'),
    ('seen', [{'version': '1'}]), ('verdict', 'fine'), ('verdict_date', 'yesterday'), ('last_turn', 'yesterday'), ('held_count', '1'), ('held_for', None), ('files_seen', {'a.js': {'hash': OLD, 'state': 'read'}}), ('files_seen', {'a.js': OLD}), ('places', {'1': ''}), ('extra', ''),
])
def test_a_bad_row_is_refused_by_name_and_field(tmp_path, field, value):
    with pytest.raises(Refusal, match=rf'x\b.*{field}'):
        loaded(tmp_path, **{field: value})


@pytest.mark.parametrize('page, said', [
    ('no commit here', 'no pin'),
    (f'checkout {OLD}\ncheckout {NEW}', 'different pins'),
])
def test_a_page_with_no_pin_or_two_is_refused(tmp_path, page, said):
    (tmp_path / 'page.md').write_text(page, encoding='utf-8')
    with pytest.raises(Refusal, match=said):
        pin(loaded(tmp_path), tmp_path)


def test_a_pin_comes_from_its_page_even_named_twice_or_from_the_row(tmp_path):
    (tmp_path / 'page.md').write_text(f'checkout {OLD}\ncheckout {OLD}', encoding='utf-8')
    assert pin(loaded(tmp_path), tmp_path) == OLD
    assert pin(loaded(tmp_path, pin_file='', pin_pattern='', pin='1.2'), tmp_path) == '1.2'
    with pytest.raises(Refusal, match='x: pin'):
        pin(loaded(tmp_path, pin_file='', pin_pattern=''), tmp_path)


def test_a_printed_hash_comes_from_the_page_and_its_absence_is_refused(tmp_path):
    (tmp_path / 'page.md').write_text(f'checkout {OLD}\nsha256 {"c" * 64}', encoding='utf-8')
    assert pin_hash(loaded(tmp_path), tmp_path) == ''
    assert pin_hash(loaded(tmp_path, hash_pattern='sha256 ([0-9a-f]{64})'), tmp_path) == 'c' * 64
    with pytest.raises(Refusal, match='no hash'):
        pin_hash(loaded(tmp_path, hash_pattern='sha512-(.+)'), tmp_path)


def test_an_update_changes_what_a_batch_learned_and_nothing_else():
    before = text(ROW, {**ROW, 'name': 'y'})
    seen = (Seen(OLD, OLD, '2026-01-01'), Seen(NEW, NEW, '2026-01-08'))
    after = json.loads(updated(before, {'x': {'seen': seen_since(seen, NEW), 'verdict': 'pass', 'held_count': 1}}))
    expected = json.loads(before)
    expected['sources'][0].update(seen=[{'version': NEW, 'hash': NEW, 'date': '2026-01-08'}], verdict='pass', held_count=1)
    assert after == expected
    assert seen_since(seen, 'unknown') == seen


@pytest.mark.parametrize('changes', [{'x': {'pin': '2'}}, {'x': {'red_flag_paths': []}}, {'x': {'held_for': ''}}, {'z': {'verdict': 'pass'}},
                                     {'x': {'verdict': 'fine'}}])
def test_an_update_of_anything_else_is_refused(changes):
    with pytest.raises(Refusal):
        updated(text(ROW), changes)


@pytest.mark.parametrize('pattern, path, inside', [
    ('.', 'any/a.md', True), ('skills/x', 'skills/x/a.md', True), ('skills/x/', 'Skills/X/a.md', True),
    ('skills/x', 'skills/xy/a.md', False), ('LICENSE', 'LICENSE', True), ('*/agents/*', 'a/b/agents/c/d.md', True),
])
def test_a_path_entry_is_a_file_a_folder_or_a_glob(pattern, path, inside):
    assert covers((pattern,), path) is inside


def test_what_a_page_leaves_out_is_left_out_under_its_own_case_only(tmp_path):
    source = loaded(tmp_path, shipped=['s'], not_carried=['*/tests/*'])
    assert [path for path in ('S/a', 's/tests/a', 's/Tests/a', 'x/a') if is_carried(source, path)] == ['S/a', 's/Tests/a']
