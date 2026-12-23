"""fanout: `split`'s parts and refusals, `check` against results no one may trust, and where a session hears of it."""
import json
import re
import sys

import pytest

import sessions
import sessions_fanout as fanout
import sessions_machine
from helpers import NOW, SID_C, START, alive, coordinated, coordinator_file, crew, me, project

PART_BYTES = fanout.FANOUT_PART_TOKENS * fanout.BYTES_PER_TOKEN
FILE_LINES = 1200
QUOTED = 700  # the line the hand-made findings quote


def body(name):
    """A little over half a part: eight files make more than FANOUT_MIN_PARTS parts."""
    lines = [f'{name} line {number:05d} ' + 'x' * 35 for number in range(1, FILE_LINES + 1)]
    lines[QUOTED - 1] = '\tshort'
    return '\n'.join(lines) + '\n\n'


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / 'project'
    root.mkdir()
    for number in range(8):
        (root / f'f{number}.py').write_text(body(f'f{number}'), encoding='utf-8', newline='\n')
    return root


def split(root, names=None, out='run'):
    names = [f'f{number}.py' for number in range(8)] if names is None else names
    listing = root.parent / 'list.txt'
    listing.write_text('\n'.join(names) + '\n', encoding='utf-8')
    return fanout.run_split(root, listing, root.parent / out)


def refusal(root, names=None, out='run'):
    with pytest.raises(sessions.Refusal) as refused:
        split(root, names, out)
    return str(refused.value)


def answers(root, listing):
    """What an honest worker writes for its part file."""
    entries = []
    for row in listing.read_text(encoding='utf-8').splitlines():
        first, last, name = row.split('\t')
        lines = (root / name).read_text(encoding='utf-8').split('\n')
        entries.append({'file': name, 'read': True, 'probes': [lines[int(first) - 1], lines[int(last) - 1]],
                        'findings': [{'line': 5, 'quote': lines[4], 'why': 'as asked'}]})
    return entries


@pytest.fixture
def run(tree, capsys):
    """A split with every result right: (project, DIR)."""
    assert split(tree) == 0
    folder = tree.parent / 'run'
    for part in folder.glob('part-*.txt'):
        put(folder / part.name.replace('part', 'result').replace('.txt', '.json'), answers(tree, part))
    capsys.readouterr()
    return tree, folder


def put(path, entries):
    path.write_text(entries if isinstance(entries, str) else json.dumps(entries), encoding='utf-8')


def change(folder, edit):
    """Edit the first entry of the first result; returns the file's name."""
    path = folder / 'result-01.json'
    entries = json.loads(path.read_text(encoding='utf-8'))
    name = entries[0]['file']
    edit(entries)
    put(path, entries)
    return name


def check(run, capsys):
    code = fanout.run_check(*run)
    return code, capsys.readouterr().out


