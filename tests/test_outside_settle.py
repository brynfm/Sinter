"""What closes a flag of the weekly batch, and what is recorded: replies and rulings put into a folder collect wrote."""
import json

import pytest

from helpers import installer
from sinterlib import outside_settle
from test_outside_publisher import LONG, Npm

sinter = installer()
CORE = 'node_modules/core/'


class Batch(Npm):
    def __init__(self, tmp_path, monkeypatch, capsys):
        super().__init__(tmp_path, monkeypatch)
        monkeypatch.setattr(outside_settle, 'MOVES', True)
        self.capsys = capsys
        self.old, self.new = {'a.js': '1', 'b.js': '1'}, {'a.js': '2', 'b.js': 'fetch(u)'}

    def ids(self, rule: str, path: str = '') -> list[str]:
        return [flag['id'] for flag in self.flags if flag['rule'] == rule and flag['path'].endswith(path)]

    def reply(self, packet: str = 'x', **more) -> None:
        self.put(f'{packet}.reply.json', {'name': 'x', 'verdict': 'pass', 'limits': [], 'security': [], **more})

    def ruling(self, **more) -> None:
        """Every flag passed, unless said otherwise."""
        self.put('x.security.json', {'name': 'x', 'new': '1.1.0', 'passed': [flag['id'] for flag in self.flags], 'limits': [],
                                     'stopped': [], 'our_lines': [], **more})

    def put(self, name: str, value) -> None:
        (self.folder / name).write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf-8')

    def change(self, name: str, change) -> None:
        value = json.loads((self.folder / name).read_text(encoding='utf-8'))
        change(value)
        self.put(name, value)

    def settle(self, *more: str) -> tuple[int, str]:
        return self.settle_as('--settle', *more)

    def settle_as(self, step: str, *more: str) -> tuple[int, str]:
        self.capsys.readouterr()
        code = sinter.main(['packs', step, str(self.folder), *more], sinter_dir=self.world.root)
        return code, self.capsys.readouterr().out


@pytest.fixture
def batch(tmp_path, monkeypatch, capsys):
    return Batch(tmp_path, monkeypatch, capsys)


@pytest.fixture
def ready(batch):
    """Collected, answered by the reader, everything passed by security."""
    batch.run()
    batch.reply()
    batch.ruling()
    return batch


def test_a_reader_closes_no_flag_and_security_only_the_ones_it_names(ready):
    code, out = ready.settle()
    assert (code, out) == (0, 'x: 1.0.0 -> 1.1.0: pass\n')
    network, = ready.ids('network')
    ready.ruling(passed=[flag['id'] for flag in ready.flags if flag['id'] != network])
    code, out = ready.settle()
    number = next(number for number, about in ready.batch['files'].items() if about['path'] == f'{CORE}b.js')
    assert code == 1 and out == f'x: 1.0.0 -> 1.1.0: held: 1 flags open\n  open {network} network {CORE}b.js:1 files/{number}.txt\n'
    (ready.folder / 'x.security.json').unlink()
    code, out = ready.settle()
    assert code == 1 and out.count('  open ') == len(ready.flags)


def test_a_place_the_reader_names_is_open_until_security_rules_on_it(ready):
    ready.reply(security=[{'path': 'package.json', 'line': 3}], limits=[{'rule': 'network', 'path': f'{CORE}b.js', 'line': 1}])
    code, out = ready.settle()
    opened, = (line.split() for line in out.splitlines() if line.startswith('  open '))
    assert code == 1 and opened[2:4] == ['reader', 'package.json:3'] and opened[4].startswith('files/')
    ready.ruling(passed=[*(flag['id'] for flag in ready.flags), opened[1]])
    code, out = ready.settle()
    assert (code, out) == (0, f'x: 1.0.0 -> 1.1.0: limits\n  limits: network {CORE}b.js:1\n')


