"""Labels and warnings (j478 task 4, spec P1, "Unlabelled messages", P2, P3): pure parsing and text checks, no database."""
import pytest

import sessions_route as route
from sessions_route import Label, LabelRefused, OwnJob


def job(number: int, title: str, text: str = '', origin_from: int | None = 7) -> OwnJob:
    return OwnJob(number, title, text, origin_from)


@pytest.mark.parametrize('title', ['j264', 'close j264', 'Cancel J264', 'drop j264', '  Drop   j264 '])
def test_bare_reference_forms(title):
    assert route.bare_job_reference(title) == 264


@pytest.mark.parametrize('title', ['j264 fix', 'close j264 now', 'fix j264', 'close', 'j'])
def test_bare_reference_other_titles_are_not_bare(title):
    assert route.bare_job_reference(title) is None


def test_bare_reference_line_text():
    assert route.bare_reference_line(264) == (
        '"j264" is a job id, not work. To close it: its owner runs sessions.py job j264 drop --why "<line>"; '
        'the coordinator: sessions.py job j264 drop --for-owner --why "<line>".')


def test_first_word_labels_parsed_and_cut():
    assert route.label('Work: fix the build') == Label('work', 'fix the build')
    assert route.label('note: tests pass') == Label('note', 'tests pass')
    assert route.label('Into j12: add a case') == Label('into', 'add a case', 12)
    assert route.label('INTO J12:add a case') == Label('into', 'add a case', 12)


@pytest.mark.parametrize('title', ['Work on the build', 'Note this down', 'Into j12 add a case', 'Work : x', 'Into jx: y'])
def test_first_word_without_colon_is_no_label(title):
    with pytest.raises(LabelRefused) as refused:
        route.label(title)
    assert refused.value.no_label


def test_follow_up_prefix_then_label_parsed():
    assert route.label('follow up: Work: fix it') == Label('work', 'follow up: fix it')
    assert route.label('Follow Up: into j3: more') == Label('into', 'Follow Up: more', 3)


def test_follow_up_prefix_then_blanks_then_label():
    """Re-review B2: blanks after the prefix stripped, as comparable() strips them."""
    assert route.label('follow up:  Work: x') == Label('work', 'follow up: x')


def test_follow_up_prefix_alone_is_no_label():
    with pytest.raises(LabelRefused) as refused:
        route.label('follow up: fix it')
    assert refused.value.no_label


def test_flags_label_without_cutting():
    assert route.label('fix it', work=True) == Label('work', 'fix it')
    assert route.label('fix it', note=True) == Label('note', 'fix it')
    assert route.label('fix it', into=5) == Label('into', 'fix it', 5)


def test_flag_agreeing_with_first_word_cuts_it():
    assert route.label('Note: tests pass', note=True) == Label('note', 'tests pass')
    assert route.label('Into j5: more', into=5) == Label('into', 'more', 5)


def test_comparable_cuts_label_and_whitespace():
    assert route.comparable('follow up:  Work:   fix\tthe   build\nsecond  line') == 'fix the build second line'
    assert route.comparable('Into j4: x') == 'x'
    assert route.comparable('  plain   text ') == 'plain text'


@pytest.mark.parametrize('kwargs, title', [
    ({'note': True}, 'Work: x'), ({'work': True}, 'Note: x'), ({'into': 3}, 'Into j4: x'), ({'into': 3}, 'Work: x'),
    ({'work': True, 'note': True}, 'x')])
def test_flag_and_first_word_disagree_refused(kwargs, title):
    with pytest.raises(LabelRefused) as refused:
        route.label(title, **kwargs)
    assert not refused.value.no_label
    assert str(refused.value).startswith('Not filed:')


def test_disagree_names_both():
    with pytest.raises(LabelRefused) as refused:
        route.label('Work: x', note=True)
    assert '--note' in str(refused.value) and 'Work:' in str(refused.value)


def test_no_label_refused_with_resend_line():
    with pytest.raises(LabelRefused) as refused:
        route.label('fix the build')
    assert str(refused.value) == route.NO_LABEL == (
        'Not filed: no label. Resend starting with Work:, Note: or Into j<N>: (or pass --work, --note, --into j<N>).')
    assert refused.value.no_label


