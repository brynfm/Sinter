"""probe_report.py (fix pass 4a4, I3): a not-ok probe keeps probe.md, probe-stream.jsonl and probe-guard.jsonl,
scrubbed and keep-checked like report.md; keep hit -> nothing written, labels and line numbers printed. Invented
paths and names; the fake token is built by concatenation."""
from pathlib import Path

import redact
from probe import ProbeOutcome
from probe_report import GUARD_NAME, PROBE_NAME, STREAM_NAME, keep_probe_evidence
from probe_steps import ProbeResult

FAKE_TOKEN = 'sk-' + 'ant-oat01-' + 'Qw7rTy2uIo9pAs4d' + 'Fg6hJk1lZx3cVb8nMq5wEr0tYu'
STAGE = 'C:\\sr\\20261207-1'  # invented stage text: never a host path
REAL_HOME = 'C:\\Users\\quillon'  # invented "real home": never the host's
ROOTS = redact.ScrubRoots(stage=STAGE, guard=STAGE + '.guard', real_home=REAL_HOME, programs={}, user='quillon',
                          machine='QUILLON-PC')
REDACTOR = redact.Redactor(FAKE_TOKEN)


def scrubber(text):
    return redact.scrub(text, REDACTOR, ROOTS)


def keep_check(text):
    return redact.keep_hits(text, REDACTOR, ROOTS)


def outcome(kept_lines, ok=False):
    result = ProbeResult(ok, ['quux step: no hook shell'], ['quux step: denied ' + FAKE_TOKEN], ['quux note'])
    return ProbeOutcome(result=result, hook_shell=None, identity={}, observations={}, events=[], guard_lines=[],
                        kept_lines=list(kept_lines), survivors=['pid 4242 quux.exe'],
                        kept=[Path(STAGE + '-probe')])


def evidence(tmp_path, kept_lines, guard_text=None):
    guard_log = tmp_path / 'g' / 'log-probe.jsonl'
    if guard_text is not None:
        guard_log.parent.mkdir()
        guard_log.write_text(guard_text, encoding='utf-8')
    folder = tmp_path / 'reports' / 'probe-20261207-1'
    return folder, keep_probe_evidence(folder, outcome(kept_lines), guard_log, scrubber, keep_check)


def test_not_ok_probe_writes_three_files_scrubbed(tmp_path, capsys):
    guard_text = '{"command": "cat ' + STAGE + '\\\\x ' + FAKE_TOKEN + '"}\n'
    folder, written = evidence(tmp_path, ['{"type": "quux ' + FAKE_TOKEN + '"}'], guard_text)
    out, err = capsys.readouterr()
    assert written == folder
    assert sorted(path.name for path in folder.iterdir()) == sorted([PROBE_NAME, STREAM_NAME, GUARD_NAME])
    texts = {path.name: path.read_text(encoding='utf-8') for path in folder.iterdir()}
    assert all(FAKE_TOKEN not in text and FAKE_TOKEN[:20] not in text for text in texts.values())
    md = texts[PROBE_NAME]
    for word in ('cannot_run', 'no hook shell', 'fail', 'quux note', 'pid 4242', '<S>-probe'):
        assert word in md, md
    assert '"quux ' in texts[STREAM_NAME] and STAGE not in texts[GUARD_NAME] and '<S>' in texts[GUARD_NAME]
    assert f'probe evidence: {folder}' in out
    assert FAKE_TOKEN not in out + err


def test_guard_log_absent_writes_two_files(tmp_path, capsys):
    folder, written = evidence(tmp_path, ['quux'])
    assert written == folder
    assert sorted(path.name for path in folder.iterdir()) == sorted([PROBE_NAME, STREAM_NAME])


def test_keep_hit_writes_nothing_and_names_labels(tmp_path, capsys):
    secret_line = 'x' + REAL_HOME + 'x\\quux'  # letters both sides: scrub skips, keep check sees the real home
    folder, written = evidence(tmp_path, ['quux', secret_line], '{"quux": 1}\n')
    out, err = capsys.readouterr()
    assert written is None and not folder.exists() and not (tmp_path / 'reports').exists()
    assert 'probe evidence: none (keep check hit)' in out
    assert f'keep check: {STREAM_NAME}: real-home at line 2' in out + err
    assert 'quillon' not in out + err and FAKE_TOKEN not in out + err  # labels and numbers only


def test_write_error_is_named_not_raised(tmp_path, capsys):
    blocker = tmp_path / 'reports'
    blocker.write_text('quux', encoding='utf-8')  # a file where the folder's parent should be
    written = keep_probe_evidence(blocker / 'probe-1', outcome(['quux']), tmp_path / 'none.jsonl', scrubber,
                                  keep_check)
    out, _err = capsys.readouterr()
    assert written is None and 'probe evidence: none (write failed: ' in out
