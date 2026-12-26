"""Tests for merge --check, the board's orphan line and the former names on the target's row (j219 task 10, spec
2026-11-30 M7, M8, M10): --check reads every merge record and writes nothing; exit 1 on an orphan or a running merged
conversation. The board without a merge record never counts merge orphans."""
import json

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, alive, cli, jsonl, listing, me, patch_all, project, put_file,
                     read_coordinator, refuse_database, stamp_triage, title, wait_on, with_spaces, write_record,
                     write_transcript)
from sessions import Space
from test_merge_apply import FROM, apply, files_of
from test_merge_cli import handoff
from test_merge_plan import AT, NOTE, SID_F, ask, board, merged_before, status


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
    """test_merge_plan's board (effects the caller and target; SFX, VFX closed; terrain the coordinator) in spaces;
    each triaged."""
    folder = board(root, monkeypatch, coordinator={})
    stamp_triage(root, folder=folder)
    with_spaces(root, Space('Game', 'the play.', ('effects', 'terrain')), Space('Audio', 'sound.', ('SFX', 'VFX')))
    return folder


def test_board_without_a_merge_record_never_counts_merge_orphans(tmp_path, monkeypatch):
    merge_board(tmp_path, monkeypatch)

    def never(*args, **kwargs):
        raise AssertionError('merge_orphan_count called with no merge record')
    patch_all(monkeypatch, 'merge_orphan_count', never)
    assert board_outputs(tmp_path)  # builds text, brief and JSON; the board's wording is not pinned


# -- merge --check -----------------------------------------------------------------------------------------------------

SID_TAB = '8a7b6c5d-4e3f-4a2b-9c1d-0e1f2a3b4c5d'
SID_STRAY = '3c2d1e0f-9a8b-4c7d-8e6f-5a4b3c2d1e0f'  # a plan item's id no session, row or record holds  # a later session titled with a retired name, no record of its own
HEADER = 'merge 1 at 2026-10-06T20:00:00Z: SFX, sound, VFX into {new}'


