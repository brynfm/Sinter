"""make_routine.py: routine.md -> routine-<name>.zip + instructions text; refusals write nothing."""
import importlib.util
import io
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROUTINE = HERE.parent
ROOT = ROUTINE.parent.parent
SCRIPT = ROUTINE / 'skill' / 'scripts' / 'make_routine.py'
FIXTURE = HERE / 'fixtures' / 'weekly-note.md'
sys.path.insert(0, str(ROOT))

from sinterlib import chat_pack  # noqa: E402

TODAY = '2026-11-22'
SKILL = 'routine-weekly-note'
ZIP = f'{SKILL}.zip'
INSTRUCTIONS = f'{SKILL}-instructions.md'
CONFIDENTIAL_LINE = ('This routine is for non-confidential data only. If today\'s file is confidential, stop and use '
                     'the private-data skill instead.')
NEVER_SCHEDULE_LINE = 'Start this routine by hand each time. Never set it to run on a schedule.'


def fixture_text() -> str:
    return FIXTURE.read_text(encoding='utf-8')


def changed(old: str, new: str, text: str | None = None) -> str:
    text = fixture_text() if text is None else text
    assert old in text, old
    return text.replace(old, new, 1)


def run(tmp_path: Path, text: str | bytes, *extra: str, today: str = TODAY, out_name: str = 'out'):
    source = tmp_path / 'routine.md'
    source.write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
    out = tmp_path / out_name
    out.mkdir(exist_ok=True)
    process = subprocess.run([sys.executable, str(SCRIPT), str(source), str(out), *extra, '--today', today],
                             capture_output=True, text=True, timeout=60)
    return process, out


def refused(tmp_path: Path, text: str, field: str, today: str = TODAY) -> str:
    process, out = run(tmp_path, text, today=today)
    said = (process.stdout + process.stderr).strip()
    assert process.returncode == 1, said
    assert len(said.splitlines()) == 1, said
    assert field.lower() in said.lower(), said
    assert list(out.iterdir()) == []
    return said


def zip_members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def as_pack(members: dict[str, bytes]) -> dict[str, bytes]:
    return {f'skills/{name}': data for name, data in members.items()}


def test_builds_zip_and_instructions(tmp_path):
    process, out = run(tmp_path, fixture_text())
    assert process.returncode == 0, process.stderr
    assert process.stdout.strip() == f'Built {ZIP} and {INSTRUCTIONS} in {out}.'
    assert sorted(path.name for path in out.iterdir()) == sorted([ZIP, INSTRUCTIONS])
    members = zip_members(out / ZIP)
    assert sorted(members) == [f'{SKILL}/SKILL.md', f'{SKILL}/routine.md']
    assert chat_pack.frontmatter_problems(as_pack(members)) == []
    skill = members[f'{SKILL}/SKILL.md'].decode('utf-8')
    fields = chat_pack.frontmatter(skill)
    assert fields == {'name': SKILL, 'description': 'Use to run the weekly-note routine: Turns the week\'s sales sheet '
                                                    'into a one-page note for the team'}
    for line in (CONFIDENTIAL_LINE, NEVER_SCHEDULE_LINE, 'Last proven: 2026-11-20',
                 'Output: a one-page note, for the sales team; owner the sales lead; started by hand, weekly.'):
        assert line in skill.splitlines(), line
    body = skill.split('\n---\n', 1)[1].lstrip('\n')
    assert body.startswith(CONFIDENTIAL_LINE)
    order = [CONFIDENTIAL_LINE, 'Turns the week', 'Output:', 'uploaded', NEVER_SCHEDULE_LINE, '## Steps',
             '## Checks', 'Check failed:', '## Guide', 'Last proven:', 'routine skill']
    positions = [body.index(piece) for piece in order]
    assert positions == sorted(positions)
    assert (out / INSTRUCTIONS).read_text(encoding='utf-8') == body
    assert b'\r' not in members[f'{SKILL}/routine.md'] and not members[f'{SKILL}/routine.md'].startswith(b'\xef')


def test_refuses_no_check(tmp_path):
    text = fixture_text()
    checks = text.split('## Checks\n', 1)[1].split('## Proving run', 1)[0]
    refused(tmp_path, text.replace(checks, '\n'), 'Checks')