def test_split_evens_the_parts_and_gives_workers_line_numbers_only(tree, capsys):
    (tree / 'big.py').write_text('y' * (PART_BYTES - 10) + '\n', encoding='utf-8')
    assert split(tree, ['big.py', *(f'f{number}.py' for number in range(8))]) == 0
    folder, said = tree.parent / 'run', capsys.readouterr().out
    parts = {path.name: path.read_text(encoding='utf-8') for path in folder.glob('part-*.txt')}
    total = sum(path.stat().st_size for path in tree.iterdir())
    assert len(parts) == -(-total // PART_BYTES) >= fanout.FANOUT_MIN_PARTS
    assert sorted(re.findall(r'\S+\.py', ''.join(parts.values()))) == sorted(path.name for path in tree.iterdir())
    assert all(re.fullmatch(r'(\d+\t\d+\t\S+\n)+', text) for text in parts.values())
    assert [text for text in parts.values() if 'big.py' in text] == ['1\t1\tbig.py\n']  # the largest has a part alone
    assert 'yyy' not in (folder / 'split.json').read_text(encoding='utf-8')  # its texts would answer for a worker
    assert not list(folder.glob('result-*')) and 'line 0' not in said and said.count('<QUESTION>') == 1


@pytest.mark.parametrize(('names', 'reason'), [
    (['../secret.txt'], 'line 1: ../secret.txt: outside the project'),
    (['f1.py', '{outside}'], 'outside the project'),
    (['folder'], 'line 1: folder: a folder'),
    (['f1.py', '', './f1.py'], 'line 3: ./f1.py: listed twice'),
    (['gone\x1b[2J.py'], r'line 1: gone\x1b[2J.py: '),
    (['nul\x00.py'], r'line 1: nul\x00.py: '),
    (['huge.py'], 'line 1: huge.py: over'), (['logo.png'], 'line 1: logo.png: a binary file'),
    (['book.ipynb'], 'line 1: book.ipynb: a notebook'),
    (['f1.py', 'f2.py'], 'one agent does this'),
])
def test_split_refuses_a_bad_list_naming_the_line_and_writes_nothing(tree, names, reason):
    (tree.parent / 'secret.txt').write_text('secret', encoding='utf-8')
    (tree / 'folder').mkdir()
    (tree / 'huge.py').write_bytes(b'x' * (fanout.FANOUT_FILE_TOKENS * fanout.BYTES_PER_TOKEN + 1))
    (tree / 'logo.png').write_bytes(b'\x89PNG\0\0')
    (tree / 'book.ipynb').write_text('{}', encoding='utf-8')
    said = refusal(tree, [name.replace('{outside}', str(tree.parent / 'secret.txt')) for name in names])
    assert reason in said and not (tree.parent / 'run').exists()


def test_split_refuses_a_link_that_points_out(tree):
    away = tree.parent / 'away'
    away.mkdir()
    (away / 'secret.txt').write_text('secret', encoding='utf-8')
    if sys.platform == 'win32':  # a junction needs no rights, a symbolic link does
        import _winapi
        _winapi.CreateJunction(str(away), str(tree / 'link'))
    else:
        (tree / 'link').symlink_to(away)
    assert 'line 1: link/secret.txt: outside the project' in refusal(tree, ['link/secret.txt'])


def test_split_refuses_too_many_parts_and_a_folder_in_the_project_or_in_use(tree, monkeypatch):
    assert 'is inside the project' in refusal(tree, out='project/docs')
    assert split(tree, out='project/temp/run') == 0
    assert 'already holds a run' in refusal(tree, out='project/temp/run')
    monkeypatch.setattr(fanout, 'FANOUT_MAX_PARTS', 4)
    assert 'split the question into runs' in refusal(tree)


@pytest.mark.parametrize(('data', 'lines'), [
    (b'', (1, 1)), (b'\n \n', (1, 1)), (b'one\n\n', (1, 1)), (b'one\ntwo', (1, 2)), (b'a\n\x0c\x1b\nb\n\x07\n', (1, 3)),
    (b'}\n}\n}\n}\nonly\n}\n}\n}\n}\n', (5, 9)),
    (b'# this heading is found nowhere else\n' + b'}\n' * 8, (1, 9)),
    (b'[\n' + b'{"same": 1}\n' * 4 + b'{"same": 1},\n' * 4 + b']\n', (6, 10)),  # never the guessable `[`
])
def test_every_file_gets_two_probes_a_reader_can_answer(data, lines):
    texts = fanout._lines(data)
    probes = fanout._probes(texts)
    assert tuple(probe.line for probe in probes) == lines
    assert all(fanout._probe_matches(probe, (texts or [''])[probe.line - 1]) for probe in probes)


def test_check_passes_a_run_whose_every_result_is_right_and_says_what_it_does_not_prove(run, capsys):
    code, said = check(run, capsys)
    assert code == 0 and said.startswith('8 files: 8 proven, 0 redo, 0 changed. 8 findings')
    assert 'Does not prove full reading or a right answer' in said and not list(run[1].glob('redo-*'))


def finding(**fields):
    def edit(entries):
        entries[0]['findings'][0].update(fields)
    return edit


def entry(**fields):
    def edit(entries):
        entries[0].update(fields)
    return edit


@pytest.mark.parametrize(('edit', 'reason'), [
    (lambda entries: entries.pop(0), 'no entry in its result'),
    (lambda entries: entries.append(entries[0]), 'listed twice'),
    (entry(read=False), 'not read completely'), (entry(read='true'), 'not read completely'),
    (entry(probes=['guess', 'guess']), 'first probe is wrong'),
    (lambda entries: entries[0]['probes'].__setitem__(1, 'guess'), 'second probe is wrong'), (entry(probes='ab'), 'probes are not two texts'),
    (entry(findings=None), 'findings are not a list'), (entry(findings=['x']), 'finding 1 is not an object'),
    (finding(line=True), 'not a positive whole number'), (finding(line=0), 'not a positive whole number'),
    (finding(line=10**30), 'its quote is not at line'), (finding(quote=['x']), 'is not a text'),
    (finding(quote='no line of the file says this'), 'its quote is not at line 5'),
    (finding(line=9), 'its quote is not at line 9'),  # 4 lines off
    (finding(quote='  '), 'its quote is not at line'),
    (finding(line=QUOTED + 1, quote='shor'), f'not on line {QUOTED + 1} itself'),
    (finding(line=QUOTED, quote='sho'), 'its quote is under'),
])
def test_check_sends_a_file_whose_entry_does_not_hold_back_to_a_worker(run, capsys, edit, reason):
    name = change(run[1], edit)
    code, said = check(run, capsys)
    assert code == 1 and '7 proven, 1 redo' in said
    assert re.search(rf'redo: {name}: .*{re.escape(reason)}', said), said


@pytest.mark.parametrize('edit', [finding(line=8), finding(line=2), finding(line=QUOTED + 1, quote='\tshort'),
                                  finding(line=QUOTED, quote='shor')])
def test_a_quote_three_lines_off_or_a_short_one_in_place_holds(run, capsys, edit):
    change(run[1], edit)
    assert check(run, capsys)[0] == 0


@pytest.mark.parametrize('text', ['{not json', '{"file": 1}', '[' * 100_000, 'null', ''],
                         ids=['broken', 'object', 'deep', 'null', 'empty'])
def test_a_result_that_is_no_list_sends_its_whole_part_back(run, capsys, text):
    put(run[1] / 'result-01.json', text)
    held = len((run[1] / 'part-01.txt').read_text(encoding='utf-8').splitlines())
    code, said = check(run, capsys)
    assert code == 1 and f'{held} redo' in said and said.count('result-01.json is not') == held


@pytest.mark.parametrize(('found', 'written'), [
    (r'"\tshort"', '"\tshort"'), ('"file": "f', '"file": "{root}/f'), ('"file": "f', r'"file": ".\\f')],
    ids=['a raw tab', 'absolute path', 'backslash path'])
def test_a_right_answer_in_another_form_holds(run, capsys, found, written):
    change(run[1], finding(line=QUOTED, quote='\tshort'))
    path = run[1] / 'result-01.json'
    before = path.read_text(encoding='utf-8')
    assert found in before
    path.write_text(before.replace(found, written.replace('{root}', run[0].as_posix())), encoding='utf-8')
    assert check(run, capsys)[0] == 0


LOG = [f'\x1b[32mINFO\x1b[0m step {number}' for number in range(30)]


def test_a_line_with_characters_the_read_tool_hides_is_matched_as_shown(tree, capsys):
    (tree / 'f0.py').write_text('\n'.join(LOG) + '\n' + 'z' * 100_000 + '\n', encoding='utf-8')
    assert split(tree) == 0
    folder = tree.parent / 'run'
    for part in folder.glob('part-*.txt'):
        entries = answers(tree, part)
        for found in entries:
            found['probes'] = [text.replace('\x1b', '')[:150] for text in found['probes']]
            found['findings'][0]['quote'] = found['findings'][0]['quote'].replace('\x1b', '')
        put(folder / part.name.replace('part', 'result').replace('.txt', '.json'), entries)
    assert check((tree, folder), capsys)[0] == 0
    for short in ('', 'z' * (fanout.PROBE_KEY_CHARS - 1)):  # f0.py ends with one very long line
        for path in folder.glob('result-*.json'):
            entries = json.loads(path.read_text(encoding='utf-8'))
            for found in entries:
                if found['file'] == 'f0.py':
                    found['probes'][1] = short
            put(path, entries)
        assert 'redo: f0.py: its second probe is wrong' in check((tree, folder), capsys)[1]


def test_a_changed_file_is_listed_apart_and_never_proven(run, capsys):
    text = (run[0] / 'f3.py').read_text(encoding='utf-8')
    (run[0] / 'f3.py').write_text(text.replace('line 00300', 'line 00301'), encoding='utf-8', newline='\n')  # same size
    code, said = check(run, capsys)
    assert code == 1 and '7 proven, 0 redo, 1 changed' in said and 'changed: f3.py' in said
    assert not list(run[1].glob('redo-*'))


def test_a_deleted_file_is_changed_whatever_its_worker_wrote(run, capsys):
    (run[1] / 'result-01.json').unlink()
    names = [row.split('\t')[2] for row in (run[1] / 'part-01.txt').read_text(encoding='utf-8').splitlines()]
    for name in names:
        (run[0] / name).unlink()
    code, said = check(run, capsys)
    assert code == 1 and f'0 redo, {len(names)} changed' in said


def test_an_entry_the_worker_was_not_asked_for_changes_nothing_and_opens_nothing(run, capsys):
    secret = run[0].parent / 'secret.txt'
    secret.write_text('the secret line of text\n', encoding='utf-8')
    foreign = json.loads((run[1] / 'result-02.json').read_text(encoding='utf-8'))[0]
    extra = [{**foreign, 'read': False}, {**foreign, 'file': str(secret)}, {**foreign, 'file': '../secret.txt'},
             {'file': ['x']}, 7]
    change(run[1], lambda entries: entries.extend(extra))
    code, said = check(run, capsys)
    assert code == 0 and said.count('ignored, not on its list') == len(extra) and 'the secret line' not in said


def test_redo_files_go_to_one_more_worker_twice_each_then_to_the_session(run, capsys):
    root, folder = run
    name = change(folder, entry(read=False))
    code, said = check(run, capsys)
    assert code == 1 and 'redo-result-01.json (it does not exist yet)' in said
    assert (folder / 'redo-01.txt').read_text(encoding='utf-8') == f'{name}\n'
    assert check(run, capsys)[1] == said and not (folder / 'redo-02.txt').exists()  # asked again: the same round
    other = json.loads((folder / 'result-02.json').read_text(encoding='utf-8'))[0]
    put(folder / 'redo-result-01.json', [{**other, 'read': False}])  # not on the redo list: stays proven
    said = check(run, capsys)[1]
    assert '7 proven, 1 redo' in said and 'redo-result-02.json (it does not exist yet)' in said
    put(folder / 'redo-result-02.json', '[]')
    assert f'read yourself: {name}' in check(run, capsys)[1] and not (folder / 'redo-03.txt').exists()
    put(folder / 'result-02.json', '[]')  # files that had no redo yet still get theirs
    check(run, capsys)
    listed = (folder / 'redo-03.txt').read_text(encoding='utf-8').split()
    assert other['file'] in listed and name not in listed
    put(folder / 'redo-result-03.json', answers(root, folder / 'redo-part-03.txt'))
    put(folder / 'redo-result-02.json', answers(root, folder / 'redo-part-02.txt'))
    assert check(run, capsys)[0] == 0


def test_a_redo_answer_copied_from_the_earlier_result_fails(run, capsys):
    folder = run[1]
    name = change(folder, finding(quote='no line of the file says this'))
    check(run, capsys)
    copied = json.loads((folder / 'result-01.json').read_text(encoding='utf-8'))[0]
    put(folder / 'redo-result-01.json', [{**copied, 'findings': []}])
    assert f'redo: {name}: its first probe is wrong' in check(run, capsys)[1]
    put(folder / 'redo-result-01.json', answers(run[0], folder / 'redo-part-01.txt'))
    assert check(run, capsys)[0] == 0


def test_a_large_redo_list_is_one_split_takes(run, capsys):
    for result in run[1].glob('result-*.json'):
        result.unlink()
    code, said = check(run, capsys)
    assert code == 1 and 'into another folder' in said and '<QUESTION>' not in said
    assert fanout.run_split(run[0], run[1] / 'redo-01.txt', run[0].parent / 'again') == 0


def test_check_refuses_a_folder_split_did_not_write(tree):
    for text in (None, '[]', '{"root": "x", "files": [{"file": "a"}]}'):
        folder = tree.parent / 'other'
        folder.mkdir(exist_ok=True)
        if text is not None:
            (folder / 'split.json').write_text(text, encoding='utf-8')
        with pytest.raises(sessions.Refusal, match='name the folder split wrote'):
            fanout.run_check(tree, folder)


def test_the_command_line_runs_both_verbs_from_the_project(run, monkeypatch, capsys):
    root, folder = run
    (root / '.git').mkdir()
    monkeypatch.chdir(root)
    env = {'CLAUDE_CONFIG_DIR': str(root.parent)}
    assert sessions.main(['fanout', 'check', str(folder)], env, NOW) == 0
    assert sessions.main(['fanout', 'split', str(root.parent / 'list.txt'), '--out', '../run'], env, NOW) == 2
    assert 'already holds a run' in capsys.readouterr().out


# -- where a session hears of it, and the places ----------------------------------------------------------------------

def at_level(root, name):
    folder = root / 'sinter'
    folder.mkdir(exist_ok=True)
    (folder / 'installed.json').write_text(json.dumps({} if name is None else {'level': name}), encoding='utf-8')


def go(root, capsys):
    code = sessions.run_go(root, me(root), NOW, 'read the logs', None, state_of=alive)
    return code, capsys.readouterr().out


def test_go_offers_fan_out_at_extended_only(tmp_path, capsys):
    crew(tmp_path)
    assert go(tmp_path, capsys) == (0, 'Go (no coordinator here).\n')
    for name in (None, 'economy', 'standard', 'full'):
        at_level(tmp_path, name)
        assert go(tmp_path, capsys) == (0, 'Go (no coordinator here).\n'), name
    at_level(tmp_path, 'extended')
    assert go(tmp_path, capsys) == (0, 'Go (no coordinator here).\n'
                                       'Large reading job, or a plan with independent parts? fan-out.md\n')


def test_a_stop_offers_nothing(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    at_level(tmp_path, 'extended')
    code, said = go(tmp_path, capsys)
    assert code == sessions.STOP and 'fan-out' not in said


@pytest.mark.parametrize(('level', 'threads', 'asked', 'places'), [
    ('extended', 16, None, 4), ('extended', 8, None, 3), ('extended', 16, 2, 2), ('full', 16, None, 3),
    (None, 16, None, 3)])
def test_day_open_places_follow_the_threads_at_extended_unless_named(tmp_path, monkeypatch, level, threads, asked,
                                                                     places):
    monkeypatch.setattr(sessions_machine, '_threads', lambda: threads)
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    at_level(tmp_path, level)
    env = me(tmp_path, sid=SID_C, pid=102)
    assert sessions.run_day(tmp_path, env, NOW, 'open', asked, unlimited=True, state_of=alive) == 0
    assert sessions.load_coordinator(project(tmp_path)).day.at_once == places
    at_level(tmp_path, 'extended')  # an open day keeps its number
    assert sessions.run_day(tmp_path, env, NOW, 'set', total=9, state_of=alive) == 0
    assert sessions.load_coordinator(project(tmp_path)).day.at_once == places