def test_unlabelled_is_work_with_warning_when_switch_off(monkeypatch):
    monkeypatch.setattr(route, 'REFUSE_UNLABELLED', False)
    chosen = route.label('fix the build')
    assert chosen == Label('work', 'fix the build')
    assert chosen.unlabelled
    assert not route.label('Work: x').unlabelled
    line = route.unlabelled_warning('j9')
    assert line.startswith('Filed as work j9; no label.') and 'Work:, Note: or Into j<N>:' in line


def test_switch_is_on_by_default():
    assert route.REFUSE_UNLABELLED is True


@pytest.mark.parametrize('chosen', [Label('note', 'x'), Label('into', 'x', 3)])
@pytest.mark.parametrize('outside, waiting', [(True, False), (False, True), (True, True)])
def test_outside_or_waiting_refuses_note_and_into(chosen, outside, waiting):
    with pytest.raises(LabelRefused) as refused:
        route.only_work(chosen, 'pi-1', outside, waiting)
    assert 'pi-1' in str(refused.value) and '--work' in str(refused.value)
    assert not refused.value.no_label


@pytest.mark.parametrize('outside, waiting', [(True, False), (False, True), (False, False)])
def test_outside_or_waiting_accepts_work(outside, waiting):
    assert route.only_work(Label('work', 'x'), 'pi-1', outside, waiting) is None


def test_note_and_into_accepted_for_an_ordinary_target():
    assert route.only_work(Label('note', 'x'), 'art', False, False) is None
    assert route.only_work(Label('into', 'x', 2), 'art', False, False) is None


@pytest.mark.parametrize('text', ['FYI the build is green', 'for your notes: done', 'No action needed', 'no reply needed',
                                  'nothing to do here', 'nothing to build', 'Heads up: new flag', 'no work needed'])
def test_fyi_words_warn_and_stay_work(text):
    chosen = Label('work', text)
    assert route.warnings(chosen, 'j12', '', []) == [
        'Filed as work j12; it reads like a note (fyi). If it is: sessions.py relabel j12 --note.']
    assert chosen == Label('work', text)


@pytest.mark.parametrize('text', ['Done for art: assets', 'Tell from x', 'Audio Tell: all in', 'j12 landed', 'J12 done',
                                  'j9 built', 'landed 1a2b3c4', 'see landed 1a2b3c4d5e'])
def test_report_shapes_warn(text):
    assert route.warnings(Label('work', text), 'j3', '', []) == [
        'Filed as work j3; it reads like a note (report). If it is: sessions.py relabel j3 --note.']


def test_tell_from_is_case_sensitive():
    """R7 (ledger M-T5-7): `Tell from` is the capitalised report shape; `tell from the logs` is a request."""
    assert route.warnings(Label('work', 'tell from the logs why it broke'), 'j3', '', []) == []
    assert route.warnings(Label('work', 'Tell from audio: all in'), 'j3', '', []) == [
        'Filed as work j3; it reads like a note (report). If it is: sessions.py relabel j3 --note.']


@pytest.mark.parametrize('title', ['\u0130nto j5: x', '\u0131nto j5: x', 'Wor\u212a: x'])
def test_first_word_folds_ascii_only(title):
    """Final review F3: re.I folded U+0130/U+0131/U+212A to ASCII; a non-ASCII first word is no label."""
    with pytest.raises(LabelRefused) as refused:
        route.label(title)
    assert refused.value.no_label


def test_first_word_after_leading_blanks():
    """Final review F3: leading blanks stripped before the label, as comparable() strips them."""
    assert route.label('  Work: x') == Label('work', 'x')
    assert route.label('\tInto j5: x') == Label('into', 'x', 5)


def test_tell_shape_is_case_sensitive():
    """R7: the sound-event shape is a capitalised `<Word> Tell`; plain `tell` in a request is not a report."""
    assert route.warnings(Label('work', 'please tell the team'), 'j3', '', []) == []
    assert route.warnings(Label('work', 'Audio Tell: all in'), 'j3', '', []) == [
        'Filed as work j3; it reads like a note (report). If it is: sessions.py relabel j3 --note.']


def test_text_is_checked_as_well_as_title():
    assert route.warnings(Label('work', 'status'), 'j3', 'heads up, nothing else', [])[0].count('(fyi)') == 1