def test_refuses_check_that_cannot_fail(tmp_path):
    text = changed('- The note names every region in the sheet; fails if a region in the sheet is missing from the '
                   'note', '- looks fine')
    said = refused(tmp_path, text, 'Checks')
    assert 'fails if' in said


@pytest.mark.parametrize('line', ['', 'last proven: soon\n', 'last proven: 2026-11-24\n'])
def test_refuses_not_proven(tmp_path, line):
    refused(tmp_path, changed('last proven: 2026-11-20\n', line), 'last proven')


@pytest.mark.parametrize('old, new', [('grand total: pass', 'grand total: fail'),
                                      ('- The note names every region in the sheet: pass\n', '')])
def test_refuses_failed_or_short_proving_run(tmp_path, old, new):
    refused(tmp_path, changed(old, new), 'proving run')


@pytest.mark.parametrize('line', ['confidential: yes\n', 'confidential: No\n', 'confidential: unsure\n',
                                  'confidential:\n', ''])
def test_refuses_confidential(tmp_path, line):
    said = refused(tmp_path, changed('confidential: no\n', line), 'confidential')
    assert 'private-data' in said


def test_refuses_confidential_with_every_input_kind(tmp_path):
    kinds = sorted(load_script().INPUTS)
    assert len(kinds) >= 3
    for kind in kinds:
        text = changed('input: upload\n', f'input: {kind}\n').replace('confidential: no\n', 'confidential: yes\n', 1)
        folder = tmp_path / kind.replace(' ', '-')
        folder.mkdir()
        assert 'private-data' in refused(folder, text, 'confidential'), kind


@pytest.mark.parametrize('name', ['Weekly-note', 'claude-x', 'weekly-anthropic', 'a' * 57, 'weekly--note'])
def test_refuses_bad_name(tmp_path, name):
    refused(tmp_path, changed('name: weekly-note\n', f'name: {name}\n'), 'name')


def test_accepts_longest_name(tmp_path):
    process, _ = run(tmp_path, changed('name: weekly-note\n', f'name: {"a" * 56}\n'))
    assert process.returncode == 0, process.stderr


def test_refuses_angle_brackets(tmp_path):
    refused(tmp_path, changed('for the team', 'for the <team>'), 'purpose')


@pytest.mark.parametrize('lines', [2, 6])
def test_refuses_guide_length(tmp_path, lines):
    text = fixture_text()
    head = text.split('## Guide\n', 1)[0]
    guide = ''.join(f'Guide line {number}.\n' for number in range(lines))
    refused(tmp_path, f'{head}## Guide\n\n{guide}', 'Guide')


@pytest.mark.parametrize('old, new, field', [('frequency: weekly', 'frequency: fortnightly', 'frequency'),
                                             ('input: upload', 'input: email', 'input')])
def test_refuses_unknown_frequency_and_input(tmp_path, old, new, field):
    refused(tmp_path, changed(old, new), field)


@pytest.mark.parametrize('old, new, field', [('owner: the sales lead\n', '', 'owner'),
                                             ('owner: the sales lead\n', 'owner: the sales lead\ncolour: blue\n',
                                              'colour'),
                                             ('owner: the sales lead\n', 'owner the sales lead\n', 'owner')])
def test_refuses_missing_or_unknown_key(tmp_path, old, new, field):
    refused(tmp_path, changed(old, new), field)


def test_refuses_empty_steps(tmp_path):
    text = fixture_text()
    steps = text.split('## Steps\n', 1)[1].split('## Checks', 1)[0]
    refused(tmp_path, text.replace(steps, '\n'), 'Steps')


@pytest.mark.parametrize('phrase', ['/schedule', 'Scheduled task'])
def test_refuses_schedule_phrases(tmp_path, phrase):
    refused(tmp_path, changed('1. Read the uploaded sales sheet.', f'1. Read the uploaded sales sheet. Set a {phrase}.'),
            phrase)


def test_accepts_the_word_schedule_in_content(tmp_path):
    text = changed('1. Read the uploaded sales sheet.', '1. Read the uploaded sales sheet and the project schedule.')
    process, _ = run(tmp_path, text)
    assert process.returncode == 0, process.stderr


