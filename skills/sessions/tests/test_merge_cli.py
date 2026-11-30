"""Tests for merge's dry-run text and command (j219 task 6, spec 2026-11-30 M1 dry run, M8): the sections in the
spec's order, the tabs' close order, the reopen pause, handoff flags, transcript advice, the first prompt, the exit
codes and the argument rules. Driven through the command line (`helpers.cli`) so the real transaction scope runs."""
import os

import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, cli, project, write_record
from test_merge_plan import NOTE, board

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
    path = root / 'cide' / 'handoffs' / sid / 'handoff.md'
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
    assert f'backup/pre-merge-{store_row(tmp_path, SID_A)}-<stamp>.db' in lines[snapshot_at]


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


def test_reopen_pause_line(tmp_path, monkeypatch, capsys):
    folder = board(tmp_path, monkeypatch)
    pause = '  pause reopen for SFX, VFX until the merge is applied'
    _, lines = run(tmp_path, capsys, *FROM)
    assert pause not in lines
    with sessions._writing(folder) as conn:
        store.set_setting(conn, 'mode', 'autonomous')
    _, lines = run(tmp_path, capsys, *FROM)
    assert pause in section(lines, 'tabs:')


def test_handoff_flags(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    note = handoff(tmp_path, SID_C)
    last = transcript(tmp_path, SID_C).stat().st_mtime
    os.utime(note, (last - 60, last - 60))
    _, lines = run(tmp_path, capsys, *FROM)
    tabs = section(lines, 'tabs:')
    assert '  (SFX has no handoff note)' in tabs
    assert "  (VFX's handoff note is older than its last activity)" in tabs
    os.utime(note, (last + 60, last + 60))
    _, lines = run(tmp_path, capsys, *FROM)
    assert not any('VFX' in line for line in section(lines, 'tabs:'))


def test_transcript_advice_sizes(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    path = transcript(tmp_path, SID_B)
    path.write_bytes(path.read_bytes() + b'{"type":"pad","text":"' + b'x' * 6000 + b'"}\n')
    note = handoff(tmp_path, SID_C, 'y' * 1500)
    _, lines = run(tmp_path, capsys, *FROM)
    window = section(lines, 'first window:')
    assert f'  SFX: transcript {kb(path)}, handoff note none' in window
    assert f'  VFX: transcript {kb(transcript(tmp_path, SID_C))}, handoff note {kb(note)}' in window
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


def test_refusal_exit_1(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    write_record(tmp_path, 101, SID_B)
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 1
    assert lines[:2] == ['readiness: refused', '  close SFX first']
    assert lines[-1].startswith('--apply --plan ')


def test_apply_needs_plan(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    for words in (('--from', 'SFX', '--apply'), ('--note', NOTE), ('--plan', 'abc', '--from', 'SFX'),
                  ('--from', 'SFX', '--apply', '--check', '--plan', 'abc')):
        with pytest.raises(SystemExit) as stopped:
            run(tmp_path, capsys, *words)
        assert stopped.value.code == 2
    capsys.readouterr()
    for words in (('--from', 'SFX', '--apply', '--plan', 'abc'), ('--check',)):
        code, lines = run(tmp_path, capsys, *words)
        assert code == 2 and lines[-1].endswith('not built yet')