def check(root, capsys):
    capsys.readouterr()
    code = cli(root, 'merge', '--check', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    return code, capsys.readouterr().out.splitlines()


def merged(root, monkeypatch, capsys, *more, spaces=False, sfx_current=False, current=(), froms=FROM, untitled=False,
           **board_args):
    """test_merge_plan's board, SFX and VFX merged into effects; `more`: the merge's extra flags. `current`: job
    titles made current before (the merge sets them aside); `untitled`: SFX and VFX with no title and no registered
    name (merge them by id start in `froms`); `board_args`: test_merge_plan.board's."""
    folder = (merge_board(root, monkeypatch) if spaces else
              board(root, monkeypatch, coordinator={}, **({'registered': ''} if untitled else {}), **board_args))
    if untitled:
        for sid in (SID_B, SID_C):
            write_transcript(root, sid, b'')
        put_file(root, SID_C, 'Visual effects.', waiting=wait_on(SID_B, 'SFX'), asks=[ask(3)])
    with sessions._writing(folder) as conn:
        for job_title in (*current, *(('SFX request',) if sfx_current else ())):
            store.make_current(conn, row_id(conn, job_title), AT)
    code, lines = apply(root, capsys, *froms, *more)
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
    seen = []
    for statement in ('SELECT 1', "UPDATE merges SET counts = json_remove(counts, '$.copy')"):
        with sessions._writing(project(tmp_path)) as conn:  # the merge's row numbers are no party's counts
            conn.execute(statement)
        code = cli(tmp_path, 'export', '--json', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
        seen.append((code, json.loads(capsys.readouterr().out)['merges'], check(tmp_path, capsys)))
    assert seen[0] == seen[1] and seen[0][0] == 0 and len(seen[0][1][0]['counts']) == 3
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
    assert '  sound: 1 plain-word use in 1 file left as is' in lines  # the retired name sound, CLAUDE.md:1 (j238)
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


def test_check_lists_retired_names_whose_merge_is_unreadable(tmp_path, monkeypatch, capsys):
    """T1-M7: every reader skips a damaged merges row; --check still names the retired names pointing at it."""
    folder = merged(tmp_path, monkeypatch, capsys)
    with sessions._writing(folder) as conn:
        conn.execute("UPDATE merges SET sources = 'not json'")
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert lines == ['merge 1: record unreadable (names SFX, sound, VFX); listed only', 'check: clean']


def test_a_forgotten_targets_record_is_left_over(tmp_path, monkeypatch, capsys):
    """Final review Minor 7: forget keeps the target's row with no record (has_file 0): its merge is left over, listed
    only, and the resolver no longer takes the sources' ids for merged tabs nor NEW for the target."""
    folder = merged(tmp_path, monkeypatch, capsys)
    assert SID_B in sessions.merge_lookup(folder).ids
    with sessions._writing(folder) as conn:
        store.forget_session(conn, SID_A, '2026-10-06T21:00:00Z')
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert not any(line.startswith('merge 1 at ') for line in lines), lines
    assert any(line.startswith('merge 1: target row ') and 'record left over' in line for line in lines), lines
    assert sessions.merge_lookup(folder) == sessions.MergeLookup()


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


def test_check_shows_stored_wait_doing_stuck_and_handoff_note(tmp_path, monkeypatch, capsys):
    """Each stored line of a source and the counts line (T10 review m3)."""
    note = handoff(tmp_path, SID_B)
    folder = merged(tmp_path, monkeypatch, capsys, statuses={'SFX': status('waits on a mix')},
                    sfx_waiting=wait_on(SID_D, 'terrain'))
    with sessions._writing(folder) as conn:  # a request since the merge: now 4, at the merge 3
        store.new_job(conn, store.key_of(conn, SID_A), 'effects later', 'build', AT, 'command', False, origin='request')
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert '  SFX: doing: mixing' in lines
    assert '  SFX: wait: on terrain: Fit the gun; then Test it' in lines
    assert '  SFX: stuck: waits on a mix' in lines
    assert f'  SFX: handoff note: {note.as_posix()}' in lines
    assert '  VFX: wait: on SFX: Fit the gun; then Test it' in lines
    assert not any(line.startswith('  VFX: handoff note') for line in lines), lines
    assert ('  open now (at the merge): external jobs 1 (1), handover jobs 1 (1), log jobs 2 (2), next jobs 2 (2), '
            'queued jobs 1 (1), request jobs 4 (3), asks 3 (3)') in lines, lines


UNNAMED_FROM = ('--from', SID_B[:8], '--from', SID_C[:8], '--note', NOTE)


def test_check_names_an_untitled_source_as_the_fold_did(tmp_path, monkeypatch, capsys):
    """A source with no title and no registered name, merged by its id start: its set-aside jobs found under the
    fold's own name for it; the id start shown nowhere (T10 review I1)."""
    merged(tmp_path, monkeypatch, capsys, current=('SFX request',), froms=UNNAMED_FROM, untitled=True)
    with sessions._reading(project(tmp_path)) as conn:
        aside = row_id(conn, 'SFX request')
        assert [source['noted'] for source in store.merge_records(conn)[0].sources] == ['an unnamed session'] * 2
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    assert f'  an unnamed session: set aside: j{aside}' in lines
    assert not any(SID_B[:8] in line or SID_C[:8] in line for line in lines), lines


def test_check_lists_shared_label_set_aside_jobs_once(tmp_path, monkeypatch, capsys):
    """Two unnamed sources share the fold's name: their set-aside jobs listed once, under it (T10 review m1)."""
    merged(tmp_path, monkeypatch, capsys, current=('SFX request', 'VFX log'), froms=UNNAMED_FROM, untitled=True)
    with sessions._reading(project(tmp_path)) as conn:
        jobs = sorted((row_id(conn, 'SFX request'), row_id(conn, 'VFX log')))
    code, lines = check(tmp_path, capsys)
    assert code == 0, lines
    aside = [line for line in lines if ': set aside: ' in line]
    assert aside == [f'  an unnamed session: set aside: j{jobs[0]}, j{jobs[1]}'], lines


def test_check_counts_an_orphan_once_across_records_as_the_board(tmp_path, monkeypatch, capsys):
    """Two merges into one NEW, one plan item naming NEW that both records find: --check counts it once, as the
    board does (T10 review m2)."""
    folder = merged(tmp_path, monkeypatch, capsys)
    merged_before(tmp_path, SID_A, ['Foley'], [SID_F])  # a second record into effects
    data = read_coordinator(tmp_path)
    data['plan'] = [*data.get('plan', []), {'id': 'p9', 'sessionId': SID_STRAY, 'name': 'effects', 'state': 'granted',
                                            'tasks': 'j2'}]
    sessions.write_coordinator(folder, data, AT)
    code, lines = check(tmp_path, capsys)
    stray = f'  orphan: coordinator plan p9: sessionId {SID_STRAY} resolves to no session'
    assert lines.count(stray) == 2, lines  # each record's block names it
    assert code == 1, lines
    assert lines[-1] == 'check: 1 orphan, 0 running merged conversations'
    assert ORPHANS in board_outputs(tmp_path).split(chr(10) + '---' + chr(10))[0].splitlines()