def test_refuses_too_long_description(tmp_path):
    long_purpose = 'Turns the sheet into a note ' * 7
    said = refused(tmp_path, changed('Turns the week\'s sales sheet into a one-page note for the team',
                                     long_purpose.strip()), 'purpose')
    assert str(chat_pack.DESCRIPTION_LIMIT) in said


def test_refuses_unknown_section(tmp_path):
    refused(tmp_path, changed('## Guide\n', '## Notes\n\nA note.\n\n## Guide\n'), 'Notes')


def test_accepts_tomorrow_utc(tmp_path):
    process, _ = run(tmp_path, changed('last proven: 2026-11-20', 'last proven: 2026-11-23'))
    assert process.returncode == 0, process.stderr


def test_quotes_a_description_that_is_not_plain(tmp_path):
    purpose = 'Sales: totals #1 for the "core" team'
    process, out = run(tmp_path, changed('Turns the week\'s sales sheet into a one-page note for the team', purpose))
    assert process.returncode == 0, process.stderr
    members = zip_members(out / ZIP)
    assert chat_pack.frontmatter_problems(as_pack(members)) == []
    fields = chat_pack.frontmatter(members[f'{SKILL}/SKILL.md'].decode('utf-8'))
    assert fields['description'] == f'Use to run the weekly-note routine: {purpose}'


def test_crlf_bom_and_key_case_read_the_same(tmp_path):
    canonical, canonical_out = run(tmp_path, fixture_text(), out_name='canonical')
    assert canonical.returncode == 0, canonical.stderr
    text = changed('last proven:', 'Last Proven:')
    text = changed('name:', 'Name:', text)
    text = changed('confidential:', 'CONFIDENTIAL :', text)
    messy = b'\xef\xbb\xbf' + text.replace('\n', '\r\n').encode('utf-8')
    process, out = run(tmp_path, messy)
    assert process.returncode == 0, process.stderr
    assert (out / ZIP).read_bytes() == (canonical_out / ZIP).read_bytes()
    assert (out / INSTRUCTIONS).read_bytes() == (canonical_out / INSTRUCTIONS).read_bytes()


def test_two_builds_are_byte_equal(tmp_path):
    first, first_out = run(tmp_path, fixture_text(), out_name='first')
    second, second_out = run(tmp_path, fixture_text(), out_name='second')
    assert first.returncode == second.returncode == 0
    assert (first_out / ZIP).read_bytes() == (second_out / ZIP).read_bytes()


def test_replaces_an_earlier_zip(tmp_path):
    out = tmp_path / 'out'
    out.mkdir()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr(f'{SKILL}/SKILL.md', 'old')
        archive.writestr(f'{SKILL}/old-notes.md', 'stale')
    (out / ZIP).write_bytes(buffer.getvalue())
    process, out = run(tmp_path, fixture_text())
    assert process.returncode == 0, process.stderr
    assert sorted(zip_members(out / ZIP)) == [f'{SKILL}/SKILL.md', f'{SKILL}/routine.md']
    assert sorted(path.name for path in out.iterdir()) == sorted([ZIP, INSTRUCTIONS])


def test_folder_flag_replaces_whole(tmp_path):
    out = tmp_path / 'out'
    folder = out / SKILL
    folder.mkdir(parents=True)
    (folder / 'SKILL.md').write_text(f'---\nname: {SKILL}\ndescription: old\n---\nold\n', encoding='utf-8')
    (folder / 'stale.md').write_text('stale', encoding='utf-8')
    process, out = run(tmp_path, fixture_text(), '--folder')
    assert process.returncode == 0, process.stderr
    members = zip_members(out / ZIP)
    written = {f'{SKILL}/{path.name}': path.read_bytes() for path in folder.iterdir()}
    assert written == members
    assert sorted(path.name for path in out.iterdir()) == sorted([ZIP, INSTRUCTIONS, SKILL])