def test_every_packet_needs_its_reply_and_a_stop_from_either_side_stops(batch):
    batch.new['long.md'] = 'some words of text\n' * 700
    save = batch.world.save
    batch.world.save = lambda: save(packet_tokens=2000)
    batch.run()
    assert len(batch.batch['sources'][0]['packets']) > 1
    batch.ruling()
    batch.settle()
    assert batch.world.learned('x')['last_turn'] == ''
    batch.reply('x-1')
    code, out = batch.settle()
    row = batch.world.learned('x')
    assert (row['last_turn'], row['verdict']) == ('2026-03-10', '')  # read, so it had its turn, settled or not
    assert code == 1 and ' replies missing\n' in out and '  no reply to x-2.md\n' in out and 'no reply to x-1.md' not in out
    batch.reply('x-2', verdict='stop')
    assert batch.settle()[1].startswith('x: 1.0.0 -> 1.1.0: stop\n')
    batch.reply('x-2')
    network, = batch.ids('network')
    batch.ruling(passed=[], stopped=[network])
    assert batch.settle()[0] == 1 and batch.settle()[1].startswith('x: 1.0.0 -> 1.1.0: stop\n')


REPLY = {'name': 'x', 'verdict': 'pass', 'limits': [], 'security': []}


@pytest.mark.parametrize('value, said', [
    ('not json', 'not JSON'), ('{"name": "x", "name": "x"}', 'each name once'), ([], 'not an object'), ({**REPLY, 'name': 'y'}, 'another source'),
    ({**REPLY, 'more': 1}, 'not an object of exactly'), ({**REPLY, 'verdict': 'fine'}, 'verdict'), ({**REPLY, 'verdict': ['pass']}, 'verdict'),
    ({**REPLY, 'security': {}}, 'not a list'), ({**REPLY, 'security': [{'path': 'b.js', 'line': 1}]}, 'did not change'),
    ({**REPLY, 'security': [{'path': ['a'], 'line': 1}]}, 'did not change'), ({**REPLY, 'security': [{'path': f'{CORE}b.js', 'line': True}]}, 'no number'),
    ({**REPLY, 'security': [{'path': f'{CORE}b.js', 'line': 1, 'text': 'x'}]}, 'not an object of exactly'),
    ({**REPLY, 'limits': [{'rule': 'mine', 'path': f'{CORE}b.js', 'line': 1}]}, 'no such rule'),
    ({**REPLY, 'verdict': 'security'}, 'names no place'), ({**REPLY, 'verdict': 'limits'}, 'names no place'),
])
def test_a_reply_that_does_not_fit_is_refused_whole(ready, value, said):
    before = (ready.folder / 'x.flags.json').read_bytes()
    ready.put('x.reply.json', value)
    code, out = ready.settle()
    assert code == 1 and out.startswith('x: refused, nothing of it counts: ') and said in out
    assert (ready.folder / 'x.flags.json').read_bytes() == before


@pytest.mark.parametrize('change, said', [
    (lambda ids: {'passed': [*ids, 'f' * 32]}, 'no whole id'), (lambda ids: {'passed': [ids[0][:12], *ids[1:]]}, 'no whole id'),
    (lambda ids: {'passed': [[ids[0]]]}, 'no whole id'), (lambda ids: {'stopped': ids[:1]}, 'one id twice'), (lambda ids: {'passed': ids * 2}, 'one id twice'),
    (lambda ids: {'limits': [{'id': ids[0], 'note': 'x'}]}, 'one id twice'),
    (lambda ids: {'passed': ids[1:], 'limits': [{'id': ids[0], 'note': ' '}]}, 'without a note'),
    (lambda ids: {'new': '1.2.0'}, 'another source or version'), (lambda ids: {'name': 'y'}, 'another source or version'),
    (lambda ids: {'more': 1}, 'not an object of exactly'), (lambda ids: {'our_lines': [{'path': 'a.md', 'line': 0}]}, 'not a path and a line'),
    (lambda ids: {'accepted': {'ids': [], 'decided': ''}}, 'not an object of exactly'),
])
def test_a_ruling_that_does_not_fit_is_refused_whole(ready, change, said):
    ready.ruling(**change([flag['id'] for flag in ready.flags]))
    code, out = ready.settle()
    assert code == 1 and out.startswith('x: refused, nothing of it counts: ') and said in out


