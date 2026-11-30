"""Tests for merge --check, the board's orphan line and the former names on the target's row (j219 task 10, spec
2026-11-30 M7, M8, M10): --check reads every merge record and writes nothing; exit 1 on an orphan or a running merged
conversation. The board without merges stays byte for byte as it was (golden captured at BASE a48d4e6)."""
import json
from pathlib import Path

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, alive, cli, jsonl, listing, me, patch_all, project, refuse_database, title,
                     with_spaces, write_record, write_transcript)
from sessions import Space
from test_merge_apply import FROM, apply, files_of
from test_merge_plan import AT, board

GOLDEN_BOARD = Path(__file__).parent / 'fixtures' / 'no_merge_board.txt'


def board_outputs(root):
    """The board as text, brief and JSON for the caller effects (SID_A); the temp folder and the local clock masked."""
    env = me(root, SID_A, 100)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    text = sessions.format_board(root, caller, directory, files, NOW, alive, env=env)
    brief = sessions.format_board(root, caller, directory, files, NOW, alive, brief=True, env=env)
    data = json.dumps(sessions.board_data(root, caller, directory, files, NOW, alive, env=env), indent=1,
                      sort_keys=True)
    out = '\n---\n'.join((text, brief, data)) + '\n'
    for real, mask in ((json.dumps(str(root))[1:-1], '<root>'), (root.as_posix(), '<root>'), (str(root), '<root>'),
                       (NOW.astimezone().strftime('%Y-%m-%d %H:%M'), '<now>')):
        out = out.replace(real, mask)
    return out


def merge_board(root, monkeypatch):
    """test_merge_plan's board (effects the caller and target; SFX, VFX closed; terrain the coordinator) in spaces."""
    folder = board(root, monkeypatch, coordinator={})
    with_spaces(root, Space('Game', 'the play.', ('effects', 'terrain')), Space('Audio', 'sound.', ('SFX', 'VFX')))
    return folder


def test_board_without_merges_unchanged(tmp_path, monkeypatch):  # golden: captured from the code at BASE a48d4e6
    merge_board(tmp_path, monkeypatch)

    def never(*args, **kwargs):
        raise AssertionError('merge_orphan_count called with no merge record')
    patch_all(monkeypatch, 'merge_orphan_count', never)
    assert board_outputs(tmp_path) == GOLDEN_BOARD.read_text(encoding='utf-8')


# -- merge --check -----------------------------------------------------------------------------------------------------

SID_TAB = '8a7b6c5d-4e3f-4a2b-9c1d-0e1f2a3b4c5d'  # a later session titled with a retired name, no record of its own
HEADER = 'merge 1 at 2026-10-06T20:00:00Z: SFX, sound, VFX into {new}'


def check(root, capsys):
    capsys.readouterr()
    code = cli(root, 'merge', '--check', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    return code, capsys.readouterr().out.splitlines()


def merged(root, monkeypatch, capsys, *more, spaces=False, sfx_current=False):
    """test_merge_plan's board, SFX and VFX merged into effects; `more`: the merge's extra flags."""
    folder = merge_board(root, monkeypatch) if spaces else board(root, monkeypatch, coordinator={})
    if sfx_current:  # SFX's first request is its current job: the merge sets it aside
        with sessions._writing(folder) as conn:
            store.make_current(conn, row_id(conn, 'SFX request'), AT)
    code, lines = apply(root, capsys, *FROM, *more)
    assert code == 0, lines
    return folder


def row_id(conn, job_title):
    return conn.execute('SELECT id FROM jobs WHERE title = ? ORDER BY id', (job_title,)).fetchone()['id']


def retire_owner(folder, name):
    """An open job queued under a retired name: the orphan a later write could leave."""
    with sessions._writing(folder) as conn:
        conn.execute('UPDATE jobs SET owner_name = ? WHERE id = ?', (name, row_id(conn, 'effects queued')))


def titled_later(root, name, pid=104):
    """A running session going by `name` through its title only: no record, no row."""
    write_record(root, pid, SID_TAB)
    write_transcript(root, SID_TAB, jsonl(title(SID_TAB, name)))


def test_check_clean_after_apply_exit_0(tmp_path, monkeypatch, capsys):
    merged(tmp_path, monkeypatch, capsys)
    before = files_of(tmp_path)
    refuse_database(monkeypatch)  # --check never opens a write transaction
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert lines[0] == HEADER.format(new='effects')
    assert '  orphans: none' in lines
    assert lines[-1] == 'check: clean'
    assert not any('rename pending' in line or 'running merged' in line for line in lines), lines
    assert files_of(tmp_path) == before  # nor any file


def test_check_without_merges(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    assert check(tmp_path, capsys) == (0, ['no merge recorded'])


def test_check_reports_running_merged_conversation(tmp_path, monkeypatch, capsys):
    merged(tmp_path, monkeypatch, capsys)
    write_record(tmp_path, 101, SID_B)  # SFX's tab, opened again
    code, lines = check(tmp_path, capsys)
    assert code == 1, lines
    assert f'running merged conversation {SID_B[:8]}: merged into effects: close this tab' in lines
    assert lines[-1] == 'check: 0 orphans, 1 running merged conversation'


def test_rename_pending_until_title_matches(tmp_path, monkeypatch, capsys):
    merged(tmp_path, monkeypatch, capsys, '--name', 'sound design')
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert lines[0] == HEADER.format(new='sound design')
    assert '  rename pending: the title is effects: /rename sound design' in lines
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'sound design')))
    code, lines = check(tmp_path, capsys)
    assert code == 0 and not any('rename pending' in line for line in lines), lines


