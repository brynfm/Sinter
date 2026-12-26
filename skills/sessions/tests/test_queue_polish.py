"""Queue display and hints only. No session or store required."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import sessions_base as base
import sessions_board as board
import sessions_board_rows as board_rows
import sessions_labels as labels
import sessions_notes as notes
import sessions_repeat as repeat
import sessions_route as route
from sessions_workload import Work


@pytest.mark.parametrize('width', [32, 48, 120])
def test_refusal_clock_and_resend_survive_board_cut(monkeypatch, width):
    monkeypatch.setattr(base, 'BOARD_LINE_MAX', width)
    row = dict(sender='Sender' * 5, target='Design', title='Review ' * 25, at='2026-02-01T03:45:00Z')
    clock = base._clock(row['at'])
    lines = notes.refused_lines([dict(row, resent=True), dict(row, resent=False)])
    sent, pending = map(base._cut, lines)
    assert sent.startswith(f'refused: {clock} resent | ')
    assert pending.startswith(f'refused: {clock} | ') and 'resent' not in pending


def test_gone_counts_exclude_answers_and_unclassified_titles(monkeypatch):
    monkeypatch.setattr(base, 'BOARD_LINE_MAX', 40)
    entry = SimpleNamespace(session_id='s', name='Design', transcript_gone=True)
    item = SimpleNamespace(job='Long title ' * 15, sender=None, external=None)
    file = SimpleNamespace(backlog=[item], asks=(), status=SimpleNamespace(doing='Sketch'))
    monkeypatch.setattr(board_rows, '_queued_of', lambda *_: [item] * 4)
    # Two regular jobs and an answered request. Tagged jobs count in open_jobs, folds do not.
    work = Work(3, 1, None, open_jobs=4, to_triage=2, folded=1)
    lines = board._board_gone_lines(entry, None, {'s': file}, work)
    text = '\n'.join(map(base._cut, lines))
    assert '2 to triage' in text and '1 folded' in text and '2 other jobs' in text
    assert 'recover-prompt' in text and 'Sketch' in text
    assert all(word not in text for word in ('queued', 'Long title', 'open me', 'held'))


@pytest.mark.parametrize('triage, folded, expected', [(1, 0, '1 to triage'), (0, 1, '1 folded')])
def test_gone_only_tagged_or_folded(monkeypatch, triage, folded, expected):
    entry = SimpleNamespace(session_id='s', name='Design', transcript_gone=True)
    file = SimpleNamespace(backlog=[], asks=(), status=None)
    monkeypatch.setattr(board_rows, '_queued_of', lambda *_: [])
    work = Work(0, 0, None, open_jobs=triage, to_triage=triage, folded=folded)
    lines = board._board_gone_lines(entry, None, {'s': file}, work)
    assert f'  {expected}' in lines


def test_plain_gone_keeps_queue_and_recovery(monkeypatch):
    entry = SimpleNamespace(session_id='s', name='Design', transcript_gone=True)
    file = SimpleNamespace(backlog=[], asks=(), status=None)
    item = SimpleNamespace(job='Palette', sender=None, external=None)
    monkeypatch.setattr(board_rows, '_queued_of', lambda *_: [item])
    assert board._board_gone_lines(entry, None, {'s': file}, Work(1, 1, 3, open_jobs=1)) == [
        'not running: Design (transcript gone: recover-prompt; 1 queued: Palette)']


@pytest.mark.parametrize('title', ['Update.', 'Update!', 'Update?', 'Update…', 'Update'])
def test_note_confirmation_keeps_one_ending(monkeypatch, capsys, title):
    filing = SimpleNamespace(labelled=SimpleNamespace(note=3), label=route.Label('into', title, 7),
                             target_name='Design')
    monkeypatch.setattr(labels, '_writing', lambda *_: nullcontext())
    monkeypatch.setattr(labels.notes_store, 'note', lambda *_: {'title': title})
    monkeypatch.setattr(labels, 'warn', lambda *_: None)
    labels.note_filed(None, filing)
    expected = 'Update.' if title == 'Update' else title
    assert capsys.readouterr().out == f'Filed for Design as note n3 on j7: {expected}\n'


def test_copy_confirmation_keeps_original_title(monkeypatch, capsys):
    filing = SimpleNamespace(sender=1, target=2, target_name='Design', stamp='time')
    job = dict(id=7, title='Palette!', text='Initial', origin_from=1)
    saved = []
    monkeypatch.setattr(repeat, '_writing', lambda *_: nullcontext())
    monkeypatch.setattr(repeat.store, 'open_jobs', lambda *_: [job])

    def capture(conn, target, title, *args, **kwargs):
        saved.append(title)
        return 3

    monkeypatch.setattr(repeat.notes_store, 'add_note', capture)
    assert repeat.file_copy(None, filing, 'Palette!', 'Changed', [], 'Dev')
    assert saved == ['Palette!']
    assert capsys.readouterr().out == 'Filed for Design as note n3 on j7: Palette!\n'


def test_landed_report_warns_only_for_work():
    title = 'Palette fix landed (visual-dev j12): ready for review'
    work = route.label('Work: ' + title)
    expected = ['Filed as work j7; it reads like a note (report). If it is: sessions.py relabel j7 --note.']
    assert route.warnings(work, 'j7', '', []) == expected
    assert work == route.Label('work', title)
    assert route.warnings(route.label('Note: ' + title), 'n7', '', []) == []
    assert route.warnings(route.label('Into j4: ' + title), 'n7', '', []) == []
    with pytest.raises(route.LabelRefused):
        route.label(title)


@pytest.mark.parametrize('text', ['Check whether it landed', 'Draft not landed (dev j1): fix it',
                                  'Draft landed (dev): fix it', 'Draft landed (dev j0): fix it',
                                  'Draft landed (dev j1) yesterday', 'Draft landed (dev\nj1): fix it'])
def test_ordinary_work_has_no_report_warning(text):
    assert route.warnings(route.Label('work', text), 'j7', '', []) == []