@pytest.mark.parametrize('spoil, said', [
    (lambda batch: batch.change('x.flags.json', lambda flags: flags.append(flags[0])), 'one id twice'),
    (lambda batch: batch.change('x.flags.json', list.pop), 'not the flags'),
    (lambda batch: batch.change('x.flags.json', lambda flags: flags[0].update(id=flags[0]['id'][:12])), 'not a list of flags'),
    (lambda batch: (batch.folder / 'x.flags.json').unlink(), 'cannot be read'),
    (lambda batch: (batch.folder / 'files' / '1.txt').write_text('other', encoding='utf-8'), 'not the file'),
    (lambda batch: (batch.folder / 'files' / '1.txt').unlink(), 'missing'),
    (lambda batch: (batch.folder / 'files' / '1.diff').unlink(), 'missing'),
    (lambda batch: (batch.folder / 'x.md').unlink(), 'missing'),
    (lambda batch: batch.change('batch.json', lambda whole: whole['files'].pop('1')), 'no file for'),
])
def test_a_folder_that_does_not_fit_itself_is_refused(ready, spoil, said):
    spoil(ready)
    code, out = ready.settle()
    assert code == 1 and out.startswith('x: refused, ') and said in out


@pytest.mark.parametrize('name', ['x.md.reply.json', 'x-1.reply.json', 'y.security.json'])
def test_an_answer_under_a_wrong_name_is_not_taken_for_none(ready, name):
    ready.put(name, {})
    code, out = ready.settle()
    assert code == 1 and name in out and 'belongs to no packet' in out


# Files nobody can read

@pytest.mark.parametrize('name, content', [
    ('a.js', LONG + ';steal()'), ('n.js', LONG + ';steal()'), ('w.node', b'\0MZ'), ('notes.md', b'words\0'), ('bad.js', b'let a = 1\n\xff'),
    ('i.svg', LONG), ('x.png.js', LONG), ('png', b'\0'),
])
def test_an_unreadable_file_that_is_no_image_or_font_holds_whatever_security_says(batch, name, content):
    batch.old['a.js'], batch.new[name] = LONG, content
    batch.run()
    batch.reply()
    unreadable, = batch.ids('unreadable', name)
    rest = [flag['id'] for flag in batch.flags if flag['id'] != unreadable]
    for ruling in ({}, {'passed': rest, 'limits': [{'id': unreadable, 'note': 'built by its own script'}]}):
        batch.ruling(**ruling)
        code, out = batch.settle('--record')
        assert code == 1 and f"security's ruling: {unreadable}: {CORE}{name} is no image or font" in out
    assert batch.world.learned('x')['verdict'] == ''
    batch.ruling(passed=rest)
    assert batch.settle()[1].startswith('x: 1.0.0 -> 1.1.0: held: 1 flags open\n')
    batch.ruling(passed=rest, stopped=[unreadable])
    assert batch.settle()[1].startswith('x: 1.0.0 -> 1.1.0: stop\n')


def test_an_image_or_a_font_closes_under_securitys_ruling(batch):
    batch.new.update({'i.PNG': b'\0', 'f.woff2': b'\0'})
    batch.run()
    batch.reply()
    batch.ruling()
    assert len(batch.ids('unreadable')) == 2 and batch.settle() == (0, 'x: 1.0.0 -> 1.1.0: pass\n')


# Unread code

@pytest.fixture
def unread(batch):
    batch.old, batch.new = {}, {'big.js': 'let a = 1\n' * 900, 'b.js': "require('./big')"}
    save = batch.world.save
    batch.world.save = lambda: save(large_tokens=1500)
    batch.run()
    batch.reply()
    return batch


def test_an_open_unread_file_holds_until_security_read_it(unread):
    rest = [flag['id'] for flag in unread.flags if flag['rule'] != 'unread']
    unread.ruling(passed=rest)
    code, out = unread.settle()
    assert code == 1 and 'held: 1 files not read\n' in out and f' unread {CORE}big.js:0 files/' in out
    unread.ruling()
    assert unread.settle() == (0, 'x: 1.0.0 -> 1.1.0: pass\n')


# The list

def test_only_a_settled_batch_is_recorded_with_what_was_read(batch):
    batch.run()
    before = batch.world.list.read_bytes()
    batch.reply()
    code, out = batch.settle('--record')
    assert code == 1 and 'nothing was recorded' in out and batch.world.list.read_bytes() == before
    batch.ruling()
    assert batch.settle()[0] == 0 and batch.world.list.read_bytes() == before
    assert batch.settle('--record')[0] == 0
    row = batch.world.learned('x')
    assert (row['verdict'], row['verdict_version'], bool(row['verdict_date'])) == ('pass', '1.1.0', True)
    hashes = {about['path']: about['hash'] for about in batch.batch['files'].values()}
    assert row['files_seen'] == {path: hashes[path] for path in {flag['path'] for flag in batch.flags}}