def test_check_shows_stored_source_state(tmp_path, monkeypatch, capsys):
    merged(tmp_path, monkeypatch, capsys, sfx_current=True)
    with sessions._reading(project(tmp_path)) as conn:
        aside = row_id(conn, 'SFX request')
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert '  SFX: note: Sound effects.' in lines
    assert '  VFX: note: Visual effects.' in lines
    assert f'  SFX: set aside: j{aside}' in lines


def test_check_lists_mentions_and_emptied_space(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    (folder / 'CLAUDE.md').write_bytes(b'The sound work stays loud.\nsound design owns the mix.\n')
    merged(tmp_path, monkeypatch, capsys, '--name', 'sound design', spaces=True)
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert '  mention, left as is: CLAUDE.md:1' in lines  # the retired name sound
    assert not any('CLAUDE.md:2' in line for line in lines), lines  # part of the new name: no leftover
    assert 'space Audio: no session left' in lines


def test_check_lists_a_record_whose_target_has_no_row(tmp_path, monkeypatch, capsys):
    folder = merged(tmp_path, monkeypatch, capsys)
    with sessions._writing(folder) as conn:
        store.record_merge(conn, 999, 'foley', 'plan02', 'backup/x.db', {}, [{'ids': [SID_TAB], 'old_id': 998}],
                           ['Foley'], AT)
    before = files_of(tmp_path)
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert 'merge 2: target row 999 has no session: record left over (names Foley); listed only' in lines
    assert files_of(tmp_path) == before


def test_check_names_an_orphan_and_a_title_keeps_the_name_live(tmp_path, monkeypatch, capsys):
    folder = merged(tmp_path, monkeypatch, capsys)
    retire_owner(folder, 'VFX')
    with sessions._reading(folder) as conn:
        queued = row_id(conn, 'effects queued')
    code, lines = check(tmp_path, capsys)
    assert code == 1, lines
    assert f'  orphan: jobs row {queued}: owner_name VFX is a retired name, merged into effects' in lines
    assert lines[-1] == 'check: 1 orphan, 0 running merged conversations'
    titled_later(tmp_path, 'VFX')  # a later session going by VFX through its title only
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines


# -- the board and the listing ------------------------------------------------------------------------------------------

ORPHANS = 'orphans: 1 after merges: merge --check'


def test_board_orphans_line_only_with_merge_orphans(tmp_path, monkeypatch, capsys):
    folder = merged(tmp_path, monkeypatch, capsys)
    out = board_outputs(tmp_path)
    assert 'orphans:' not in out and 'mergeOrphans' not in out
    retire_owner(folder, 'VFX')
    text, brief, data = board_outputs(tmp_path).split('\n---\n')
    assert ORPHANS in text.splitlines() and ORPHANS in brief.splitlines()
    assert json.loads(data)['mergeOrphans'] == 1
    titled_later(tmp_path, 'VFX')  # live through its title: no false orphan
    assert 'orphans:' not in board_outputs(tmp_path)


def test_target_row_shows_former_names(tmp_path, monkeypatch, capsys):
    merged(tmp_path, monkeypatch, capsys)
    text = board_outputs(tmp_path).split('\n---\n')[0].splitlines()
    assert any(line.startswith('effects (was SFX, sound, VFX) (idle;') for line in text), text
    shown = listing(tmp_path, pid=100)
    assert any(line.lstrip().startswith('effects ') and '(was SFX, sound, VFX)' in line
               for line in shown.splitlines()), shown