def test_plain_work_and_notes_get_no_fyi_warning():
    assert route.warnings(Label('work', 'fix the build'), 'j3', 'please run the tests', []) == []
    assert route.warnings(Label('note', 'FYI the build is green'), 'n3', '', []) == []
    assert route.warnings(Label('into', 'FYI x', 4), 'n3', '', [job(4, 'x')]) == []


def test_add_on_naming_own_job_warns_into():
    own = [job(14, 'parser')]
    assert route.warnings(Label('work', 'add to j14: more cases'), 'j20', '', own) == [
        'Filed as work j20; it names j14: if it belongs there, sessions.py relabel j20 --into j14.']
    assert route.warnings(Label('note', 'a case'), 'n5', 'input for J14', own) == [
        'Filed as note n5; it names j14: if it belongs there, sessions.py relabel n5 --into j14.']
    for words in ('add-on to', 'addition to', 'joins', 'input to', 'for', 'with', 'follow-up to', 'ruling for'):
        assert len(route.warnings(Label('work', f'x {words} j14'), 'j20', '', own)) == 1


def test_add_on_naming_other_owners_job_no_warning():
    assert route.warnings(Label('work', 'add to j99'), 'j20', '', [job(14, 'parser')]) == []
    assert route.warnings(Label('work', 'add to j14'), 'j20', '', []) == []


def test_add_on_without_add_on_wording_no_warning():
    assert route.warnings(Label('work', 'fix j14 crash'), 'j20', '', [job(14, 'parser')]) == []


def test_both_warnings_can_fire():
    lines = route.warnings(Label('work', 'FYI for j14'), 'j20', '', [job(14, 'parser')])
    assert len(lines) == 2 and 'reads like a note (fyi)' in lines[0] and 'names j14' in lines[1]


def test_note_reading_like_a_request_no_warning():
    assert route.warnings(Label('note', 'Please add a retry to the sender?'), 'n2', 'can you do it', []) == []


def test_backlog_copy_equal_title():
    jobs = [job(3, 'other', 'a'), job(5, 'Fix  the build', 'old text')]
    assert route.backlog_copy('Fix the build', 'new text', jobs, {7}) == ('title', 5)


def test_backlog_copy_equal_text_differing_title():
    jobs = [job(5, 'old title', 'same   text')]
    assert route.backlog_copy('new title', 'same text', jobs, {7}) == ('text', 5)


def test_backlog_copy_title_wins_over_text_and_lowest_id_wins():
    jobs = [job(2, 'a', 'same'), job(4, 'same title', ''), job(3, 'same title', '')]
    assert route.backlog_copy('same title', 'same', jobs, {7}) == ('title', 3)


def test_backlog_copy_empty_text_never_matches():
    assert route.backlog_copy('new', '', [job(5, 'old', '')], {7}) is None
    assert route.backlog_copy('new', '  ', [job(5, 'old', '')], {7}) is None


def test_backlog_copy_other_sender_never_matches():
    jobs = [job(5, 'same', 'same text', origin_from=8), job(6, 'same', 'same text', origin_from=None)]
    assert route.backlog_copy('same', 'same text', jobs, {7}) is None
    assert route.backlog_copy('same', 'same text', jobs, {7, 8}) == ('title', 5)


def test_similar_and_looks_like_thresholds():
    assert route.CHURN_SIMILARITY == 0.6 and route.REPEAT_SIMILARITY == 0.4
    assert route.similar('Fix the Build', 'fix the build') == 1.0
    assert route.similar('a b c d', 'a b x y') == pytest.approx(2 / 6)
    assert route.similar('', '') == 0.0
    assert route.similar('a b', 'c d') == 0.0
    jobs = [job(9, 'fix the build now'), job(4, 'fix the build soon'), job(2, 'unrelated words')]
    assert route.looks_like('fix the build', jobs) == jobs[1]  # 0.75 each, lowest id
    assert route.looks_like('fix the build', jobs, at_least=0.8) is None
    assert route.looks_like('a b c d e', [job(1, 'a b x y z')]) is None  # 2/8 = 0.25 < 0.4
    assert route.looks_like('a b c', [job(1, 'a b x')]) == job(1, 'a b x')  # 2/4 = 0.5 >= 0.4