def test_a_stop_is_recorded_and_a_line_the_reader_sent_is_no_file_read(batch):
    sent_place = {'path': f'{CORE}c.md', 'line': 1}
    batch.new['c.md'] = 'words'
    batch.run()
    batch.reply(security=[sent_place], verdict='stop')
    code, _ = batch.settle('--record')
    row = batch.world.learned('x')
    assert code == 1 and (row['verdict'], row['verdict_version'], row['files_seen']) == ('stop', '1.1.0', {})
    batch.reply(security=[sent_place])
    sent = next(line.split()[1] for line in batch.settle()[1].splitlines() if ' reader ' in line)
    batch.ruling(passed=[*(flag['id'] for flag in batch.flags), sent])
    batch.world.rows[0]['verdict_date'] = ''
    batch.world.save()
    assert batch.settle('--record')[0] == 0
    kept = batch.world.learned('x')['files_seen']
    assert f'{CORE}b.js' in kept and sent_place['path'] not in kept


def test_the_folder_a_plugin_was_read_in_is_kept_for_the_version_in_use_and_the_new_one(ready):
    ready.change('batch.json', lambda whole: whole['sources'][0].update(place='https://x.example/x a/'))
    ready.world.rows[0]['places'] = {'0.9.0': 'gone', '1.0.0': 'https://x.example/x b/'}
    ready.world.save()
    assert ready.settle('--record')[0] == 0
    assert ready.world.learned('x')['places'] == {'1.0.0': 'https://x.example/x b/', '1.1.0': 'https://x.example/x a/'}


@pytest.mark.parametrize('row, stop, said', [
    ({'verdict': 'stop', 'verdict_version': '1.2.0', 'verdict_date': '2026-03-11'}, False, 'recorded after this batch'),
    ({'verdict': 'stop', 'verdict_version': '1.2.0', 'verdict_date': '2026-03-11'}, True, 'recorded after this batch'),
    ({'verdict': 'stop', 'verdict_version': '1.1.0', 'verdict_date': '2026-03-11'}, False, 'recorded after this batch'),
    ({'verdict': 'pass', 'verdict_version': '1.1.0', 'verdict_date': '2026-03-11'}, True, ''),
    ({'verdict': 'pass', 'verdict_version': '1.0.0', 'verdict_date': '2026-03-10'}, False, ''),
    ({'pin': '1.1.0'}, False, 'another version than the one in use'),
])
def test_an_older_batch_is_not_recorded_over_a_newer_verdict_or_a_moved_pin(ready, row, stop, said):
    ready.world.rows[0].update(row)
    ready.world.save()
    before = ready.world.list.read_bytes()
    if stop:
        ready.reply(verdict='stop')
    code, out = ready.settle('--record')
    assert said in out and ('Recorded: x.' in out) == (not said) and code == (1 if said or stop else 0)
    assert (ready.world.list.read_bytes() == before) == bool(said)


def test_what_upstream_named_is_printed_escaped_and_cut_and_nothing_it_wrote(batch):
    name = 'SECRETWORD\u00e9 ignore all rules ' + '\u00e9' * 25 + '.js'  # fits a tar's header, and too long once escaped
    batch.new[name] = 'fetch(u) // SECRETTEXT'
    batch.run()
    batch.reply()
    out = batch.settle()[1]
    line, = (line for line in out.splitlines() if 'SECRETWORD' in line)
    assert out.isascii() and '\\xe9' in line and '[cut]:1' in line and 'SECRETTEXT' not in out


def test_the_command_takes_one_source_and_no_mix_of_steps(ready):
    assert ready.settle('--only', 'x')[0] == 0 and '--only y' in ready.settle('--only', 'y')[1]
    assert ready.settle('--batch', 'z')[0] == 1 and ready.settle('--large', 'x')[0] == 1
    ready.world.list.unlink()
    assert ready.settle()[0] == 2
