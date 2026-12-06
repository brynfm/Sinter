"""Tests for merge's dry-run text and command (j219 task 6, spec 2026-11-30 M1 dry run, M8): the sections in the
spec's order, the tabs' close order, the reopen pause, handoff flags, transcript advice, the first prompt, the exit
codes and the argument rules. Driven through the command line (`helpers.cli`) so the real transaction scope runs."""
import json
import os
from datetime import timedelta
from types import SimpleNamespace

import pytest

import sessions
import sessions_directory
import sessions_merge_text
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, cli, jsonl, model_request, patch_all, project, with_spaces, write_record
from sessions import Space
from sessions_remote import Remote, write_remote
from test_merge_plan import NOTE, SID_F, board, merged_before

FROM = ('--from', 'SFX', '--from', 'VFX', '--note', NOTE)
APPLY_LINE = "--apply --plan {plan} only on the user's own word typed in this window."


def run(root, capsys, *words):
    code = cli(root, 'merge', *words, CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    return code, capsys.readouterr().out.splitlines()


def section(lines, header):
    """The indented lines under `header`, up to the next unindented line."""
    start = lines.index(header) + 1
    end = next((at for at in range(start, len(lines)) if not lines[at].startswith(' ')), len(lines))
    return lines[start:end]


def snapshot(root):
    return {path: path.read_bytes() for path in root.rglob('*') if path.is_file()}


def handoff(root, sid, text='Where I stand.'):
    path = root / 'sinter' / 'handoffs' / sid / 'handoff.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def transcript(root, sid):
    return next((root / 'projects').glob(f'*/{sid}.jsonl'))


def kb(path):
    return f'{-(-path.stat().st_size // 1024)} KB'


def test_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    folder = board(tmp_path, monkeypatch)
    (folder / 'CLAUDE.md').write_text('Mixing goes to the SFX session.\n', encoding='utf-8')
    before = snapshot(tmp_path)
    assert (folder / '.claude' / 'session-roles' / 'sessions.db') in before
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 0
    assert '+Mixing goes to the effects session.' in [line.strip() for line in lines]
    assert snapshot(tmp_path) == before  # the database and every file byte for byte, nothing created


def test_crlf_file_diffs_as_plain_lines(tmp_path, monkeypatch, capsys):
    """A CRLF file's plan keeps CRLF: its diff shows the line, no carriage return, no whole-file rewrite."""
    folder = board(tmp_path, monkeypatch)
    (folder / 'CLAUDE.md').write_bytes(b'# Rules\r\nMixing goes to the SFX session.\r\nKeep the bus.\r\n')
    code = cli(tmp_path, 'merge', *FROM, CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    out = capsys.readouterr().out
    assert code == 0 and chr(13) not in out
    assert section(out.splitlines(), 'files:')[3:7] == [
        '   # Rules', '  -Mixing goes to the SFX session.', '  +Mixing goes to the effects session.', '   Keep the bus.']


def test_render_order_and_last_line(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 0
    headers = ['readiness: ready', 'tabs:', 'database:', 'role:', 'files:', 'prompts:', 'first window:']
    places = [lines.index(header) for header in headers]
    assert places == sorted(places) and places[0] == 0
    plan_line = lines[-2]
    assert plan_line.startswith('plan ') and len(plan_line.split()[1]) == 12
    snapshot_at = next(at for at, line in enumerate(lines) if line.startswith('snapshot: '))
    assert places[-1] < snapshot_at < len(lines) - 2
    assert lines[-1] == APPLY_LINE.format(plan=plan_line.split()[1])
    assert any(line.strip().startswith('SFX -> effects: open jobs j') for line in section(lines, 'database:'))
    assert section(lines, 'role:') == ['  effects: Effects lead.', '  SFX: Sound effects.', '  VFX: Visual effects.',
                                       f'  merged note: {NOTE} (was SFX, VFX)']
    assert '  counts before: SFX: next 1, request 2, asks 1' in section(lines, 'database:')
    assert f'backup/pre-merge-{store_row(tmp_path, SID_A)}-<YYYYMMDDTHHMMSSZ>.db' in lines[snapshot_at]  # apply's stamp


def store_row(root, sid):
    with sessions._reading(project(root)) as conn:
        return store.key_of(conn, sid)


def test_tab_order_waiter_first(tmp_path, monkeypatch, capsys):
    """VFX waits on SFX: VFX closes first, though `--from` names SFX first; a closed source gets no tab line."""
    board(tmp_path, monkeypatch)
    write_record(tmp_path, 101, SID_B)
    write_record(tmp_path, 102, SID_C)
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 1
    tabs = [line for line in section(lines, 'tabs:') if 'then close it' in line]
    assert [line.split()[1] for line in tabs] == ['VFX', 'SFX']
    assert tabs[0].startswith('  have VFX rewrite its handoff note, then close it (')
    (tmp_path / 'sessions' / '101.json').unlink()
    _, lines = run(tmp_path, capsys, *FROM)
    assert [line.split()[1] for line in section(lines, 'tabs:') if 'then close it' in line] == ['VFX']


def test_tab_order_waiter_already_first(tmp_path, monkeypatch, capsys):
    """`--from VFX --from SFX`: the waiter is first already and stays so; reversing `--from` would put SFX first."""
    board(tmp_path, monkeypatch)
    write_record(tmp_path, 101, SID_B)
    write_record(tmp_path, 102, SID_C)
    _, lines = run(tmp_path, capsys, '--from', 'VFX', '--from', 'SFX', '--note', NOTE)
    assert [line.split()[1] for line in section(lines, 'tabs:') if 'then close it' in line] == ['VFX', 'SFX']


PAUSE = '  pause reopen for SFX, VFX until the merge is applied'


def test_reopen_pause_line_autonomous(tmp_path, monkeypatch, capsys):
    folder = board(tmp_path, monkeypatch)
    _, lines = run(tmp_path, capsys, *FROM)
    assert PAUSE not in lines
    with sessions._writing(folder) as conn:
        store.set_setting(conn, 'mode', 'autonomous')
    _, lines = run(tmp_path, capsys, *FROM)
    assert PAUSE in section(lines, 'tabs:')


def test_reopen_pause_line_remote_on_while_present(tmp_path, monkeypatch, capsys):
    """Remote on reopens closed sources once the user steps away: the pause line shows though the user is present
    now, typing the dry run."""
    folder = board(tmp_path, monkeypatch)
    dashboard = folder / sessions.FILES_DIR / 'dashboard'
    dashboard.mkdir(parents=True, exist_ok=True)
    (dashboard / 'presence.json').write_text(json.dumps({'at': NOW.isoformat()}), encoding='utf-8')
    write_remote(folder, Remote(on=True, since=NOW.isoformat(), by=SID_A))
    assert not sessions.away_of(folder, NOW).away
    _, lines = run(tmp_path, capsys, *FROM)
    assert PAUSE in section(lines, 'tabs:')


def test_handoff_flags(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    handoff(tmp_path, SID_C)
    _, lines = run(tmp_path, capsys, *FROM)
    tabs = section(lines, 'tabs:')
    assert '  (SFX has no handoff note)' in tabs
    assert not any('VFX' in line for line in tabs)


def stamp(at):
    return at.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def prompt_row(at, text='Write your handoff note: the merge is next.'):
    return {'type': 'user', 'sessionId': SID_C, 'timestamp': stamp(at), 'uuid': f'u-{at.timestamp()}',
            'message': {'role': 'user', 'content': text}}


def tool_result_row(at):
    return {'type': 'user', 'sessionId': SID_C, 'timestamp': stamp(at), 'uuid': f't-{at.timestamp()}',
            'toolUseResult': {'type': 'create'},
            'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'w1', 'content': 'ok'}]}}


def test_handoff_flag_reads_the_last_prompt(tmp_path, monkeypatch, capsys):
    """The note's time against the source's last typed prompt, never the transcript's write time: the turn that
    wrote the note appends its tool result and closing reply after it; only a later prompt makes the note old."""
    board(tmp_path, monkeypatch)
    note = handoff(tmp_path, SID_C)
    written = NOW - timedelta(minutes=30)
    os.utime(note, (written.timestamp(), written.timestamp()))
    path = transcript(tmp_path, SID_C)
    rows = [prompt_row(written - timedelta(minutes=1)), model_request(written - timedelta(seconds=5), sid=SID_C),
            tool_result_row(written + timedelta(seconds=1)), model_request(written + timedelta(seconds=4), sid=SID_C)]
    path.write_bytes(path.read_bytes() + jsonl(*rows))
    assert path.stat().st_mtime > note.stat().st_mtime
    old = "  (VFX's handoff note is older than its last activity)"
    _, lines = run(tmp_path, capsys, *FROM)
    assert old not in section(lines, 'tabs:')
    path.write_bytes(path.read_bytes() + jsonl(prompt_row(written + timedelta(minutes=5), 'One more thing.')))
    _, lines = run(tmp_path, capsys, *FROM)
    assert old in section(lines, 'tabs:')


def test_an_interrupt_row_is_no_typed_prompt(tmp_path):
    """T6-m9: Claude Code's `[Request interrupted by user]` row (Esc), as text or a text part: no prompt typed; the
    one before it counts."""
    earlier = NOW - timedelta(minutes=10)
    parts = {**prompt_row(NOW + timedelta(seconds=1)), 'message': {'role': 'user', 'content': [
        {'type': 'text', 'text': '[Request interrupted by user for tool use]'}]}}
    path = tmp_path / 'transcript.jsonl'
    path.write_bytes(jsonl(prompt_row(earlier), prompt_row(NOW, '[Request interrupted by user]'), parts))
    assert sessions_merge_text._last_prompt(path) == earlier


def test_a_typed_row_with_an_unreadable_time_gives_the_prompt_before(tmp_path):
    """T6-m10: a typed row whose time cannot be read is skipped, never the end of the search: the prompt before it
    is earlier than the true last one, so a note older than it is older than the last prompt too."""
    earlier = NOW - timedelta(minutes=10)
    path = tmp_path / 'transcript.jsonl'
    path.write_bytes(jsonl(prompt_row(earlier), {**prompt_row(NOW), 'timestamp': 'later'}))
    assert sessions_merge_text._last_prompt(path) == earlier


def test_transcript_advice_sizes(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    path = transcript(tmp_path, SID_B)
    path.write_bytes(path.read_bytes() + b'{"type":"pad","text":"' + b'x' * 6000 + b'"}\n')
    note = handoff(tmp_path, SID_C, 'y' * 1500)
    other = transcript(tmp_path, SID_C)
    other.write_bytes(other.read_bytes() + jsonl(model_request(NOW - timedelta(hours=2), context=87_400, sid=SID_C)))
    _, lines = run(tmp_path, capsys, *FROM)
    window = section(lines, 'first window:')
    assert f'  SFX: transcript {kb(path)}, handoff note none' in window  # no request: no context reading
    assert f'  VFX: transcript {kb(other)}, handoff note {kb(note)}, last context 87k' in window
    assert kb(path) == '6 KB' and kb(note) == '2 KB'
    assert window[0].startswith('  open a fresh window named effects')


def test_first_prompt_lines(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    note = handoff(tmp_path, SID_C)
    _, lines = run(tmp_path, capsys, *FROM)
    script = f'python "{sessions._script_path(tmp_path)}"'
    prompt = section(lines, 'first window:')
    prompt = prompt[prompt.index('  first prompt:') + 1:]
    assert prompt == [
        '    You are effects, merged from SFX, VFX.',
        f'    1. Read your row: {script} list',
        f"    2. Read each source's stored note, wait, stuck lines and set-aside jobs: {script} merge --check",
        f'    3. Read your backlog: {script} backlog',
        f"    4. Read the sources' handoff notes: {note.as_posix()} (VFX)",
        f'    5. Then: {script} go']


def test_first_prompt_without_handoff_notes(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    _, lines = run(tmp_path, capsys, *FROM)
    prompt = section(lines, 'first window:')
    prompt = prompt[prompt.index('  first prompt:') + 1:]
    assert prompt[4] == '    4. No source left a handoff note.'


@pytest.mark.parametrize('setup, refusal', [
    ({'titled': False}, 'the target has no title: --name NEW'),
    ({'target': False}, 'this session has no record yet: register first (register --note ...)')])
def test_identity_refusal_prints_refusals_and_no_plan_id(tmp_path, monkeypatch, capsys, setup, refusal):
    """No target or no name: nothing below readiness would hold a real name, so only the refusals and a line saying
    no plan id stands (j238 fix 5)."""
    board(tmp_path, monkeypatch, **setup)
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 1
    assert lines[:2] == ['readiness: refused', f'  {refusal}']
    assert lines[2:] == ['plan id: none until the refusals above are resolved']
    assert not any('pre-merge-0' in line or 'You are ,' in line for line in lines)


@pytest.mark.parametrize('refusals, reason', [
    (['close SFX first', 'name taken'], 'sources close and the other refusals are resolved'),
    (['name taken'], 'the refusals above are resolved'),
    (['close SFX first'], 'sources close')])
def test_no_plan_reason_by_refusal_mix(refusals, reason):
    """j238 review M5: closing first and other refusals each get their own words."""
    refused = SimpleNamespace(tabs=[SimpleNamespace(name='SFX')], refusals=refusals)
    assert sessions_merge_text._no_plan(refused) == f'plan id: none until {reason}'


def test_emptied_space_has_its_own_line(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Game', 'the play.', ('effects',)), Space('Audio', 'sound.', ('SFX',), ('Audio',)))
    code, lines = run(tmp_path, capsys, *FROM, '--space', 'Game')
    assert code == 0
    files = section(lines, 'files:')
    assert '  space Audio emptied' in files
    assert files.index('  space Audio emptied') > max(at for at, line in enumerate(files) if line.startswith('  +'))


def test_rerun_takes_no_database_snapshot(tmp_path, monkeypatch, capsys):
    """Re-run path (Rev 2.1): no new database snapshot, pre-images only of the files still to write."""
    folder = board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])
    (folder / 'CLAUDE.md').write_text('Mixing goes to the old session.\n', encoding='utf-8')
    code, lines = run(tmp_path, capsys, '--from', 'old')
    assert code == 0
    shot = next(line for line in lines if line.startswith('snapshot: '))
    assert 'no new database snapshot' in shot and '.db' not in shot
    assert f'pre-merge-{store_row(tmp_path, SID_A)}-<YYYYMMDDTHHMMSSZ>/' in shot


def test_one_directory_read_per_dry_run(tmp_path, monkeypatch, capsys):
    """The planner and the tabs read one directory: a source starting between two reads cannot split them."""
    board(tmp_path, monkeypatch)
    calls = []
    real = sessions_directory.build_directory

    def counted(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)
    patch_all(monkeypatch, 'build_directory', counted)
    code, _ = run(tmp_path, capsys, *FROM)
    assert code == 0 and len(calls) == 1


@pytest.mark.parametrize('words, flag', [
    (('--from', 'SFX'), '--from'), (('--name', 'sound'), '--name'), (('--note', NOTE), '--note'),
    (('--space', 'Game'), '--space')])
def test_check_takes_no_merge_words(tmp_path, monkeypatch, capsys, words, flag):
    board(tmp_path, monkeypatch)
    code, lines = run(tmp_path, capsys, '--check', *words)
    assert code == 2 and lines == [f'merge --check takes no {flag}']


def test_refusal_exit_1(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    write_record(tmp_path, 101, SID_B)
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 1
    assert lines[:2] == ['readiness: refused', '  close SFX first']
    assert lines[-1] == 'plan id: none until sources close'  # j238 fix 5: no id leaks into a summary
    assert not any(line.startswith('plan ') and not line.startswith('plan id: none') for line in lines)
    assert not any('--apply --plan' in line for line in lines)


def test_apply_needs_plan(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    for words in (('--from', 'SFX', '--apply'), ('--note', NOTE), ('--plan', 'abc', '--from', 'SFX'),
                  ('--from', 'SFX', '--apply', '--check', '--plan', 'abc')):
        with pytest.raises(SystemExit) as stopped:
            run(tmp_path, capsys, *words)
        assert stopped.value.code == 2
    capsys.readouterr()
    code, lines = run(tmp_path, capsys, '--check')
    assert (code, lines) == (0, ['no merge recorded'])  # --check alone runs (task 10)