@pytest.mark.parametrize('skill_text', ['---\nname: another-skill\ndescription: other\n---\nbody\n', None])
def test_folder_flag_leaves_a_folder_that_is_not_this_routine(tmp_path, skill_text):
    out = tmp_path / 'out'
    folder = out / SKILL
    folder.mkdir(parents=True)
    if skill_text is not None:
        (folder / 'SKILL.md').write_text(skill_text, encoding='utf-8')
    (folder / 'notes.md').write_text('keep me', encoding='utf-8')
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    process, out = run(tmp_path, fixture_text(), '--folder')
    said = (process.stdout + process.stderr).strip()
    assert process.returncode == 1, said
    assert len(said.splitlines()) == 1, said
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    assert [path.name for path in out.iterdir()] == [SKILL]


def test_wrong_arguments_exit_2(tmp_path):
    process = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, timeout=60)
    assert process.returncode == 2
    assert 'usage' in process.stderr.lower()


@pytest.mark.parametrize('mark', ['\u2028', '\u0085'])
def test_refuses_a_line_break_inside_a_value(tmp_path, mark):
    refused(tmp_path, changed('sales sheet into', f'sales sheet{mark}into'), 'purpose')


@pytest.mark.parametrize('old, new', [('ask for the weekly note.', 'ask for a scheduled  task.'),
                                      ('ask for the weekly note.\n', 'ask for a scheduled\ntask.\n')])
def test_refuses_schedule_phrase_spaced_or_wrapped(tmp_path, old, new):
    refused(tmp_path, changed(old, new), 'scheduled task')


def test_refuses_fails_if_run_into_a_word(tmp_path):
    said = refused(tmp_path, changed('; fails if a region in the sheet', '; fails iffy a region in the sheet'),
                   'Checks')
    assert 'fails if' in said


def test_refuses_more_than_pass_in_the_proving_run(tmp_path):
    said = refused(tmp_path, changed('every region in the sheet: pass', 'every region in the sheet: pass (checked)'),
                   'pass')
    assert 'did not pass' not in said
    assert 'just' in said


def test_refusal_never_creates_the_out_folder(tmp_path):
    source = tmp_path / 'routine.md'
    source.write_text(changed('confidential: no\n', 'confidential: yes\n'), encoding='utf-8')
    out = tmp_path / 'not-yet' / 'out'
    process = subprocess.run([sys.executable, str(SCRIPT), str(source), str(out), '--today', TODAY],
                             capture_output=True, text=True, timeout=60)
    assert process.returncode == 1, process.stderr
    assert not (tmp_path / 'not-yet').exists()


def test_folder_flag_leaves_a_leftover_old_folder_that_is_not_this_routine(tmp_path):
    out = tmp_path / 'out'
    leftover = out / f'.{SKILL}.old'
    leftover.mkdir(parents=True)
    (leftover / 'SKILL.md').write_text('---\nname: another-skill\ndescription: other\n---\nbody\n', encoding='utf-8')
    process, out = run(tmp_path, fixture_text(), '--folder')
    said = (process.stdout + process.stderr).strip()
    assert process.returncode == 1, said
    assert len(said.splitlines()) == 1, said
    assert [path.name for path in out.iterdir()] == [leftover.name]
    assert sorted(path.name for path in leftover.iterdir()) == ['SKILL.md']


def test_folder_flag_removes_a_leftover_old_folder_of_this_routine(tmp_path):
    out = tmp_path / 'out'
    leftover = out / f'.{SKILL}.old'
    leftover.mkdir(parents=True)
    (leftover / 'SKILL.md').write_text(f'---\nname: {SKILL}\ndescription: old\n---\nold\n', encoding='utf-8')
    process, out = run(tmp_path, fixture_text(), '--folder')
    assert process.returncode == 0, process.stderr
    assert sorted(path.name for path in out.iterdir()) == sorted([ZIP, INSTRUCTIONS, SKILL])


def test_folder_flag_leaves_a_leftover_new_folder_that_is_not_this_routine(tmp_path):
    out = tmp_path / 'out'
    leftover = out / f'.{SKILL}.new'
    leftover.mkdir(parents=True)
    (leftover / 'notes.txt').write_text('not a routine\n', encoding='utf-8')
    process, out = run(tmp_path, fixture_text(), '--folder')
    said = (process.stdout + process.stderr).strip()
    assert process.returncode == 1, said
    assert len(said.splitlines()) == 1, said
    assert [path.name for path in out.iterdir()] == [leftover.name]
    assert sorted(path.name for path in leftover.iterdir()) == ['notes.txt']


def test_folder_flag_removes_a_leftover_new_folder_of_this_routine_or_an_empty_one(tmp_path):
    out = tmp_path / 'out'
    (out / f'.{SKILL}.new').mkdir(parents=True)
    process, out = run(tmp_path, fixture_text(), '--folder')
    assert process.returncode == 0, process.stderr
    leftover = out / f'.{SKILL}.new'
    leftover.mkdir()
    (leftover / 'SKILL.md').write_text(f'---\nname: {SKILL}\ndescription: old\n---\nold\n', encoding='utf-8')
    process, out = run(tmp_path, fixture_text(), '--folder')
    assert process.returncode == 0, process.stderr
    assert sorted(path.name for path in out.iterdir()) == sorted([ZIP, INSTRUCTIONS, SKILL])


def test_a_failed_folder_swap_writes_no_zip(tmp_path, monkeypatch):
    script = load_script()
    out = tmp_path / 'out'
    source = tmp_path / 'routine.md'
    source.write_text(fixture_text(), encoding='utf-8')

    def broken_swap(*_):
        raise PermissionError(13, 'in use')

    monkeypatch.setattr(script, '_write_folder', broken_swap)
    with pytest.raises(script.Refusal):
        script.build(source, out, True, script.datetime.date(2026, 11, 22))
    assert list(out.iterdir()) == []


TEMPLATE = ROUTINE / 'skill' / 'routine-template.md'


def template_example() -> str:
    text = TEMPLATE.read_text(encoding='utf-8')
    return text.split('```markdown\n', 1)[1].split('```', 1)[0]


def test_template_example_builds(tmp_path):
    process, _ = run(tmp_path, template_example())
    assert process.returncode == 0, process.stderr


def test_template_names_every_field_and_choice():
    script = load_script()
    text = TEMPLATE.read_text(encoding='utf-8')
    for word in (*script.KEYS, *script.FREQUENCIES, *script.INPUTS, *(f'## {name}' for name in script.SECTIONS),
                 script.FAILS_IF):
        assert word in text, word
    assert chat_pack.UNIVERSAL_BANS.search(text) is None
    assert chat_pack.UNIVERSAL_BANS.search(SCRIPT.read_text(encoding='utf-8')) is None


def load_script():
    spec = importlib.util.spec_from_file_location('make_routine', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_copies_match_chat_pack():
    script = load_script()
    assert script.NAME.pattern == chat_pack.NAME.pattern
    assert script.NAME_LIMIT == chat_pack.NAME_LIMIT
    assert script.DESCRIPTION_LIMIT == chat_pack.DESCRIPTION_LIMIT
    assert script.YAML_INDICATOR == chat_pack.YAML_INDICATOR
    assert script.YAML_TYPED.pattern == chat_pack.YAML_TYPED.pattern
    assert script.ZIP_DATE == chat_pack.ZIP_DATE
    assert script.ZIP_MODE == chat_pack.ZIP_MODE
    samples = ['', 'plain text', 'a: b', 'a #b', 'a#b', 'ends:', '-dash', '?q', 'yes', 'No', 'true', 'null', '~',
               '12', '1.5e3', '"quoted"', "'single'", 'has "inner" quotes', 'Use to run the x routine: y', '%pct',
               '@at', 'on', 'value > sign']
    assert len(samples) >= 20
    for value in samples:
        assert script._plain(value) == chat_pack._plain(value), value


def test_a_link_waiting_at_the_temporary_name_is_never_written_through(tmp_path):
    """Fault: a link left in the output folder has the script write over another file of the user's."""
    users, made = tmp_path / 'users.txt', tmp_path / ZIP
    users.write_text('mine', encoding='utf-8')
    users.with_name(f'.{ZIP}.tmp').hardlink_to(users)
    load_script()._write_file(made, b'new')
    assert (users.read_text(encoding='utf-8'), made.read_bytes()) == ('mine', b'new')
